package ocr

import "encoding/json"

const (
	TemplateReceiptV1       = "receipt_v1"
	TemplateInvoiceV1       = "invoice_v1"
	TemplateDeliveryProofV1 = "delivery_proof_v1"
)

func supportedTemplate(template string) bool {
	return template == TemplateReceiptV1 || template == TemplateInvoiceV1 || template == TemplateDeliveryProofV1
}

type ResultStatus string

const (
	StatusSucceeded ResultStatus = "succeeded"
	StatusFailed    ResultStatus = "failed"
)

type ErrorCode string

const (
	CodeInvalidRequest         ErrorCode = "invalid_request"
	CodeUnknownTemplate        ErrorCode = "unknown_template"
	CodeProviderRejected       ErrorCode = "provider_rejected"
	CodeConfiguration          ErrorCode = "configuration_failure"
	CodeRateLimited            ErrorCode = "veryfi_rate_limited"
	CodeProviderUnavailable    ErrorCode = "veryfi_unavailable"
	CodeTimeout                ErrorCode = "veryfi_timeout"
	CodeNetwork                ErrorCode = "veryfi_network"
	CodeProviderOutcomeUnknown ErrorCode = "provider_outcome_unknown"
	CodeMappingFailed          ErrorCode = "response_mapping_failed"
)

type ExtractionRequest struct {
	RequestID string `json:"request_id"`
	FileURL   string `json:"file_url,omitempty"`
	FileData  string `json:"file_data,omitempty"`
	FileName  string `json:"file_name,omitempty"`
	Template  string `json:"template"`
}

type Result struct {
	RequestID string           `json:"request_id"`
	Status    ResultStatus     `json:"status"`
	Template  string           `json:"template"`
	Data      any              `json:"data,omitempty"`
	Error     *ExtractionError `json:"error,omitempty"`
}

type ExtractionError struct {
	Code      ErrorCode `json:"code"`
	Message   string    `json:"message"`
	Retryable bool      `json:"retryable"`
	cause     error
}

func (e *ExtractionError) Error() string {
	return e.Message
}

func (e *ExtractionError) Unwrap() error {
	return e.cause
}

type ReceiptV1 struct {
	Merchant  *string    `json:"merchant"`
	Date      *string    `json:"date"`
	Currency  *string    `json:"currency"`
	Subtotal  *string    `json:"subtotal"`
	Tax       *string    `json:"tax"`
	Tip       *string    `json:"tip"`
	Discount  *string    `json:"discount"`
	Total     *string    `json:"total"`
	LineItems []LineItem `json:"lineItems"`
}

type InvoiceV1 struct {
	InvoiceNumber       *string    `json:"invoiceNumber"`
	PurchaseOrderNumber *string    `json:"purchaseOrderNumber"`
	Vendor              *string    `json:"vendor"`
	Date                *string    `json:"date"`
	DueDate             *string    `json:"dueDate"`
	Currency            *string    `json:"currency"`
	Subtotal            *string    `json:"subtotal"`
	Tax                 *string    `json:"tax"`
	Total               *string    `json:"total"`
	LineItems           []LineItem `json:"lineItems"`
}

type DeliveryProofV1 struct {
	DeliveryDate   *string    `json:"deliveryDate"`
	RecipientName  *string    `json:"recipientName"`
	SignatureName  *string    `json:"signatureName"`
	TrackingNumber *string    `json:"trackingNumber"`
	DeliveryStatus *string    `json:"deliveryStatus"`
	LineItems      []LineItem `json:"lineItems"`
}

type LineItem struct {
	Description *string      `json:"description"`
	Quantity    *json.Number `json:"quantity"`
	UnitPrice   *string      `json:"unitPrice"`
	Total       *string      `json:"total"`
	SKU         *string      `json:"sku"`
}

type VeryfiResponse struct {
	DocumentID int64
	document   *veryfiDocument
	anyDoc     *veryfiAnyDocument
}
