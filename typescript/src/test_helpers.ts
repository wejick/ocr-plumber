import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import assert from "node:assert/strict";
import { Extractor } from "./extract.js";
import { VeryfiClient, type VeryfiConfig } from "./veryfi.js";
import { TEMPLATE_RECEIPT_V1, type ErrorCode, type ExtractionRequest, type Result } from "./types.js";

export interface FetchCall {
  url: string | URL | Request;
  init?: RequestInit;
}

export function validRequest(): ExtractionRequest {
  return {
    request_id: "request-1",
    file_url: "https://example.com/receipt.jpg",
    template: TEMPLATE_RECEIPT_V1,
  };
}

export function validFileData(bytes = 250): string {
  return Buffer.alloc(bytes, 7).toString("base64");
}

export function fixture(name: string): string {
  const directory = fileURLToPath(new URL("../../testdata/", import.meta.url));
  return readFileSync(`${directory}${name}`, "utf8");
}

export function requestBody(call: FetchCall): string {
  const body = call.init?.body;
  assert.equal(typeof body, "string");
  return body as string;
}

export function mockFetch(
  response: Response | ((call: FetchCall) => Response | Promise<Response>),
  calls: FetchCall[] = [],
): { fetch: typeof globalThis.fetch; calls: FetchCall[] } {
  const fetchFn = async (url: string | URL | Request, init?: RequestInit): Promise<Response> => {
    const call: FetchCall = init === undefined ? { url } : { url, init };
    calls.push(call);
    return typeof response === "function" ? response(call) : response;
  };
  return { fetch: fetchFn as typeof globalThis.fetch, calls };
}

export function clientFor(
  response: Response | ((call: FetchCall) => Response | Promise<Response>),
  config: Partial<VeryfiConfig> = {},
): { client: VeryfiClient; calls: FetchCall[] } {
  const mocked = mockFetch(response);
  const client = new VeryfiClient({
    apiKey: "test-api-key",
    clientID: "test-client-id",
    baseURL: "https://veryfi.invalid",
    deliveryProofBlueprint: "delivery_proof_test",
    fetch: mocked.fetch,
    ...config,
  });
  return { client, calls: mocked.calls };
}

export async function extractFixture(template: string, name: string): Promise<Result> {
  const { client } = clientFor(new Response(fixture(name), { status: 201 }));
  const request = validRequest();
  request.template = template;
  return new Extractor(client).extract(request);
}

export function assertFailure(result: Result, code: ErrorCode, retryable: boolean): void {
  assert.equal(result.status, "failed");
  assert.ok(result.error);
  assert.equal(result.error.code, code);
  assert.equal(result.error.retryable, retryable);
  assert.equal(result.data, undefined);
}

export function jsonResponse(body: string, status = 201): Response {
  return new Response(body, { status, headers: { "Content-Type": "application/json" } });
}
