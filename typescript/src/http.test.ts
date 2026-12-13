import assert from "node:assert/strict";
import { createServer } from "node:http";
import { connect } from "node:net";
import { test } from "node:test";
import { Extractor, type ItemExtractor } from "./extract.js";
import { failureResult, successResult } from "./errors.js";
import { createHttpHandler, MAX_HTTP_BODY_BYTES, toNodeRequestListener, type HttpHandler } from "./http.js";
import {
  CODE_INVALID_REQUEST,
  CODE_PROVIDER_UNAVAILABLE,
  STATUS_FAILED,
  STATUS_SUCCEEDED,
  TEMPLATE_RECEIPT_V1,
  type ExtractionRequest,
  type InvoiceV1,
  type ReceiptV1,
  type Result,
} from "./types.js";
import { clientFor, fixture, jsonResponse, requestBody, validRequest } from "./test_helpers.js";

function call(handler: HttpHandler, body: string | Buffer, contentType = "application/json") {
  return handler({
    method: "POST",
    rawPath: "/v1/extractions",
    headers: { "Content-Type": contentType },
    body: Buffer.from(body),
  });
}

test("HTTP batch returns ordered independent results", async () => {
  const seen: string[] = [];
  const extractor: ItemExtractor = {
    extract(request) {
      seen.push(request.request_id);
      if (request.template === "bad") {
        return failureResult(request, {
          code: CODE_INVALID_REQUEST,
          message: "invalid item",
          retryable: false,
        });
      }
      return successResult(request, { id: request.request_id });
    },
  };
  const handler = createHttpHandler(extractor, 10);
  const body = `[
    {"request_id":"one","file_url":"https://example.com/1.jpg","template":"receipt_v1"},
    {"request_id":"two","file_url":"https://example.com/2.jpg","template":"bad"},
    {"request_id":"three","file_url":"https://example.com/3.jpg","template":"invoice_v1"}
  ]`;
  const response = await call(handler, body, "application/json; charset=utf-8");
  assert.equal(response.statusCode, 200);
  const results = JSON.parse(response.body) as Result[];
  assert.deepEqual(
    results.map((result) => result.request_id),
    ["one", "two", "three"],
  );
  assert.deepEqual(
    results.map((result) => result.status),
    [STATUS_SUCCEEDED, STATUS_FAILED, STATUS_SUCCEEDED],
  );
  assert.deepEqual(seen, ["one", "two", "three"]);
  assert.equal(results[1]?.data, undefined);
});

test("HTTP batch integrates with the Veryfi backend", async () => {
  const { client, calls } = clientFor((call) => {
    const payload = JSON.parse(requestBody(call)) as { external_id: string };
    return jsonResponse(fixture(payload.external_id === "invoice" ? "invoice_response.json" : "receipt_response.json"));
  });
  const handler = createHttpHandler(new Extractor(client), 2);
  const body = `[
    {"request_id":"receipt","file_url":"https://example.com/receipt.jpg","template":"receipt_v1"},
    {"request_id":"invoice","file_url":"https://example.com/invoice.pdf","template":"invoice_v1"}
  ]`;
  const response = await call(handler, body);
  assert.equal(response.statusCode, 200, response.body);
  const results = JSON.parse(response.body) as Result[];
  assert.equal(results.length, 2);
  assert.equal(results[0]?.status, STATUS_SUCCEEDED);
  assert.equal(results[1]?.status, STATUS_SUCCEEDED);
  assert.equal((results[0]!.data as ReceiptV1).merchant, "Example Cafe");
  assert.equal((results[1]!.data as InvoiceV1).invoiceNumber, "INV-42");
  assert.equal(calls.length, 2);
});

test("HTTP null provider response is a result-level failure", async () => {
  const { client } = clientFor(jsonResponse("null"));
  const handler = createHttpHandler(new Extractor(client), 1);
  const response = await call(
    handler,
    '[{"request_id":"request","file_url":"https://example.com/receipt.jpg","template":"receipt_v1"}]',
  );
  const results = JSON.parse(response.body) as Result[];
  assert.equal(response.statusCode, 200);
  assert.equal(results.length, 1);
  assert.equal(results[0]?.status, STATUS_FAILED);
  assert.equal(results[0]?.error?.code, CODE_PROVIDER_UNAVAILABLE);
});

const invalidEnvelopes = [
  ["content type", "[]", "text/plain"],
  ["malformed", "[", "application/json"],
  ["object", "{}", "application/json"],
  ["null", "null", "application/json"],
  ["empty", "[]", "application/json"],
  ["trailing value", "[] []", "application/json"],
  ["trailing garbage", "[] xyz", "application/json"],
  ["unknown field", '[{"request_id":"one","unexpected":true}]', "application/json"],
  ["wrong field type", '[{"request_id":1}]', "application/json"],
  ["primitive item", "[1]", "application/json"],
  ["too many items", '[{"request_id":"one"},{"request_id":"two"},{"request_id":"three"}]', "application/json"],
  ["duplicate IDs", '[{"request_id":"same"},{"request_id":"same"}]', "application/json"],
] as const;

for (const [name, body, contentType] of invalidEnvelopes) {
  test(`HTTP rejects invalid batch envelope: ${name}`, async () => {
    let calls = 0;
    const handler = createHttpHandler(
      {
        extract(request) {
          calls += 1;
          return successResult(request, null);
        },
      },
      2,
    );
    const response = await call(handler, body, contentType);
    assert.equal(response.statusCode, 400);
    const output = JSON.parse(response.body) as { error: { code: string; retryable: boolean } };
    assert.equal(output.error.code, CODE_INVALID_REQUEST);
    assert.equal(output.error.retryable, false);
    assert.equal(calls, 0);
  });
}

test("HTTP trailing JSON has the specific envelope error", async () => {
  const handler = createHttpHandler(null, 1);
  const response = await call(handler, "[] []");
  assert.match(response.body, /request body must contain only one JSON array/u);
});

test("HTTP batch body limit", async () => {
  const handler = createHttpHandler(
    {
      extract(request) {
        return successResult(request, null);
      },
    },
    1,
  );
  const body = Buffer.alloc(MAX_HTTP_BODY_BYTES + 2, 32);
  body[0] = "[".charCodeAt(0);
  body[1] = "]".charCodeAt(0);
  const response = await call(handler, body);
  assert.equal(response.statusCode, 400);
});

test("HTTP routes return 405 and 404", async () => {
  const handler = createHttpHandler(null, 1);
  const method = await handler({
    method: "GET",
    rawPath: "/v1/extractions",
    headers: {},
    body: Buffer.alloc(0),
  });
  assert.equal(method.statusCode, 405);
  assert.equal(method.headers.Allow, "POST");
  const missing = await handler({
    method: "POST",
    rawPath: "/unknown",
    headers: {},
    body: Buffer.alloc(0),
  });
  assert.equal(missing.statusCode, 404);
});

test("HTTP request field matching follows Go case folding", async () => {
  const handler = createHttpHandler({
    extract(request) {
      assert.equal(request.request_id, "one");
      assert.equal(request.template, TEMPLATE_RECEIPT_V1);
      return successResult(request, null);
    },
  });
  const response = await call(handler, '[{"REQUEST_ID":"one","TEMPLATE":"receipt_v1"}]');
  assert.equal(response.statusCode, 200);
});

test("HTTP media type is case insensitive", async () => {
  const handler = createHttpHandler({
    extract(request) {
      return successResult(request, null);
    },
  });
  const response = await call(handler, '[{"request_id":"one"}]', " Application/JSON ; charset=utf-8");
  assert.equal(response.statusCode, 200);
});

test("empty request IDs do not trigger duplicate detection", async () => {
  const handler = createHttpHandler(new Extractor(null), 2);
  const response = await call(handler, '[{"template":"receipt_v1"},{"template":"receipt_v1"}]');
  assert.equal(response.statusCode, 200);
  const results = JSON.parse(response.body) as Result[];
  assert.equal(results.length, 2);
  assert.equal(results[0]?.error?.code, CODE_INVALID_REQUEST);
  assert.equal(results[1]?.error?.code, CODE_INVALID_REQUEST);
});

test("null extractor produces independent configuration failures", async () => {
  const handler = createHttpHandler(null, 1);
  const request: ExtractionRequest = validRequest();
  const response = await call(handler, `[${JSON.stringify(request)}]`);
  const results = JSON.parse(response.body) as Result[];
  assert.equal(results[0]?.error?.code, "configuration_failure");
  assert.equal(results[0]?.error?.retryable, true);
});

test("standalone client disconnect aborts in-flight extraction", { timeout: 2_000 }, async (t) => {
  let markStarted!: () => void;
  let markAborted!: () => void;
  const started = new Promise<void>((resolve) => {
    markStarted = resolve;
  });
  const aborted = new Promise<void>((resolve) => {
    markAborted = resolve;
  });
  const extractor: ItemExtractor = {
    extract(request, context = {}) {
      markStarted();
      return new Promise<Result>((resolve) => {
        assert.ok(context.signal);
        context.signal.addEventListener(
          "abort",
          () => {
            markAborted();
            resolve(
              failureResult(request, {
                code: CODE_INVALID_REQUEST,
                message: "aborted",
                retryable: false,
              }),
            );
          },
          { once: true },
        );
      });
    },
  };
  const server = createServer(toNodeRequestListener(createHttpHandler(extractor, 1)));
  await new Promise<void>((resolve) => server.listen(0, "127.0.0.1", resolve));
  const address = server.address();
  assert.ok(address !== null && typeof address === "object");
  const socket = connect(address.port, "127.0.0.1");
  t.after(() => {
    socket.destroy();
    server.close();
  });
  await new Promise<void>((resolve) => socket.once("connect", resolve));
  const payload = `[${JSON.stringify(validRequest())}]`;
  socket.write(
    [
      "POST /v1/extractions HTTP/1.1",
      "Host: localhost",
      "Content-Type: application/json",
      `Content-Length: ${Buffer.byteLength(payload)}`,
      "Connection: close",
      "",
      payload,
    ].join("\r\n"),
  );
  await started;
  socket.destroy();
  await aborted;
});
