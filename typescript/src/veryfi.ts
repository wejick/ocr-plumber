import { parse } from "lossless-json";
import { DEFAULT_VERYFI_BASE_URL } from "./config.js";
import { ExtractionError, mappingFailure } from "./errors.js";
import {
  decodeVeryfiAnyDocument,
  decodeVeryfiDocument,
  type VeryfiAnyDocument,
  type VeryfiDocument,
} from "./mappers.js";
import {
  CODE_CONFIGURATION,
  CODE_NETWORK,
  CODE_PROVIDER_OUTCOME_UNKNOWN,
  CODE_PROVIDER_REJECTED,
  CODE_PROVIDER_UNAVAILABLE,
  CODE_RATE_LIMITED,
  CODE_TIMEOUT,
  type ExtractionRequest,
  type RequestContext,
} from "./types.js";
import { validateDocumentSource, validateRequestId } from "./validation.js";

export const DOCUMENTS_PATH = "/api/v8/partner/documents/";
export const ANY_DOCUMENTS_PATH = "/api/v8/partner/any-documents/";
export const DEFAULT_CLIENT_TIMEOUT_MS = 120_000;
export const DEFAULT_RESPONSE_BODY_LIMIT = 10 << 20;

export interface VeryfiConfig {
  apiKey: string;
  clientID: string;
  baseURL?: string;
  deliveryProofBlueprint?: string;
  fetch?: typeof globalThis.fetch;
  timeoutMs?: number;
  maxResponseBytes?: number;
}

export type VeryfiResponse =
  | { documentId: bigint; document: VeryfiDocument; anyDocument: null }
  | { documentId: bigint; document: null; anyDocument: VeryfiAnyDocument };

export class VeryfiClient {
  readonly deliveryProofBlueprint: string;
  private readonly apiKey: string;
  private readonly clientID: string;
  private readonly baseURL: string;
  private readonly fetchFn: typeof globalThis.fetch;
  private readonly timeoutMs: number;
  private readonly maxResponseBytes: number;

  constructor(config: VeryfiConfig) {
    if ((config.clientID ?? "").trim() === "") {
      throw new ExtractionError(CODE_CONFIGURATION, "Veryfi Client-Id is required", true);
    }
    if ((config.apiKey ?? "").trim() === "") {
      throw new ExtractionError(CODE_CONFIGURATION, "Veryfi Bearer API key is required", true);
    }
    const configuredBaseURL = config.baseURL === "" || config.baseURL === undefined ? DEFAULT_VERYFI_BASE_URL : config.baseURL;
    let parsed: URL;
    try {
      parsed = new URL(configuredBaseURL);
    } catch {
      throw new ExtractionError(CODE_CONFIGURATION, "Veryfi base URL is invalid", true);
    }
    if (
      configuredBaseURL !== configuredBaseURL.trim() ||
      /\p{Cc}/u.test(configuredBaseURL) ||
      configuredBaseURL.includes(" ") ||
      /%(?![0-9A-Fa-f]{2})/u.test(configuredBaseURL) ||
      parsed.host === "" ||
      (parsed.protocol !== "http:" && parsed.protocol !== "https:")
    ) {
      throw new ExtractionError(CODE_CONFIGURATION, "Veryfi base URL is invalid", true);
    }
    const timeoutMs = config.timeoutMs ?? DEFAULT_CLIENT_TIMEOUT_MS;
    const maxResponseBytes = config.maxResponseBytes ?? DEFAULT_RESPONSE_BODY_LIMIT;
    if (
      !Number.isFinite(timeoutMs) ||
      timeoutMs < 0 ||
      !Number.isSafeInteger(maxResponseBytes) ||
      maxResponseBytes < 0
    ) {
      throw new ExtractionError(CODE_CONFIGURATION, "Veryfi client limits are invalid", true);
    }
    this.apiKey = config.apiKey;
    this.clientID = config.clientID;
    this.baseURL = configuredBaseURL.replace(/\/+$/u, "");
    this.deliveryProofBlueprint = config.deliveryProofBlueprint ?? "";
    this.fetchFn = config.fetch ?? globalThis.fetch;
    this.timeoutMs = timeoutMs === 0 ? DEFAULT_CLIENT_TIMEOUT_MS : timeoutMs;
    this.maxResponseBytes = maxResponseBytes === 0 ? DEFAULT_RESPONSE_BODY_LIMIT : maxResponseBytes;
  }

  async processDocument(request: ExtractionRequest, context: RequestContext = {}): Promise<VeryfiResponse> {
    validateRequestId(request.request_id);
    validateDocumentSource(request);
    const body = await this.post(DOCUMENTS_PATH, documentPayload(request), request.request_id, false, context.signal);
    const value = decodeProviderResponse(body, false);
    try {
      const document = decodeVeryfiDocument(value);
      if (document.id <= 0n) {
        throw invalidProviderResponse(false);
      }
      return { documentId: document.id, document, anyDocument: null };
    } catch (error) {
      if (error instanceof ExtractionError) {
        throw error;
      }
      throw mappingFailure(error);
    }
  }

  async processAnyDocument(
    request: ExtractionRequest,
    blueprintName: string,
    context: RequestContext = {},
  ): Promise<VeryfiResponse> {
    validateRequestId(request.request_id);
    validateDocumentSource(request);
    if (blueprintName.trim() === "") {
      throw new ExtractionError(CODE_CONFIGURATION, "AnyDocs Blueprint is not configured", true);
    }
    const body = await this.post(ANY_DOCUMENTS_PATH, anyDocumentPayload(request, blueprintName), "", true, context.signal);
    const value = decodeProviderResponse(body, true);
    try {
      const document = decodeVeryfiAnyDocument(value);
      if (document.id <= 0n) {
        throw invalidProviderResponse(true);
      }
      return { documentId: document.id, document: null, anyDocument: document };
    } catch (error) {
      if (error instanceof ExtractionError) {
        throw error;
      }
      throw mappingFailure(error);
    }
  }

  private async post(
    path: string,
    payload: Record<string, unknown>,
    idempotencyKey: string,
    anyDocument: boolean,
    externalSignal?: AbortSignal,
  ): Promise<string> {
    const timeoutController = new AbortController();
    const timeout = setTimeout(
      () => timeoutController.abort(new DOMException("The operation timed out", "TimeoutError")),
      Math.max(1, Math.ceil(this.timeoutMs)),
    );
    const timeoutSignal = timeoutController.signal;
    const signal = externalSignal === undefined ? timeoutSignal : AbortSignal.any([externalSignal, timeoutSignal]);
    try {
      const headers: Record<string, string> = {
        Authorization: `Bearer ${this.apiKey}`,
        "Client-Id": this.clientID,
        "Content-Type": "application/json",
        Accept: "application/json",
      };
      if (idempotencyKey !== "") {
        headers["Idempotency-Key"] = idempotencyKey;
      }
      let response: Response;
      try {
        response = await this.fetchFn(this.baseURL + path, {
          method: "POST",
          headers,
          body: JSON.stringify(payload),
          signal,
        });
      } catch (error) {
        throw classifyTransportError(error, anyDocument, timeoutSignal.aborted);
      }
      if (response.status < 200 || response.status >= 300) {
        try {
          await readResponseBody(response, this.maxResponseBytes);
        } catch {
        }
        throw classifyHttpError(response.status, anyDocument);
      }
      let body: { text: string; oversized: boolean };
      try {
        body = await readResponseBody(response, this.maxResponseBytes);
      } catch (error) {
        throw classifyTransportError(error, anyDocument, timeoutSignal.aborted);
      }
      if (body.oversized) {
        throw invalidProviderResponse(anyDocument);
      }
      return body.text;
    } finally {
      clearTimeout(timeout);
    }
  }
}

function documentPayload(request: ExtractionRequest): Record<string, unknown> {
  const payload: Record<string, unknown> = {};
  if ((request.file_url ?? "") !== "") {
    payload.file_url = request.file_url;
  }
  if ((request.file_data ?? "") !== "") {
    payload.file_data = request.file_data;
  }
  if ((request.file_name ?? "") !== "") {
    payload.file_name = request.file_name;
  }
  payload.external_id = request.request_id;
  payload.confidence_details = false;
  return payload;
}

function anyDocumentPayload(request: ExtractionRequest, blueprintName: string): Record<string, unknown> {
  const payload: Record<string, unknown> = {};
  if ((request.file_url ?? "") !== "") {
    payload.file_url = request.file_url;
  }
  if ((request.file_data ?? "") !== "") {
    payload.file_data = request.file_data;
  }
  if ((request.file_name ?? "") !== "") {
    payload.file_name = request.file_name;
  }
  payload.blueprint_name = blueprintName;
  return payload;
}

function decodeProviderResponse(body: string, anyDocument: boolean): unknown {
  let value: unknown;
  try {
    value = parse(body, null, { onDuplicateKey: ({ newValue }) => newValue });
  } catch (error) {
    throw invalidProviderResponse(anyDocument, error);
  }
  if (value === null) {
    throw invalidProviderResponse(anyDocument);
  }
  return value;
}

function invalidProviderResponse(anyDocument: boolean, cause?: unknown): ExtractionError {
  if (anyDocument) {
    return new ExtractionError(
      CODE_PROVIDER_OUTCOME_UNKNOWN,
      "AnyDocs request outcome is unknown; manual reconciliation is required",
      false,
      { cause },
    );
  }
  return new ExtractionError(CODE_PROVIDER_UNAVAILABLE, "Veryfi returned an invalid success response", true, { cause });
}

export function classifyHttpError(status: number, anyDocument: boolean): ExtractionError {
  if (anyDocument && (status === 499 || (status >= 500 && status <= 599))) {
    return invalidProviderResponse(true);
  }
  if (status === 400 || status === 413) {
    return new ExtractionError(CODE_PROVIDER_REJECTED, "Veryfi rejected the document");
  }
  if (status === 401 || status === 403) {
    return new ExtractionError(CODE_CONFIGURATION, "Veryfi authentication or authorization failed", true);
  }
  if (status === 499) {
    return new ExtractionError(CODE_NETWORK, "Veryfi request was interrupted", true);
  }
  if (status === 429) {
    return new ExtractionError(CODE_RATE_LIMITED, "Veryfi rate limit exceeded", true);
  }
  if (status >= 500 && status <= 599) {
    return new ExtractionError(CODE_PROVIDER_UNAVAILABLE, "Veryfi service is unavailable", true);
  }
  return new ExtractionError(CODE_PROVIDER_REJECTED, "Veryfi rejected the request");
}

function classifyTransportError(error: unknown, anyDocument: boolean, timedOut: boolean): ExtractionError {
  if (anyDocument) {
    return invalidProviderResponse(true, error);
  }
  const name = error instanceof Error ? error.name : "";
  const code = typeof error === "object" && error !== null && "code" in error ? String(error.code) : "";
  if (timedOut || name === "TimeoutError" || code === "ETIMEDOUT") {
    return new ExtractionError(CODE_TIMEOUT, "Document extraction timed out", true, { cause: error });
  }
  return new ExtractionError(CODE_NETWORK, "Veryfi request failed", true, { cause: error });
}

async function readResponseBody(response: Response, limit: number): Promise<{ text: string; oversized: boolean }> {
  if (response.body === null) {
    const buffer = Buffer.from(await response.arrayBuffer());
    return { text: buffer.toString("utf8"), oversized: buffer.length > limit };
  }
  const reader = response.body.getReader();
  const chunks: Buffer[] = [];
  let length = 0;
  while (true) {
    const part = await reader.read();
    if (part.done) {
      break;
    }
    const chunk = Buffer.from(part.value);
    length += chunk.length;
    if (length > limit) {
      await reader.cancel().catch(() => undefined);
      return { text: "", oversized: true };
    }
    chunks.push(chunk);
  }
  return { text: Buffer.concat(chunks, length).toString("utf8"), oversized: false };
}
