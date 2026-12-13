import assert from "node:assert/strict";
import { test } from "node:test";
import { Extractor } from "./extract.js";
import { VeryfiClient, ANY_DOCUMENTS_PATH, DOCUMENTS_PATH } from "./veryfi.js";
import {
  CODE_CONFIGURATION,
  CODE_MAPPING_FAILED,
  CODE_NETWORK,
  CODE_PROVIDER_OUTCOME_UNKNOWN,
  CODE_PROVIDER_REJECTED,
  CODE_PROVIDER_UNAVAILABLE,
  CODE_RATE_LIMITED,
  CODE_TIMEOUT,
  TEMPLATE_DELIVERY_PROOF_V1,
  TEMPLATE_RECEIPT_V1,
  type ErrorCode,
} from "./types.js";
import {
  assertFailure,
  clientFor,
  fixture,
  jsonResponse,
  requestBody,
  validFileData,
  validRequest,
} from "./test_helpers.js";

function headers(init: RequestInit | undefined): Headers {
  return new Headers(init?.headers);
}

test("process document sends exact provider request", async () => {
  const { client, calls } = clientFor(jsonResponse(fixture("receipt_response.json")));
  const request = validRequest();
  request.file_name = "receipt.jpg";
  const response = await client.processDocument(request);
  assert.equal(response.documentId, 101n);
  assert.equal(calls.length, 1);
  const call = calls[0];
  assert.ok(call);
  assert.equal(call.url, `https://veryfi.invalid${DOCUMENTS_PATH}`);
  assert.equal(call.init?.method, "POST");
  const sentHeaders = headers(call.init);
  assert.equal(sentHeaders.get("authorization"), "Bearer test-api-key");
  assert.equal(sentHeaders.get("client-id"), "test-client-id");
  assert.equal(sentHeaders.get("idempotency-key"), "request-1");
  assert.equal(sentHeaders.get("content-type"), "application/json");
  assert.equal(sentHeaders.get("accept"), "application/json");
  assert.equal(sentHeaders.has("x-veryfi-request-signature"), false);
  assert.equal(sentHeaders.has("x-veryfi-request-timestamp"), false);
  assert.deepEqual(JSON.parse(requestBody(call)), {
    file_url: "https://example.com/receipt.jpg",
    file_name: "receipt.jpg",
    external_id: "request-1",
    confidence_details: false,
  });
});

test("process AnyDocs sends exact unsigned non-idempotent request", async () => {
  const fileData = validFileData();
  const { client, calls } = clientFor(jsonResponse(fixture("delivery_proof_response.json")));
  const request = validRequest();
  request.template = TEMPLATE_DELIVERY_PROOF_V1;
  request.file_url = "";
  request.file_data = fileData;
  request.file_name = "delivery.pdf";
  const response = await client.processAnyDocument(request, "delivery_proof_test");
  assert.equal(response.documentId, 303n);
  assert.equal(calls.length, 1);
  const call = calls[0];
  assert.ok(call);
  assert.equal(call.url, `https://veryfi.invalid${ANY_DOCUMENTS_PATH}`);
  const sentHeaders = headers(call.init);
  assert.equal(sentHeaders.get("authorization"), "Bearer test-api-key");
  assert.equal(sentHeaders.get("client-id"), "test-client-id");
  assert.equal(sentHeaders.has("idempotency-key"), false);
  assert.deepEqual(JSON.parse(requestBody(call)), {
    file_data: fileData,
    file_name: "delivery.pdf",
    blueprint_name: "delivery_proof_test",
  });
});

const documentStatuses: Array<[number, ErrorCode, boolean]> = [
  [400, CODE_PROVIDER_REJECTED, false],
  [401, CODE_CONFIGURATION, true],
  [403, CODE_CONFIGURATION, true],
  [409, CODE_PROVIDER_REJECTED, false],
  [413, CODE_PROVIDER_REJECTED, false],
  [418, CODE_PROVIDER_REJECTED, false],
  [429, CODE_RATE_LIMITED, true],
  [499, CODE_NETWORK, true],
  [500, CODE_PROVIDER_UNAVAILABLE, true],
  [502, CODE_PROVIDER_UNAVAILABLE, true],
  [503, CODE_PROVIDER_UNAVAILABLE, true],
  [504, CODE_PROVIDER_UNAVAILABLE, true],
];

for (const [status, code, retryable] of documentStatuses) {
  test(`document HTTP ${status} classification`, async () => {
    const { client, calls } = clientFor(jsonResponse('{"secret":"provider response must not escape"}', status));
    const result = await new Extractor(client).extract(validRequest());
    assertFailure(result, code, retryable);
    assert.equal(result.error?.message.includes("secret"), false);
    assert.equal(result.error?.message.includes("provider response"), false);
    assert.equal(calls.length, 1);
  });
}

const anyStatuses: Array<[number, ErrorCode, boolean]> = [
  [400, CODE_PROVIDER_REJECTED, false],
  [401, CODE_CONFIGURATION, true],
  [403, CODE_CONFIGURATION, true],
  [409, CODE_PROVIDER_REJECTED, false],
  [413, CODE_PROVIDER_REJECTED, false],
  [418, CODE_PROVIDER_REJECTED, false],
  [429, CODE_RATE_LIMITED, true],
  [499, CODE_PROVIDER_OUTCOME_UNKNOWN, false],
  [500, CODE_PROVIDER_OUTCOME_UNKNOWN, false],
  [502, CODE_PROVIDER_OUTCOME_UNKNOWN, false],
  [503, CODE_PROVIDER_OUTCOME_UNKNOWN, false],
  [504, CODE_PROVIDER_OUTCOME_UNKNOWN, false],
];

for (const [status, code, retryable] of anyStatuses) {
  test(`AnyDocs HTTP ${status} classification`, async () => {
    const { client } = clientFor(new Response(null, { status }));
    const request = validRequest();
    request.template = TEMPLATE_DELIVERY_PROOF_V1;
    const result = await new Extractor(client).extract(request);
    assertFailure(result, code, retryable);
  });
}

const transports = [
  ["document network", new Error("connection lost"), TEMPLATE_RECEIPT_V1, CODE_NETWORK, true],
  ["document timeout", new DOMException("timed out", "TimeoutError"), TEMPLATE_RECEIPT_V1, CODE_TIMEOUT, true],
  ["AnyDocs network", new Error("connection lost"), TEMPLATE_DELIVERY_PROOF_V1, CODE_PROVIDER_OUTCOME_UNKNOWN, false],
  [
    "AnyDocs timeout",
    new DOMException("timed out", "TimeoutError"),
    TEMPLATE_DELIVERY_PROOF_V1,
    CODE_PROVIDER_OUTCOME_UNKNOWN,
    false,
  ],
] as const;

for (const [name, failure, template, code, retryable] of transports) {
  test(`transport classification: ${name}`, async () => {
    const client = new VeryfiClient({
      apiKey: "test-api-key",
      clientID: "test-client-id",
      baseURL: "https://veryfi.invalid",
      deliveryProofBlueprint: "delivery_proof_test",
      fetch: async () => {
        throw failure;
      },
    });
    const request = validRequest();
    request.template = template;
    const result = await new Extractor(client).extract(request);
    assertFailure(result, code, retryable);
  });
}

test("configured timeout aborts the provider request without retrying", async () => {
  let calls = 0;
  const client = new VeryfiClient({
    apiKey: "key",
    clientID: "client",
    baseURL: "https://veryfi.invalid",
    timeoutMs: 5,
    fetch: async (_url, init) => {
      calls += 1;
      return new Promise<Response>((_resolve, reject) => {
        init?.signal?.addEventListener("abort", () => reject(init.signal?.reason), { once: true });
      });
    },
  });
  const result = await new Extractor(client).extract(validRequest());
  assertFailure(result, CODE_TIMEOUT, true);
  assert.equal(calls, 1);
});

for (const [template, code, retryable] of [
  [TEMPLATE_RECEIPT_V1, CODE_NETWORK, true],
  [TEMPLATE_DELIVERY_PROOF_V1, CODE_PROVIDER_OUTCOME_UNKNOWN, false],
] as const) {
  test(`unreadable success response: ${template}`, async () => {
    const stream = new ReadableStream<Uint8Array>({
      pull(controller) {
        controller.error(new Error("read failed"));
      },
    });
    const { client } = clientFor(new Response(stream, { status: 201 }));
    const request = validRequest();
    request.template = template;
    const result = await new Extractor(client).extract(request);
    assertFailure(result, code, retryable);
  });
}

const invalidResponses = [
  ["document empty", TEMPLATE_RECEIPT_V1, "", CODE_PROVIDER_UNAVAILABLE, true],
  ["document truncated", TEMPLATE_RECEIPT_V1, '{"id":', CODE_PROVIDER_UNAVAILABLE, true],
  ["document multiple values", TEMPLATE_RECEIPT_V1, "{} {}", CODE_PROVIDER_UNAVAILABLE, true],
  ["document null", TEMPLATE_RECEIPT_V1, "null", CODE_PROVIDER_UNAVAILABLE, true],
  ["document empty object", TEMPLATE_RECEIPT_V1, "{}", CODE_PROVIDER_UNAVAILABLE, true],
  ["document zero ID", TEMPLATE_RECEIPT_V1, '{"id":0}', CODE_PROVIDER_UNAVAILABLE, true],
  ["document negative ID", TEMPLATE_RECEIPT_V1, '{"id":-1}', CODE_PROVIDER_UNAVAILABLE, true],
  ["AnyDocs empty", TEMPLATE_DELIVERY_PROOF_V1, "", CODE_PROVIDER_OUTCOME_UNKNOWN, false],
  ["AnyDocs truncated", TEMPLATE_DELIVERY_PROOF_V1, '{"id":', CODE_PROVIDER_OUTCOME_UNKNOWN, false],
  ["AnyDocs multiple values", TEMPLATE_DELIVERY_PROOF_V1, "{} {}", CODE_PROVIDER_OUTCOME_UNKNOWN, false],
  ["AnyDocs null", TEMPLATE_DELIVERY_PROOF_V1, "null", CODE_PROVIDER_OUTCOME_UNKNOWN, false],
  ["AnyDocs empty object", TEMPLATE_DELIVERY_PROOF_V1, "{}", CODE_PROVIDER_OUTCOME_UNKNOWN, false],
  ["AnyDocs zero ID", TEMPLATE_DELIVERY_PROOF_V1, '{"id":0}', CODE_PROVIDER_OUTCOME_UNKNOWN, false],
] as const;

for (const [name, template, body, code, retryable] of invalidResponses) {
  test(`invalid success JSON: ${name}`, async () => {
    const { client, calls } = clientFor(jsonResponse(body));
    const request = validRequest();
    request.template = template;
    const result = await new Extractor(client).extract(request);
    assertFailure(result, code, retryable);
    assert.equal(calls.length, 1);
  });
}

for (const [template, body] of [
  [TEMPLATE_RECEIPT_V1, '{"id":1,"total":{}}'],
  [TEMPLATE_DELIVERY_PROOF_V1, '{"id":1,"line_items":{}}'],
] as const) {
  test(`mapping failure is permanent and does not repeat upload: ${template}`, async () => {
    const { client, calls } = clientFor(jsonResponse(body));
    const request = validRequest();
    request.template = template;
    const result = await new Extractor(client).extract(request);
    assertFailure(result, CODE_MAPPING_FAILED, false);
    assert.equal(calls.length, 1);
  });
}

for (const value of ['"+1"', '"01"', '"NaN"']) {
  test(`invalid decimal ${value} is a permanent mapping failure`, async () => {
    const { client } = clientFor(jsonResponse(`{"id":1,"line_items":[{"quantity":${value}}]}`));
    const result = await new Extractor(client).extract(validRequest());
    assertFailure(result, CODE_MAPPING_FAILED, false);
  });
}

test("duplicate provider fields use the last JSON value", async () => {
  const { client } = clientFor(jsonResponse('{"id":0,"id":101,"total":1,"total":"2.00"}'));
  const response = await client.processDocument(validRequest());
  assert.equal(response.documentId, 101n);
  assert.ok(response.document);
  assert.equal(response.document.total?.text, "2.00");
});

test("provider ID with a fractional value is a mapping failure", async () => {
  const { client } = clientFor(jsonResponse('{"id":1.0}'));
  const result = await new Extractor(client).extract(validRequest());
  assertFailure(result, CODE_MAPPING_FAILED, false);
});

for (const [template, code, retryable] of [
  [TEMPLATE_RECEIPT_V1, CODE_PROVIDER_UNAVAILABLE, true],
  [TEMPLATE_DELIVERY_PROOF_V1, CODE_PROVIDER_OUTCOME_UNKNOWN, false],
] as const) {
  test(`response body limit: ${template}`, async () => {
    const { client } = clientFor(jsonResponse('{"id":101}'), { maxResponseBytes: 4 });
    const request = validRequest();
    request.template = template;
    const result = await new Extractor(client).extract(request);
    assertFailure(result, code, retryable);
  });
}

test("response body exactly at the configured limit is accepted", async () => {
  const body = '{"id":1}';
  const { client } = clientFor(jsonResponse(body), { maxResponseBytes: Buffer.byteLength(body) });
  const response = await client.processDocument(validRequest());
  assert.equal(response.documentId, 1n);
});

for (const config of [
  { apiKey: "key", clientID: "" },
  { apiKey: "", clientID: "client" },
  { apiKey: "key", clientID: "client", baseURL: "file:///veryfi" },
  { apiKey: "key", clientID: "client", timeoutMs: -1 },
  { apiKey: "key", clientID: "client", maxResponseBytes: -1 },
]) {
  test("Veryfi client rejects invalid configuration", () => {
    assert.throws(() => new VeryfiClient(config));
  });
}
