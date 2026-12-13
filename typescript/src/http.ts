import type { IncomingMessage, ServerResponse } from "node:http";
import { DEFAULT_HTTP_BATCH_LIMIT } from "./config.js";
import type { ItemExtractor } from "./extract.js";
import { extractWithObservability, type Observability } from "./observability.js";
import { firstJsonValue, hasTrailingJson, stringifyJson } from "./json.js";
import { CODE_INVALID_REQUEST, type ExtractionRequest, type RequestContext, type Result } from "./types.js";

export const MAX_HTTP_BODY_BYTES = 29 << 20;

export interface HttpRequest {
  method: string;
  rawPath: string;
  headers: Record<string, string>;
  body: Uint8Array;
  context?: RequestContext;
}

export interface HttpResponse {
  statusCode: number;
  headers: Record<string, string>;
  body: string;
}

export type HttpHandler = (request: HttpRequest) => Promise<HttpResponse>;

export function createHttpHandler(
  extractor: ItemExtractor | null,
  batchLimit = DEFAULT_HTTP_BATCH_LIMIT,
  observability?: Observability,
): HttpHandler {
  const limit = Number.isInteger(batchLimit) && batchLimit >= 1 ? batchLimit : DEFAULT_HTTP_BATCH_LIMIT;
  return async (request) => {
    if (request.rawPath !== "/v1/extractions") {
      return plainResponse(404, "404 page not found\n");
    }
    if (request.method !== "POST") {
      return {
        statusCode: 405,
        headers: { "Content-Type": "text/plain; charset=utf-8", Allow: "POST" },
        body: "Method Not Allowed\n",
      };
    }
    const contentType = header(request.headers, "content-type")?.split(";", 1)[0]?.trim() ?? "";
    if (contentType.toLowerCase() !== "application/json") {
      return batchError("Content-Type must be application/json");
    }
    if (request.body.byteLength > MAX_HTTP_BODY_BYTES) {
      return batchError("request body must be a valid JSON array");
    }
    let requests: ExtractionRequest[];
    try {
      requests = decodeBatch(Buffer.from(request.body).toString("utf8"));
    } catch (error) {
      return batchError(error instanceof Error ? error.message : "request body must be a valid JSON array");
    }
    if (requests.length === 0) {
      return batchError("batch must not be null or empty");
    }
    if (requests.length > limit) {
      return batchError("batch exceeds the configured limit");
    }
    const seen = new Set<string>();
    for (const request of requests) {
      if (request.request_id === "") {
        continue;
      }
      if (seen.has(request.request_id)) {
        return batchError("request_id values must be unique within a batch");
      }
      seen.add(request.request_id);
    }
    const results: Result[] = [];
    for (const item of requests) {
      results.push(await extractWithObservability(extractor, item, "http", request.context, observability));
    }
    return {
      statusCode: 200,
      headers: { "Content-Type": "application/json" },
      body: `${stringifyJson(results)}\n`,
    };
  };
}

export function decodeBatch(body: string): ExtractionRequest[] {
  const { first, rest } = firstJsonValue(body);
  let value: unknown;
  try {
    value = JSON.parse(first);
  } catch {
    throw new Error("request body must be a valid JSON array");
  }
  if (value !== null && !Array.isArray(value)) {
    throw new Error("request body must be a valid JSON array");
  }
  const values = value === null ? [] : value;
  let requests: ExtractionRequest[];
  try {
    requests = values.map((entry) => decodeExtractionRequest(entry));
  } catch {
    throw new Error("request body must be a valid JSON array");
  }
  if (hasTrailingJson(rest)) {
    throw new Error("request body must contain only one JSON array");
  }
  return requests;
}

export function decodeExtractionRequest(value: unknown): ExtractionRequest {
  if (value === null) {
    return { request_id: "", file_url: "", file_data: "", file_name: "", template: "" };
  }
  if (typeof value !== "object" || Array.isArray(value)) {
    throw new TypeError("request must be an object");
  }
  const record = value as Record<string, unknown>;
  const allowed = new Set(["request_id", "file_url", "file_data", "file_name", "template"]);
  for (const key of Object.keys(record)) {
    if (!allowed.has(key.toLowerCase())) {
      throw new TypeError("unknown request field");
    }
  }
  const decoded: Record<string, string> = {
    request_id: "",
    file_url: "",
    file_data: "",
    file_name: "",
    template: "",
  };
  for (const [key, fieldValue] of Object.entries(record)) {
    decoded[key.toLowerCase()] = stringField(fieldValue);
  }
  return {
    request_id: decoded.request_id ?? "",
    file_url: decoded.file_url ?? "",
    file_data: decoded.file_data ?? "",
    file_name: decoded.file_name ?? "",
    template: decoded.template ?? "",
  };
}

function stringField(value: unknown): string {
  if (value === undefined || value === null) {
    return "";
  }
  if (typeof value !== "string") {
    throw new TypeError("request fields must be strings");
  }
  return value;
}

function batchError(message: string): HttpResponse {
  return {
    statusCode: 400,
    headers: { "Content-Type": "application/json" },
    body: `${stringifyJson({ error: { code: CODE_INVALID_REQUEST, message, retryable: false } })}\n`,
  };
}

function plainResponse(statusCode: number, body: string): HttpResponse {
  return { statusCode, headers: { "Content-Type": "text/plain; charset=utf-8" }, body };
}

function header(headers: Record<string, string>, name: string): string | undefined {
  const key = Object.keys(headers).find((candidate) => candidate.toLowerCase() === name);
  return key === undefined ? undefined : headers[key];
}

export function toNodeRequestListener(handler: HttpHandler): (request: IncomingMessage, response: ServerResponse) => void {
  return (incoming, outgoing) => {
    const controller = new AbortController();
    incoming.once("aborted", () => controller.abort());
    outgoing.once("close", () => {
      if (!outgoing.writableEnded) {
        controller.abort();
      }
    });
    void (async () => {
      const body = await readNodeBody(incoming);
      const rawURL = incoming.url ?? "/";
      const query = rawURL.indexOf("?");
      const headers: Record<string, string> = {};
      for (const [name, value] of Object.entries(incoming.headers)) {
        if (value !== undefined) {
          headers[name] = Array.isArray(value) ? value.join(",") : value;
        }
      }
      return handler({
        method: incoming.method ?? "",
        rawPath: query < 0 ? rawURL : rawURL.slice(0, query),
        headers,
        body,
        context: { signal: controller.signal },
      });
    })()
      .then((result) => {
        outgoing.writeHead(result.statusCode, result.headers);
        outgoing.end(result.body);
      })
      .catch(() => {
        if (!outgoing.headersSent) {
          outgoing.writeHead(500, { "Content-Type": "text/plain; charset=utf-8" });
        }
        outgoing.end("Internal Server Error\n");
      });
  };
}

async function readNodeBody(request: IncomingMessage): Promise<Buffer> {
  const chunks: Buffer[] = [];
  let length = 0;
  let stored = 0;
  for await (const chunk of request) {
    const buffer = Buffer.from(chunk as Buffer);
    length += buffer.length;
    if (stored <= MAX_HTTP_BODY_BYTES) {
      chunks.push(buffer);
      stored += buffer.length;
    }
  }
  if (length > MAX_HTTP_BODY_BYTES) {
    return Buffer.alloc(MAX_HTTP_BODY_BYTES + 1);
  }
  return Buffer.concat(chunks, length);
}
