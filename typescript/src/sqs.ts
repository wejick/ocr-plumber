import { SendMessageCommand, type SendMessageCommandInput, type SQSClient } from "@aws-sdk/client-sqs";
import { ExtractionError, failureResult } from "./errors.js";
import type { ItemExtractor } from "./extract.js";
import { decodeExtractionRequest } from "./http.js";
import { firstJsonValue, hasTrailingJson, stringifyJson } from "./json.js";
import {
  extractWithObservability,
  jsonLogger,
  observeResult,
  type LogAttributes,
  type Metrics,
  type StructuredLogger,
} from "./observability.js";
import {
  CODE_INVALID_REQUEST,
  TEMPLATE_DELIVERY_PROOF_V1,
  type ExtractionRequest,
  type RequestContext,
  type Result,
} from "./types.js";

export interface SQSClientLike {
  send(command: SendMessageCommand, options?: { abortSignal?: AbortSignal }): Promise<unknown>;
}

export interface ResultPublisher {
  publish(result: Result, context?: RequestContext): Promise<void>;
}

export interface SQSMessage {
  messageId: string;
  body: string;
}

export interface SQSEvent {
  Records: SQSMessage[];
}

export interface SQSBatchResponse {
  batchItemFailures: Array<{ itemIdentifier: string }>;
}

export type { LogAttributes, StructuredLogger } from "./observability.js";

export class SQSPublisher implements ResultPublisher {
  private readonly client: SQSClientLike | SQSClient | null;
  private readonly queueURL: string;

  constructor(client: SQSClientLike | SQSClient | null, queueURL: string) {
    this.client = client;
    this.queueURL = queueURL;
  }

  async publish(result: Result, context: RequestContext = {}): Promise<void> {
    if (this.client === null || this.queueURL === "") {
      throw new Error("SQS publisher is not configured");
    }
    const input: SendMessageCommandInput = {
      QueueUrl: this.queueURL,
      MessageBody: stringifyJson(result),
    };
    try {
      const command = new SendMessageCommand(input);
      if (context.signal === undefined) {
        await this.client.send(command);
      } else {
        await this.client.send(command, { abortSignal: context.signal });
      }
    } catch (error) {
      throw new Error("publish result", { cause: error });
    }
  }
}

export class SQSHandler {
  private readonly extractor: ItemExtractor | null;
  private readonly publisher: ResultPublisher | null;
  private readonly logger: StructuredLogger;
  private readonly metrics: Metrics | undefined;

  constructor(
    extractor: ItemExtractor | null,
    publisher: ResultPublisher | null,
    logger: StructuredLogger = jsonLogger,
    metrics?: Metrics,
  ) {
    this.extractor = extractor;
    this.publisher = publisher;
    this.logger = logger;
    this.metrics = metrics;
  }

  async handle(event: SQSEvent, context: RequestContext = {}): Promise<SQSBatchResponse> {
    const response: SQSBatchResponse = { batchItemFailures: [] };
    for (const message of event.Records) {
      let request: ExtractionRequest;
      let validationError: ExtractionError | null = null;
      try {
        request = decodeSQSRequest(message.body);
        validationError = validateSQSRequest(request);
      } catch {
        request = { request_id: message.messageId, template: "" };
        validationError = new ExtractionError(
          CODE_INVALID_REQUEST,
          "SQS body must contain one valid extraction object",
        );
      }
      if (validationError !== null) {
        const result = failureResult(request, validationError);
        ensureRequestId(result, message.messageId);
        observeResult(
          result,
          "sqs",
          0,
          this.metrics === undefined ? undefined : { logger: this.logger, metrics: this.metrics },
          message.messageId,
        );
        if (!(await this.publish(message.messageId, result, context))) {
          response.batchItemFailures.push({ itemIdentifier: message.messageId });
        }
        continue;
      }
      const result = await extractWithObservability(
        this.extractor,
        request,
        "sqs",
        context,
        this.metrics === undefined ? undefined : { logger: this.logger, metrics: this.metrics },
        message.messageId,
      );
      if (result.error?.retryable === true) {
        this.metrics?.increment("SQSRetries", result.template);
        this.logger.warn("SQS extraction will be retried", {
          message_id: message.messageId,
          request_id: result.request_id,
          template: result.template,
          error_code: result.error.code,
        });
        response.batchItemFailures.push({ itemIdentifier: message.messageId });
        continue;
      }
      ensureRequestId(result, message.messageId);
      if (!(await this.publish(message.messageId, result, context))) {
        response.batchItemFailures.push({ itemIdentifier: message.messageId });
      }
    }
    return response;
  }

  private async publish(messageID: string, result: Result, context: RequestContext): Promise<boolean> {
    const attributes: LogAttributes = {
      message_id: messageID,
      request_id: result.request_id,
      template: result.template,
      status: result.status,
    };
    if (result.error !== undefined) {
      attributes.error_code = result.error.code;
    }
    try {
      if (this.publisher === null) {
        throw new Error("SQS publisher is not configured");
      }
      await this.publisher.publish(result, context);
    } catch (error) {
      this.metrics?.increment("SQSResultPublishFailures", result.template);
      this.metrics?.increment("SQSRetries", result.template);
      const errorName = error instanceof Error ? error.name : "Error";
      attributes.error_type = /^[A-Za-z][A-Za-z0-9]{0,63}$/u.test(errorName) ? errorName : "Error";
      this.logger.error("SQS result publication failed", attributes);
      return false;
    }
    this.logger.info("SQS result published", attributes);
    return true;
  }
}

export function decodeSQSRequest(body: string): ExtractionRequest {
  const { first, rest } = firstJsonValue(body);
  let value: unknown;
  try {
    value = JSON.parse(first);
  } catch (error) {
    throw new Error("invalid SQS JSON", { cause: error });
  }
  if (hasTrailingJson(rest)) {
    throw new Error("multiple JSON values");
  }
  return decodeExtractionRequest(value);
}

function validateSQSRequest(request: ExtractionRequest): ExtractionError | null {
  if (request.template === TEMPLATE_DELIVERY_PROOF_V1) {
    return new ExtractionError(CODE_INVALID_REQUEST, "delivery_proof_v1 is supported only through HTTP");
  }
  if ((request.file_data ?? "") !== "") {
    return new ExtractionError(CODE_INVALID_REQUEST, "SQS supports file_url only");
  }
  return null;
}

function ensureRequestId(result: Result, messageID: string): void {
  if (result.request_id === "") {
    result.request_id = messageID;
  }
}
