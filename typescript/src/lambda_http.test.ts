import assert from "node:assert/strict";
import { test } from "node:test";
import { successResult } from "./errors.js";
import { createHttpHandler, type HttpHandler } from "./http.js";
import { createFunctionUrlHandler, type FunctionUrlEvent } from "./lambda_http.js";
import type { Result } from "./types.js";

const body = '[{"request_id":"request","file_url":"https://example.com/receipt.jpg","template":"receipt_v1"}]';

function event(): FunctionUrlEvent {
  return {
    rawPath: "/v1/extractions",
    rawQueryString: "",
    headers: { host: "example.com", "content-type": "application/json" },
    body,
    requestContext: { http: { method: "POST" } },
  };
}

function application(): HttpHandler {
  return createHttpHandler(
    {
      extract(request) {
        return successResult(request, { source: "lambda" });
      },
    },
    1,
  );
}

test("Function URL handler adapts the HTTP batch", async () => {
  const handler = createFunctionUrlHandler(application());
  const response = await handler(event());
  assert.equal(response.statusCode, 200);
  assert.equal(response.headers["Content-Type"], "application/json");
  const results = JSON.parse(response.body) as Result[];
  assert.equal(results.length, 1);
  assert.equal(results[0]?.request_id, "request");
  assert.deepEqual(results[0]?.data, { source: "lambda" });
});

test("Function URL handler decodes base64 bodies", async () => {
  const handler = createFunctionUrlHandler(application());
  const input = event();
  input.body = Buffer.from(body).toString("base64");
  input.isBase64Encoded = true;
  const response = await handler(input);
  assert.equal(response.statusCode, 200);
});

test("Function URL handler accepts CRLF in base64 like the Go decoder", async () => {
  const handler = createFunctionUrlHandler(application());
  const input = event();
  const encoded = Buffer.from(body).toString("base64");
  input.body = `${encoded.slice(0, 20)}\r\n${encoded.slice(20)}`;
  input.isBase64Encoded = true;
  const response = await handler(input);
  assert.equal(response.statusCode, 200);
});

test("Function URL handler rejects invalid base64 without invoking HTTP", async () => {
  let called = false;
  const handler = createFunctionUrlHandler(async () => {
    called = true;
    return { statusCode: 404, headers: {}, body: "" };
  });
  const input = event();
  input.body = "not-base64";
  input.isBase64Encoded = true;
  const response = await handler(input);
  assert.equal(response.statusCode, 400);
  assert.equal(response.body, "invalid base64 request body");
  assert.equal(response.headers["Content-Type"], "text/plain");
  assert.equal(called, false);
});

test("Function URL omitted body follows normal GET routing", async () => {
  const handler = createFunctionUrlHandler(application());
  const input = event();
  delete input.body;
  input.requestContext.http.method = "GET";
  const response = await handler(input);
  assert.equal(response.statusCode, 405);
});

test("Function URL omitted body follows normal POST validation", async () => {
  const handler = createFunctionUrlHandler(application());
  const input = event();
  delete input.body;
  const response = await handler(input);
  assert.equal(response.statusCode, 400);
  assert.match(response.body, /valid JSON array/u);
});

test("Function URL handler rejects an invalid HTTP method", async () => {
  const handler = createFunctionUrlHandler(application());
  const input = event();
  input.requestContext.http.method = "BAD METHOD";
  const response = await handler(input);
  assert.equal(response.statusCode, 400);
  assert.equal(response.body, "invalid HTTP request");
});
