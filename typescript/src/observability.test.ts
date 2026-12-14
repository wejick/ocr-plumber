import assert from "node:assert/strict";
import { test } from "node:test";
import { ExtractionError, successResult } from "./errors.js";
import {
  CloudWatchMetrics,
  extractWithObservability,
  type CounterMetric,
  type LogAttributes,
  type Metrics,
  type Observability,
} from "./observability.js";
import { CODE_MAPPING_FAILED, CODE_TIMEOUT, type Result } from "./types.js";
import { validRequest } from "./test_helpers.js";

class CaptureMetrics implements Metrics {
  readonly results: Array<{ result: Result; durationMs: number }> = [];
  readonly counters: CounterMetric[] = [];

  recordExtraction(result: Result, durationMs: number): void {
    this.results.push({ result, durationMs });
  }

  increment(name: CounterMetric): void {
    this.counters.push(name);
  }
}

class CaptureLogger {
  readonly entries: Array<{ level: string; message: string; attributes: LogAttributes }> = [];

  info(message: string, attributes: LogAttributes): void {
    this.entries.push({ level: "info", message, attributes });
  }

  warn(message: string, attributes: LogAttributes): void {
    this.entries.push({ level: "warn", message, attributes });
  }

  error(message: string, attributes: LogAttributes): void {
    this.entries.push({ level: "error", message, attributes });
  }
}

function observability(): { value: Observability; metrics: CaptureMetrics; logger: CaptureLogger } {
  const metrics = new CaptureMetrics();
  const logger = new CaptureLogger();
  return { value: { metrics, logger }, metrics, logger };
}

function captureMetricLines(run: () => void): string[] {
  const lines: string[] = [];
  const original = process.stdout.write.bind(process.stdout);
  process.stdout.write = ((chunk: unknown) => {
    lines.push(String(chunk).trim());
    return true;
  }) as typeof process.stdout.write;
  try {
    run();
  } finally {
    process.stdout.write = original;
  }
  return lines.filter((line) => line.startsWith("{"));
}

test("CloudWatch EMF extraction metrics have useful values and bounded dimensions", () => {
  const request = validRequest();
  const lines = captureMetricLines(() => {
    const metrics = new CloudWatchMetrics();
    metrics.recordExtraction(successResult(request, { ok: true }), 12.4);
    metrics.recordExtraction(
      {
        request_id: request.request_id,
        template: request.template,
        status: "failed",
        error: new ExtractionError(CODE_TIMEOUT, "timeout", true),
      },
      5,
    );
    metrics.increment("SQSRetries", request.template);
    metrics.increment("SQSResultPublishFailures", request.template);
  });
  assert.equal(lines.length, 4);
  const success = JSON.parse(lines[0]!) as Record<string, any>;
  const failure = JSON.parse(lines[1]!) as Record<string, any>;
  const retry = JSON.parse(lines[2]!) as Record<string, any>;
  const publication = JSON.parse(lines[3]!) as Record<string, any>;
  assert.equal(success._aws.CloudWatchMetrics[0].Namespace, "OCRPlumber");
  assert.deepEqual(success._aws.CloudWatchMetrics[0].Dimensions, [["service", "Template"]]);
  assert.equal(success.service, "ocr-plumber");
  assert.equal(success.Template, "receipt_v1");
  assert.equal(success.Extractions, 1);
  assert.equal(success.ExtractionSuccesses, 1);
  assert.equal(success.ExtractionFailures, 0);
  assert.equal(success.ExtractionLatency, 12);
  assert.equal(failure.ExtractionSuccesses, 0);
  assert.equal(failure.ExtractionFailures, 1);
  assert.equal(retry.SQSRetries, 1);
  assert.equal(publication.SQSResultPublishFailures, 1);
  for (const line of lines) {
    assert.equal(line.includes("request-1"), false);
    assert.equal(line.includes("request_id"), false);
    assert.equal(line.includes("message_id"), false);
  }
});

test("unsupported metric templates normalize to unknown", () => {
  const attackerControlled = `x${"1".repeat(1_000)}`;
  const lines = captureMetricLines(() => new CloudWatchMetrics().increment("SQSRetries", attackerControlled));
  const document = JSON.parse(lines[0]!) as Record<string, any>;
  assert.equal(document.Template, "unknown");
  assert.equal(lines[0]!.includes(attackerControlled), false);
});

test("extractor rejection preserves the per-item failure contract", async () => {
  const result = await extractWithObservability(
    {
      extract: () => {
        throw new Error("unexpected");
      },
    },
    validRequest(),
    "sqs",
  );
  assert.equal(result.status, "failed");
  assert.equal(result.error?.code, CODE_MAPPING_FAILED);
  assert.equal(result.error?.retryable, false);
});

test("observed extraction emits structured logs and metrics without document data", async () => {
  const { value, metrics, logger } = observability();
  const request = validRequest();
  const result = await extractWithObservability(
    {
      extract: (input) => successResult(input, { value: "ok" }),
    },
    request,
    "http",
    undefined,
    value,
  );
  assert.equal(result.status, "succeeded");
  assert.equal(logger.entries.length, 1);
  const entry = logger.entries[0]!;
  assert.equal(entry.message, "OCR extraction completed");
  assert.equal(entry.attributes.transport, "http");
  assert.equal(entry.attributes.request_id, request.request_id);
  assert.ok(entry.attributes.duration_ms !== undefined && entry.attributes.duration_ms >= 0);
  assert.equal(JSON.stringify(entry.attributes).includes("example.com"), false);
  assert.equal(metrics.results.length, 1);
  assert.equal(metrics.results[0]?.result, result);
});
