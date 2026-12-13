import { ExtractionError, failureResult, mappingFailure, successResult } from "./errors.js";
import { mapDeliveryProof, mapInvoice, mapReceipt } from "./mappers.js";
import type { VeryfiClient } from "./veryfi.js";
import {
  CODE_CONFIGURATION,
  CODE_UNKNOWN_TEMPLATE,
  TEMPLATE_DELIVERY_PROOF_V1,
  TEMPLATE_INVOICE_V1,
  TEMPLATE_RECEIPT_V1,
  type ExtractionData,
  type ExtractionRequest,
  type RequestContext,
  type Result,
} from "./types.js";
import { validateExtractionRequest } from "./validation.js";

export interface ItemExtractor {
  extract(request: ExtractionRequest, context?: RequestContext): Promise<Result> | Result;
}

export class Extractor implements ItemExtractor {
  private readonly client: VeryfiClient | null;

  constructor(client: VeryfiClient | null) {
    this.client = client;
  }

  async extract(request: ExtractionRequest, context: RequestContext = {}): Promise<Result<ExtractionData>> {
    try {
      validateExtractionRequest(request);
    } catch (error) {
      return failureResult(request, error);
    }
    if (this.client === null) {
      return failureResult(
        request,
        new ExtractionError(CODE_CONFIGURATION, "Veryfi client is not configured", true),
      );
    }
    try {
      switch (request.template) {
        case TEMPLATE_RECEIPT_V1: {
          const response = await this.client.processDocument(request, context);
          if (response.document === null) {
            return failureResult(request, mappingFailure(new Error("missing document response")));
          }
          return successResult(request, mapReceipt(response.document));
        }
        case TEMPLATE_INVOICE_V1: {
          const response = await this.client.processDocument(request, context);
          if (response.document === null) {
            return failureResult(request, mappingFailure(new Error("missing document response")));
          }
          return successResult(request, mapInvoice(response.document));
        }
        case TEMPLATE_DELIVERY_PROOF_V1: {
          if (this.client.deliveryProofBlueprint === "") {
            return failureResult(
              request,
              new ExtractionError(CODE_CONFIGURATION, "delivery-proof Blueprint is not configured", true),
            );
          }
          const response = await this.client.processAnyDocument(
            request,
            this.client.deliveryProofBlueprint,
            context,
          );
          if (response.anyDocument === null) {
            return failureResult(request, mappingFailure(new Error("missing AnyDocs response")));
          }
          return successResult(request, mapDeliveryProof(response.anyDocument));
        }
        default:
          return failureResult(request, new ExtractionError(CODE_UNKNOWN_TEMPLATE, "template is not supported"));
      }
    } catch (error) {
      return failureResult(request, error);
    }
  }
}
