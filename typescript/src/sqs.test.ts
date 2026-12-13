import assert from "node:assert/strict";
import { test } from "node:test";
import { SendMessageCommand } from "@aws-sdk/client-sqs";
import { LosslessNumber } from "lossless-json";
import { ExtractionError, failureResult, successResult } from "./errors.js";
import { Extractor, type ItemExtractor } from "./extract.js";
import {
  SQSHandler,
  SQSPublisher,
  type LogAttributes,
  type ResultPublisher,
  type SQSEvent,
  type SQSClientLike,
  type StructuredLogger,
} from "./sqs.js";
import {
  CODE_CONFIGURATION,
  CODE_MAPPING_FAILED,
  CODE_PROVIDER_REJECTED,
  CODE_TIMEOUT,
  TEMPLATE_RECEIPT_V1,
  type ReceiptV1,
  type Result,
} from "./types.js";
import type { CounterMetric, Metrics } from "./observability.js";
import { clientFor, jsonResponse, validRequest } from "./test_helpers.js";

interface LogEntry {
  level: string;
  message: string;
  attributes: LogAttributes;
}

class CaptureLogger implements StructuredLogger {
  readonly entries: LogEntry[] = [];

  info(message: string, attributes: LogAttributes): void {
    this.entries.push({ level: "info", message, attributes: { ...attributes } });
  }

  warn(message: string, attributes: LogAttributes): void {
    this.entries.push({ level: "warn", message, attributes: { ...attributes } });
  }

  error(message: string, attributes: LogAttributes): void {
    this.entries.push({ level: "error", message, attributes: { ...attributes } });
  }
}

class CaptureMetrics implements Metrics {
  readonly counters: CounterMetric[] = [];
  extractionCount = 0;

  recordExtraction(): void {
    this.extractionCount += 1;
  }

  increment(name: CounterMetric): void {
    this.counters.push(name);
  }
}

function event(id: string, body: string): SQSEvent {
  return { Records: [{ messageId: id, body }] };
}

function collectingPublisher(fail = false): { publisher: ResultPublisher; published: Result[] } {
  const published: Result[] = [];
  return {
    published,
    publisher: {
      async publish(result) {
        if (fail) {
          const error = new Error("unavailable secret=https://queue.invalid/private");
          error.name = "Error https://queue.invalid/private";
          throw error;
        }
        published.push(result);
      },
    },
  };
}

const validBody = '{"request_id":"request","file_url":"https://example.com/receipt.jpg","template":"receipt_v1"}';

test("SQS publishes success and acknowledges", async () => {
  const { publisher, published } = collectingPublisher();
  const handler = new SQSHandler(
    {
      extract: (request) => successResult(request, { value: "ok" }),
    },
    publisher,
    new CaptureLogger(),
  );
  const response = await handler.handle(event("message", validBody));
  assert.deepEqual(response.batchItemFailures, []);
  assert.equal(published.length, 1);
  assert.equal(published[0]?.status, "succeeded");
});

test("SQS publishes permanent failure and acknowledges", async () => {
  const { publisher, published } = collectingPublisher();
  const handler = new SQSHandler(
    {
      extract: (request) => failureResult(request, new ExtractionError(CODE_PROVIDER_REJECTED, "rejected")),
    },
    publisher,
    new CaptureLogger(),
  );
  const response = await handler.handle(event("message", validBody));
  assert.deepEqual(response.batchItemFailures, []);
  assert.equal(published.length, 1);
  assert.ok(published[0]?.error);
});

test("SQS requeues transient failure without publishing", async () => {
  const { publisher, published } = collectingPublisher();
  const handler = new SQSHandler(
    {
      extract: (request) => failureResult(request, new ExtractionError(CODE_TIMEOUT, "timeout", true)),
    },
    publisher,
    new CaptureLogger(),
  );
  const response = await handler.handle(event("message", validBody));
  assert.deepEqual(response.batchItemFailures, [{ itemIdentifier: "message" }]);
  assert.equal(published.length, 0);
});

test("SQS retry logging is safe and diagnostic", async () => {
  const logger = new CaptureLogger();
  const { publisher } = collectingPublisher();
  const handler = new SQSHandler(
    {
      extract: (request) => failureResult(request, new ExtractionError(CODE_TIMEOUT, "timeout", true)),
    },
    publisher,
    logger,
  );
  const input = event(
    "message",
    '{"request_id":"request","file_url":"https://example.com/private.jpg?signature=secret","template":"receipt_v1"}',
  );
  await handler.handle(input);
  const text = JSON.stringify(logger.entries);
  for (const expected of ["message", "request", "receipt_v1", CODE_TIMEOUT, "SQS extraction will be retried"]) {
    assert.equal(text.includes(expected), true, expected);
  }
  assert.equal(text.includes("example.com"), false);
  assert.equal(text.includes("signature=secret"), false);
  assert.equal(text.includes("file_url"), false);
});

test("SQS retries null provider response without publishing", async () => {
  const { client } = clientFor(jsonResponse("null"));
  const { publisher, published } = collectingPublisher();
  const handler = new SQSHandler(new Extractor(client), publisher, new CaptureLogger());
  const response = await handler.handle(event("message", validBody));
  assert.deepEqual(response.batchItemFailures, [{ itemIdentifier: "message" }]);
  assert.equal(published.length, 0);
});

test("SQS retries when result publication fails and sanitizes the error", async () => {
  const logger = new CaptureLogger();
  const { publisher } = collectingPublisher(true);
  const handler = new SQSHandler(
    {
      extract: (request) => successResult(request, null),
    },
    publisher,
    logger,
  );
  const response = await handler.handle(event("message", validBody));
  assert.deepEqual(response.batchItemFailures, [{ itemIdentifier: "message" }]);
  assert.equal(logger.entries[0]?.message, "SQS result publication failed");
  const text = JSON.stringify(logger.entries);
  assert.equal(text.includes("unavailable"), false);
  assert.equal(text.includes("queue.invalid"), false);
  assert.equal(text.includes("secret="), false);
  assert.equal(logger.entries[0]?.attributes.error_type, "Error");
});

test("SQS rejects AnyDocs before extraction and publishes permanent failure", async () => {
  let calls = 0;
  const { publisher, published } = collectingPublisher();
  const handler = new SQSHandler(
    {
      extract(request) {
        calls += 1;
        return successResult(request, null);
      },
    },
    publisher,
    new CaptureLogger(),
  );
  const response = await handler.handle(
    event(
      "message",
      '{"request_id":"request","file_url":"https://example.com/proof.jpg","template":"delivery_proof_v1"}',
    ),
  );
  assert.deepEqual(response.batchItemFailures, []);
  assert.equal(calls, 0);
  assert.equal(published.length, 1);
  assert.equal(published[0]?.error?.retryable, false);
  assert.match(published[0]?.error?.message ?? "", /only through HTTP/u);
});

test("SQS rejects base64 before extraction", async () => {
  let calls = 0;
  const { publisher, published } = collectingPublisher();
  const handler = new SQSHandler(
    {
      extract(request) {
        calls += 1;
        return successResult(request, null);
      },
    },
    publisher,
    new CaptureLogger(),
  );
  const response = await handler.handle(
    event("message", '{"request_id":"request","file_data":"YQ==","file_name":"a.jpg","template":"receipt_v1"}'),
  );
  assert.deepEqual(response.batchItemFailures, []);
  assert.equal(calls, 0);
  assert.equal(published.length, 1);
  assert.match(published[0]?.error?.message ?? "", /file_url only/u);
});

test("SQS handles malformed input and a partial batch independently", async () => {
  const { publisher, published } = collectingPublisher();
  const handler = new SQSHandler(
    {
      extract: (request) => successResult(request, null),
    },
    publisher,
    new CaptureLogger(),
  );
  const response = await handler.handle({
    Records: [
      { messageId: "bad-json", body: "{" },
      { messageId: "trailing", body: "{} {}" },
      { messageId: "unknown", body: '{"unknown":true}' },
      { messageId: "good", body: validBody },
    ],
  });
  assert.deepEqual(response.batchItemFailures, []);
  assert.equal(published.length, 4);
  for (let index = 0; index < 3; index += 1) {
    assert.equal(published[index]?.status, "failed");
    assert.notEqual(published[index]?.request_id, "");
  }
  assert.deepEqual(
    published.slice(0, 3).map((result) => result.request_id),
    ["bad-json", "trailing", "unknown"],
  );
  assert.equal(published[3]?.status, "succeeded");
});

test("SQS transport validation uses the message ID", async () => {
  const { publisher, published } = collectingPublisher();
  const handler = new SQSHandler(new Extractor(null), publisher, new CaptureLogger());
  const response = await handler.handle(
    event("message", '{"file_data":"YQ==","file_name":"a.jpg","template":"receipt_v1"}'),
  );
  assert.deepEqual(response.batchItemFailures, []);
  assert.equal(published.length, 1);
  assert.equal(published[0]?.request_id, "message");
});

test("SQS uses message ID for a missing request ID", async () => {
  const { publisher, published } = collectingPublisher();
  const handler = new SQSHandler(new Extractor(null), publisher, new CaptureLogger());
  const response = await handler.handle(
    event("message", '{"file_url":"https://example.com/receipt.jpg","template":"receipt_v1"}'),
  );
  assert.deepEqual(response.batchItemFailures, []);
  assert.equal(published[0]?.request_id, "message");
  assert.equal(published[0]?.error?.code, "invalid_request");
});

test("SQS null body follows struct decoding and gets a permanent result", async () => {
  const { publisher, published } = collectingPublisher();
  const handler = new SQSHandler(new Extractor(null), publisher, new CaptureLogger());
  const response = await handler.handle(event("message", "null"));
  assert.deepEqual(response.batchItemFailures, []);
  assert.equal(published[0]?.request_id, "message");
  assert.equal(published[0]?.error?.code, "invalid_request");
});

test("SQS mixed batch returns only retryable message IDs", async () => {
  const { publisher, published } = collectingPublisher();
  const extractor: ItemExtractor = {
    extract(request) {
      if (request.request_id === "permanent") {
        return failureResult(request, new ExtractionError(CODE_PROVIDER_REJECTED, "rejected"));
      }
      if (request.request_id === "retry") {
        return failureResult(request, new ExtractionError(CODE_TIMEOUT, "timeout", true));
      }
      return successResult(request, null);
    },
  };
  const handler = new SQSHandler(extractor, publisher, new CaptureLogger());
  const response = await handler.handle({
    Records: [
      {
        messageId: "success-message",
        body: '{"request_id":"success","file_url":"https://example.com/receipt.jpg","template":"receipt_v1"}',
      },
      {
        messageId: "permanent-message",
        body: '{"request_id":"permanent","file_url":"https://example.com/receipt.jpg","template":"receipt_v1"}',
      },
      {
        messageId: "retry-message",
        body: '{"request_id":"retry","file_url":"https://example.com/receipt.jpg","template":"receipt_v1"}',
      },
    ],
  });
  assert.deepEqual(response.batchItemFailures, [{ itemIdentifier: "retry-message" }]);
  assert.equal(published.length, 2);
  assert.deepEqual(
    published.map((result) => result.request_id),
    ["success", "permanent"],
  );
});

test("SQS publication failure adds only the failed publication to the retry set", async () => {
  let attempts = 0;
  const publisher: ResultPublisher = {
    async publish() {
      attempts += 1;
      if (attempts === 2) {
        throw new Error("failed");
      }
    },
  };
  const handler = new SQSHandler(
    {
      extract: (request) => successResult(request, null),
    },
    publisher,
    new CaptureLogger(),
  );
  const response = await handler.handle({
    Records: [
      { messageId: "one", body: validBody.replace('"request"', '"one"') },
      { messageId: "two", body: validBody.replace('"request"', '"two"') },
      { messageId: "three", body: validBody.replace('"request"', '"three"') },
    ],
  });
  assert.deepEqual(response.batchItemFailures, [{ itemIdentifier: "two" }]);
});

test("SQS repeated delivery can publish duplicate results", async () => {
  const { publisher, published } = collectingPublisher();
  const handler = new SQSHandler(
    {
      extract: (request) => successResult(request, null),
    },
    publisher,
    new CaptureLogger(),
  );
  const input = event("message", validBody);
  await handler.handle(input);
  await handler.handle(input);
  assert.equal(published.length, 2);
});

test("SQS missing publisher configuration is retryable", async () => {
  const handler = new SQSHandler(null, null, new CaptureLogger());
  const response = await handler.handle(event("message", validBody));
  assert.deepEqual(response.batchItemFailures, [{ itemIdentifier: "message" }]);
});

test("SQS validation failures emit metrics and correlated logs", async () => {
  const metrics = new CaptureMetrics();
  const logger = new CaptureLogger();
  const handler = new SQSHandler(null, collectingPublisher().publisher, logger, metrics);
  const event: SQSEvent = {
    Records: [
      { messageId: "malformed", body: "{" },
      { messageId: "anydocs", body: validBody.replace(TEMPLATE_RECEIPT_V1, "delivery_proof_v1") },
      {
        messageId: "base64",
        body: '{"request_id":"base64","file_data":"YQ==","file_name":"a.jpg","template":"receipt_v1"}',
      },
    ],
  };
  const response = await handler.handle(event);
  assert.deepEqual(response.batchItemFailures, []);
  assert.equal(metrics.extractionCount, 3);
  const extractionLogs = logger.entries.filter((entry) => entry.message === "OCR extraction failed");
  assert.equal(extractionLogs.length, 3);
  assert.deepEqual(
    extractionLogs.map((entry) => entry.attributes.message_id),
    ["malformed", "anydocs", "base64"],
  );
  for (const entry of extractionLogs) {
    assert.ok(entry.attributes.request_id);
  }
});

test("SQS extractor rejection preserves the permanent per-item result", async () => {
  const { publisher, published } = collectingPublisher();
  const handler = new SQSHandler(
    {
      extract: () => {
        throw new Error("unexpected");
      },
    },
    publisher,
    new CaptureLogger(),
  );
  const response = await handler.handle(event("message", validBody));
  assert.deepEqual(response.batchItemFailures, []);
  assert.equal(published.length, 1);
  assert.equal(published[0]?.error?.code, CODE_MAPPING_FAILED);
  assert.equal(published[0]?.error?.retryable, false);
});

test("SQS emits retry and publication failure metrics", async () => {
  const retryMetrics = new CaptureMetrics();
  const retryHandler = new SQSHandler(
    {
      extract: (request) => failureResult(request, new ExtractionError(CODE_TIMEOUT, "timeout", true)),
    },
    collectingPublisher().publisher,
    new CaptureLogger(),
    retryMetrics,
  );
  await retryHandler.handle(event("retry", validBody));
  assert.deepEqual(retryMetrics.counters, ["SQSRetries"]);
  assert.equal(retryMetrics.extractionCount, 1);

  const publicationMetrics = new CaptureMetrics();
  const publicationHandler = new SQSHandler(
    {
      extract: (request) => successResult(request, null),
    },
    collectingPublisher(true).publisher,
    new CaptureLogger(),
    publicationMetrics,
  );
  await publicationHandler.handle(event("publication", validBody));
  assert.deepEqual(publicationMetrics.counters, ["SQSResultPublishFailures", "SQSRetries"]);
  assert.equal(publicationMetrics.extractionCount, 1);
});

test("SQS publisher sends exactly one result object per message", async () => {
  let sent: SendMessageCommand | undefined;
  const client: SQSClientLike = {
    async send(command) {
      sent = command;
      return {};
    },
  };
  const publisher = new SQSPublisher(client, "queue");
  const data: ReceiptV1 = {
    merchant: null,
    date: null,
    currency: null,
    subtotal: null,
    tax: null,
    tip: null,
    discount: null,
    total: null,
    lineItems: [
      {
        description: null,
        quantity: new LosslessNumber("9007199254740993"),
        unitPrice: null,
        total: null,
        sku: null,
      },
    ],
  };
  const result = successResult(validRequest(), data);
  await publisher.publish(result);
  assert.ok(sent);
  assert.equal(sent.input.QueueUrl, "queue");
  const body = sent.input.MessageBody ?? "";
  assert.equal(body.startsWith("{"), true);
  assert.equal(body.startsWith("["), false);
  assert.match(body, /"quantity":9007199254740993/u);
  const decoded = JSON.parse(body) as Result;
  assert.equal(decoded.request_id, result.request_id);
});

test("SQS publisher requires configuration", async () => {
  await assert.rejects(new SQSPublisher(null, "queue").publish(successResult(validRequest(), null)), /not configured/u);
  await assert.rejects(
    new SQSPublisher({ send: async () => ({}) }, "").publish(successResult(validRequest(), null)),
    /not configured/u,
  );
});

test("SQS extractor absence produces a retryable configuration result", async () => {
  const logger = new CaptureLogger();
  const handler = new SQSHandler(null, collectingPublisher().publisher, logger);
  const response = await handler.handle(event("message", validBody));
  assert.deepEqual(response.batchItemFailures, [{ itemIdentifier: "message" }]);
  assert.equal(logger.entries[0]?.attributes.error_code, CODE_CONFIGURATION);
  assert.equal(TEMPLATE_RECEIPT_V1, "receipt_v1");
});
