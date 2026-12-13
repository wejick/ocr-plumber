package ocr

import (
	"context"
	"errors"
)

type Extractor struct {
	client *VeryfiClient
}

func NewExtractor(client *VeryfiClient) *Extractor {
	return &Extractor{client: client}
}

func (e *Extractor) Extract(ctx context.Context, request ExtractionRequest) Result {
	if err := ValidateExtractionRequest(request); err != nil {
		return failureResult(request, err)
	}
	if e == nil || e.client == nil {
		return failureResult(request, &ExtractionError{Code: CodeConfiguration, Message: "Veryfi client is not configured", Retryable: true})
	}
	switch request.Template {
	case TemplateReceiptV1:
		response, err := e.client.ProcessDocument(ctx, request)
		if err != nil {
			return failureResult(request, err)
		}
		if response.document == nil {
			return failureResult(request, mappingFailure(errors.New("missing document response")))
		}
		return successResult(request, mapReceipt(response.document))
	case TemplateInvoiceV1:
		response, err := e.client.ProcessDocument(ctx, request)
		if err != nil {
			return failureResult(request, err)
		}
		if response.document == nil {
			return failureResult(request, mappingFailure(errors.New("missing document response")))
		}
		return successResult(request, mapInvoice(response.document))
	case TemplateDeliveryProofV1:
		if e.client.deliveryProofBlueprint == "" {
			return failureResult(request, &ExtractionError{Code: CodeConfiguration, Message: "delivery-proof Blueprint is not configured", Retryable: true})
		}
		response, err := e.client.ProcessAnyDocument(ctx, request, e.client.deliveryProofBlueprint)
		if err != nil {
			return failureResult(request, err)
		}
		if response.anyDoc == nil {
			return failureResult(request, mappingFailure(errors.New("missing AnyDocs response")))
		}
		return successResult(request, mapDeliveryProof(response.anyDoc))
	default:
		return failureResult(request, &ExtractionError{Code: CodeUnknownTemplate, Message: "template is not supported"})
	}
}

func successResult(request ExtractionRequest, data any) Result {
	return Result{RequestID: request.RequestID, Status: StatusSucceeded, Template: request.Template, Data: data}
}

func failureResult(request ExtractionRequest, err error) Result {
	var extractionError *ExtractionError
	if !errors.As(err, &extractionError) {
		extractionError = mappingFailure(errors.New("extraction failed"))
	}
	return Result{RequestID: request.RequestID, Status: StatusFailed, Template: request.Template, Error: extractionError}
}
