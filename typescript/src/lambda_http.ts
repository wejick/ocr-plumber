import type { HttpHandler, HttpResponse } from "./http.js";
import type { RequestContext } from "./types.js";

export interface FunctionUrlEvent {
  rawPath: string;
  rawQueryString?: string;
  headers: Record<string, string>;
  body?: string;
  isBase64Encoded?: boolean;
  requestContext: {
    http: {
      method: string;
    };
  };
}

export interface FunctionUrlResponse {
  statusCode: number;
  headers: Record<string, string>;
  body: string;
}

export function createFunctionUrlHandler(handler: HttpHandler): (
  event: FunctionUrlEvent,
  context?: RequestContext,
) => Promise<FunctionUrlResponse> {
  return async (event, context = {}) => {
    let body: Buffer;
    if (event.isBase64Encoded === true) {
      try {
        body = decodeLambdaBase64(event.body ?? "");
      } catch {
        return functionUrlError("invalid base64 request body");
      }
    } else {
      body = Buffer.from(event.body ?? "", "utf8");
    }
    const method = event.requestContext?.http?.method ?? "";
    if (!/^[!#$%&'*+\-.^_`|~0-9A-Za-z]+$/u.test(method)) {
      return functionUrlError("invalid HTTP request");
    }
    const response: HttpResponse = await handler({
      method,
      rawPath: event.rawPath,
      headers: event.headers,
      body,
      context,
    });
    return { statusCode: response.statusCode, headers: response.headers, body: response.body };
  };
}

export function decodeLambdaBase64(value: string): Buffer {
  const payload = value.replace(/[\r\n]/gu, "");
  if (!/^[A-Za-z0-9+/]*={0,2}$/u.test(payload) || payload.length % 4 !== 0) {
    throw new TypeError("invalid base64");
  }
  return Buffer.from(payload, "base64");
}

function functionUrlError(message: string): FunctionUrlResponse {
  return { statusCode: 400, headers: { "Content-Type": "text/plain" }, body: message };
}
