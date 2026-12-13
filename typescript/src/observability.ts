import { performance } from "node:perf_hooks";
import { ExtractionError, failureResult } from "./errors.js";
import type { ItemExtractor } from "./extract.js";
import {
  CODE_CONFIGURATION,
  TEMPLATE_DELIVERY_PROOF_V1,
  TEMPLATE_INVOICE_V1,
  TEMPLATE_RECEIPT_V1,
  type ErrorCode,
  type ExtractionRequest,
  type RequestContext,
  type Result,
} from "./types.js";

export type Transport = "http" | "sqs";
export type CounterMetric = "SQSRetries" | "SQSResultPublishFailures";

const metricTemplates: Set<string> = new Set([TEMPLATE_RECEIPT_V1, TEMPLATE_INVOICE_V1, TEMPLATE_DELIVERY_PROOF_V1]);

export interface LogAttributes {
  message_id?: string;
  request_id?: string;
  template?: string;
  status?: string;
  component?: string;
  port?: string;
  error_code?: ErrorCode;
  error_type?: string;
  transport?: Transport;
  duration_ms?: number;
}

export interface StructuredLogger {
  info(message: string, attributes: LogAttributes): void;
  warn(message: string, attributes: LogAttributes): void;
  error(message: string, attributes: LogAttributes): void;
}

export interface Metrics {
  recordExtraction(result: Result, durationMs: number): void;
  increment(name: CounterMetric, template: string): void;
}

export interface Observability {
  logger: StructuredLogger;
  metrics: Metrics;
}

function writeLog(level: "info" | "warn" | "error", message: string, attributes: LogAttributes): void {
  const entry = JSON.stringify({ timestamp: new Date().toISOString(), level, message, ...attributes });
  if (level === "error") {
    console.error(entry);
  } else if (level === "warn") {
    console.warn(entry);
  } else {
    console.info(entry);
  }
}

export const jsonLogger: StructuredLogger = {
  info: (message, attributes) => writeLog("info", message, attributes),
  warn: (message, attributes) => writeLog("warn", message, attributes),
  error: (message, attributes) => writeLog("error", message, attributes),
};

interface MetricValue {
  name: string;
  unit: "Count" | "Milliseconds";
  value: number;
}

export class CloudWatchMetrics implements Metrics {
  private readonly write: (line: string) => void;

  constructor(write: (line: string) => void = (line) => console.log(line)) {
    this.write = write;
  }

  recordExtraction(result: Result, durationMs: number): void {
    this.emit(result.template, [
      { name: "Extractions", unit: "Count", value: 1 },
      { name: "ExtractionSuccesses", unit: "Count", value: result.status === "succeeded" ? 1 : 0 },
      { name: "ExtractionFailures", unit: "Count", value: result.status === "failed" ? 1 : 0 },
      { name: "ExtractionLatency", unit: "Milliseconds", value: Math.max(0, Math.round(durationMs)) },
    ]);
  }

  increment(name: CounterMetric, template: string): void {
    this.emit(template, [{ name, unit: "Count", value: 1 }]);
  }

  private emit(template: string, values: MetricValue[]): void {
    const document: Record<string, unknown> = {
      _aws: {
        Timestamp: Date.now(),
        CloudWatchMetrics: [
          {
            Namespace: "OCRPlumber",
            Dimensions: [["Template"]],
            Metrics: values.map(({ name, unit }) => ({ Name: name, Unit: unit })),
          },
        ],
      },
      Template: metricTemplates.has(template) ? template : "unknown",
    };
    for (const value of values) {
      document[value.name] = value.value;
    }
    this.write(JSON.stringify(document));
  }
}

export const cloudWatchMetrics = new CloudWatchMetrics();
export const productionObservability: Observability = { logger: jsonLogger, metrics: cloudWatchMetrics };

export async function extractWithObservability(
  extractor: ItemExtractor | null,
  request: ExtractionRequest,
  transport: Transport,
  context?: RequestContext,
  observability?: Observability,
  messageID?: string,
): Promise<Result> {
  const started = performance.now();
  let result: Result;
  if (extractor === null) {
    result = failureResult(
      request,
      new ExtractionError(CODE_CONFIGURATION, "extractor is not configured", true),
    );
  } else {
    try {
      result = await extractor.extract(request, context);
    } catch (error) {
      result = failureResult(request, error);
    }
  }
  const durationMs = Math.max(0, Math.round(performance.now() - started));
  return observeResult(result, transport, durationMs, observability, messageID);
}

export function observeResult(
  result: Result,
  transport: Transport,
  durationMs: number,
  observability?: Observability,
  messageID?: string,
): Result {
  if (result.request_id === "" && messageID !== undefined) {
    result.request_id = messageID;
  }
  if (observability === undefined) {
    return result;
  }
  const attributes: LogAttributes = {
    request_id: result.request_id,
    template: result.template,
    status: result.status,
    transport,
    duration_ms: durationMs,
  };
  if (messageID !== undefined) {
    attributes.message_id = messageID;
  }
  if (result.error !== undefined) {
    attributes.error_code = result.error.code;
    observability.logger.warn("OCR extraction failed", attributes);
  } else {
    observability.logger.info("OCR extraction completed", attributes);
  }
  observability.metrics.recordExtraction(result, durationMs);
  return result;
}
