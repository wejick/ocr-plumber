import { Logger as PowertoolsLogger } from "@aws-lambda-powertools/logger";
import { Metrics as PowertoolsMetrics, MetricUnit } from "@aws-lambda-powertools/metrics";
import type { Context as LambdaContext } from "aws-lambda";
import { performance } from "node:perf_hooks";
import { ExtractionError, failureResult } from "./errors.js";
import type { ItemExtractor } from "./extract.js";
import {
  CODE_CONFIGURATION,
  SUPPORTED_TEMPLATES,
  type ErrorCode,
  type ExtractionRequest,
  type RequestContext,
  type Result,
} from "./types.js";

export type Transport = "http" | "sqs";
export type CounterMetric = "SQSRetries" | "SQSResultPublishFailures";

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

export const powertoolsLogger = new PowertoolsLogger({ serviceName: "ocr-plumber" });

export function injectLambdaContext(context: unknown): void {
  if (context !== null && typeof context === "object") {
    powertoolsLogger.addContext(context as LambdaContext);
  }
}

function logAttributes(attributes: LogAttributes): Record<string, unknown> {
  const result: Record<string, unknown> = {};
  for (const [key, value] of Object.entries(attributes)) {
    if (value !== undefined) {
      result[key] = value;
    }
  }
  return result;
}

export class PowertoolsStructuredLogger implements StructuredLogger {
  constructor(private readonly logger: PowertoolsLogger = powertoolsLogger) {}

  info(message: string, attributes: LogAttributes): void {
    this.logger.info(message, logAttributes(attributes));
  }

  warn(message: string, attributes: LogAttributes): void {
    this.logger.warn(message, logAttributes(attributes));
  }

  error(message: string, attributes: LogAttributes): void {
    this.logger.error(message, logAttributes(attributes));
  }
}

export const jsonLogger: StructuredLogger = new PowertoolsStructuredLogger();

interface MetricValue {
  name: string;
  unit: (typeof MetricUnit)[keyof typeof MetricUnit];
  value: number;
}

export class CloudWatchMetrics implements Metrics {
  private readonly metrics: PowertoolsMetrics;

  constructor(
    metrics: PowertoolsMetrics = new PowertoolsMetrics({ namespace: "OCRPlumber", serviceName: "ocr-plumber" }),
  ) {
    this.metrics = metrics;
  }

  recordExtraction(result: Result, durationMs: number): void {
    this.emit(result.template, [
      { name: "Extractions", unit: MetricUnit.Count, value: 1 },
      { name: "ExtractionSuccesses", unit: MetricUnit.Count, value: result.status === "succeeded" ? 1 : 0 },
      { name: "ExtractionFailures", unit: MetricUnit.Count, value: result.status === "failed" ? 1 : 0 },
      {
        name: "ExtractionLatency",
        unit: MetricUnit.Milliseconds,
        value: Math.max(0, Math.round(durationMs)),
      },
    ]);
  }

  increment(name: CounterMetric, template: string): void {
    this.emit(template, [{ name, unit: MetricUnit.Count, value: 1 }]);
  }

  private emit(template: string, values: MetricValue[]): void {
    this.metrics.addDimensions({
      Template: SUPPORTED_TEMPLATES.has(template) ? template : "unknown",
    });
    for (const value of values) {
      this.metrics.addMetric(value.name, value.unit, value.value);
    }
    this.metrics.publishStoredMetrics();
  }
}

export const cloudWatchMetrics = new CloudWatchMetrics();
export const productionObservability: Observability = {
  logger: jsonLogger,
  metrics: cloudWatchMetrics,
};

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
    result = failureResult(request, new ExtractionError(CODE_CONFIGURATION, "extractor is not configured", true));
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
