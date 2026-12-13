import type { LosslessNumber } from "lossless-json";

export const TEMPLATE_RECEIPT_V1 = "receipt_v1";
export const TEMPLATE_INVOICE_V1 = "invoice_v1";
export const TEMPLATE_DELIVERY_PROOF_V1 = "delivery_proof_v1";

export type Template = typeof TEMPLATE_RECEIPT_V1 | typeof TEMPLATE_INVOICE_V1 | typeof TEMPLATE_DELIVERY_PROOF_V1;

export const SUPPORTED_TEMPLATES: ReadonlySet<string> = new Set([
  TEMPLATE_RECEIPT_V1,
  TEMPLATE_INVOICE_V1,
  TEMPLATE_DELIVERY_PROOF_V1,
]);

export const STATUS_SUCCEEDED = "succeeded";
export const STATUS_FAILED = "failed";

export type ResultStatus = typeof STATUS_SUCCEEDED | typeof STATUS_FAILED;

export const CODE_INVALID_REQUEST = "invalid_request";
export const CODE_UNKNOWN_TEMPLATE = "unknown_template";
export const CODE_PROVIDER_REJECTED = "provider_rejected";
export const CODE_CONFIGURATION = "configuration_failure";
export const CODE_RATE_LIMITED = "veryfi_rate_limited";
export const CODE_PROVIDER_UNAVAILABLE = "veryfi_unavailable";
export const CODE_TIMEOUT = "veryfi_timeout";
export const CODE_NETWORK = "veryfi_network";
export const CODE_PROVIDER_OUTCOME_UNKNOWN = "provider_outcome_unknown";
export const CODE_MAPPING_FAILED = "response_mapping_failed";

export type ErrorCode =
  | typeof CODE_INVALID_REQUEST
  | typeof CODE_UNKNOWN_TEMPLATE
  | typeof CODE_PROVIDER_REJECTED
  | typeof CODE_CONFIGURATION
  | typeof CODE_RATE_LIMITED
  | typeof CODE_PROVIDER_UNAVAILABLE
  | typeof CODE_TIMEOUT
  | typeof CODE_NETWORK
  | typeof CODE_PROVIDER_OUTCOME_UNKNOWN
  | typeof CODE_MAPPING_FAILED;

export interface ExtractionRequest {
  request_id: string;
  file_url?: string;
  file_data?: string;
  file_name?: string;
  template: string;
}

export interface ErrorDetails {
  code: ErrorCode;
  message: string;
  retryable: boolean;
}

export interface LineItem {
  description: string | null;
  quantity: LosslessNumber | null;
  unitPrice: string | null;
  total: string | null;
  sku: string | null;
}

export interface ReceiptV1 {
  merchant: string | null;
  date: string | null;
  currency: string | null;
  subtotal: string | null;
  tax: string | null;
  tip: string | null;
  discount: string | null;
  total: string | null;
  lineItems: LineItem[];
}

export interface InvoiceV1 {
  invoiceNumber: string | null;
  purchaseOrderNumber: string | null;
  vendor: string | null;
  date: string | null;
  dueDate: string | null;
  currency: string | null;
  subtotal: string | null;
  tax: string | null;
  total: string | null;
  lineItems: LineItem[];
}

export interface DeliveryProofV1 {
  deliveryDate: string | null;
  recipientName: string | null;
  signatureName: string | null;
  trackingNumber: string | null;
  deliveryStatus: string | null;
  lineItems: LineItem[];
}

export type ExtractionData = ReceiptV1 | InvoiceV1 | DeliveryProofV1;

export interface Result<D = unknown> {
  request_id: string;
  status: ResultStatus;
  template: string;
  data?: D;
  error?: ErrorDetails;
}

export interface RequestContext {
  signal?: AbortSignal;
}
