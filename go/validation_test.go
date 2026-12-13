package ocr

import (
	"bytes"
	"encoding/base64"
	"errors"
	"strings"
	"testing"
)

func validCoreRequest() ExtractionRequest {
	return ExtractionRequest{RequestID: "request-1", FileURL: "https://example.com/receipt.jpg", Template: TemplateReceiptV1}
}

func validCoreFileData() string {
	return base64.StdEncoding.EncodeToString(bytes.Repeat([]byte{7}, minimumFileBytes))
}

func TestValidateExtractionRequest(t *testing.T) {
	tests := []struct {
		name   string
		mutate func(*ExtractionRequest)
		code   ErrorCode
	}{
		{name: "missing request id", mutate: func(request *ExtractionRequest) { request.RequestID = "" }, code: CodeInvalidRequest},
		{name: "blank request id", mutate: func(request *ExtractionRequest) { request.RequestID = " \t " }, code: CodeInvalidRequest},
		{name: "long request id", mutate: func(request *ExtractionRequest) { request.RequestID = strings.Repeat("a", 256) }, code: CodeInvalidRequest},
		{name: "request id newline", mutate: func(request *ExtractionRequest) { request.RequestID = "request\r\ninjected" }, code: CodeInvalidRequest},
		{name: "request id unicode", mutate: func(request *ExtractionRequest) { request.RequestID = "request-✓" }, code: CodeInvalidRequest},
		{name: "request id surrounding space", mutate: func(request *ExtractionRequest) { request.RequestID = " request-1" }, code: CodeInvalidRequest},
		{name: "missing template", mutate: func(request *ExtractionRequest) { request.Template = "" }, code: CodeInvalidRequest},
		{name: "unknown template", mutate: func(request *ExtractionRequest) { request.Template = "arbitrary_blueprint" }, code: CodeUnknownTemplate},
		{name: "missing source", mutate: func(request *ExtractionRequest) { request.FileURL = "" }, code: CodeInvalidRequest},
		{name: "both sources", mutate: func(request *ExtractionRequest) {
			request.FileData = validCoreFileData()
			request.FileName = "receipt.jpg"
		}, code: CodeInvalidRequest},
		{name: "non http url", mutate: func(request *ExtractionRequest) { request.FileURL = "file:///receipt.jpg" }, code: CodeInvalidRequest},
		{name: "url credentials", mutate: func(request *ExtractionRequest) { request.FileURL = "https://user:password@example.com/receipt.jpg" }, code: CodeInvalidRequest},
		{name: "url control", mutate: func(request *ExtractionRequest) { request.FileURL = "https://example.com/receipt.jpg\n" }, code: CodeInvalidRequest},
		{name: "data filename required", mutate: func(request *ExtractionRequest) { request.FileURL = ""; request.FileData = validCoreFileData() }, code: CodeInvalidRequest},
		{name: "invalid base64", mutate: func(request *ExtractionRequest) {
			request.FileURL = ""
			request.FileData = "not base64!"
			request.FileName = "receipt.jpg"
		}, code: CodeInvalidRequest},
		{name: "non canonical base64", mutate: func(request *ExtractionRequest) {
			request.FileURL = ""
			request.FileData = "Zh=="
			request.FileName = "receipt.jpg"
		}, code: CodeInvalidRequest},
		{name: "base64 whitespace", mutate: func(request *ExtractionRequest) {
			request.FileURL = ""
			request.FileData = validCoreFileData() + "\n"
			request.FileName = "receipt.jpg"
		}, code: CodeInvalidRequest},
		{name: "file too small", mutate: func(request *ExtractionRequest) {
			request.FileURL = ""
			request.FileData = base64.StdEncoding.EncodeToString(bytes.Repeat([]byte{1}, minimumFileBytes-1))
			request.FileName = "receipt.jpg"
		}, code: CodeInvalidRequest},
		{name: "file too large", mutate: func(request *ExtractionRequest) {
			request.FileURL = ""
			request.FileData = base64.StdEncoding.EncodeToString(bytes.Repeat([]byte{1}, maximumFileBytes+1))
			request.FileName = "receipt.jpg"
		}, code: CodeInvalidRequest},
	}
	for _, test := range tests {
		t.Run(test.name, func(t *testing.T) {
			request := validCoreRequest()
			test.mutate(&request)
			err := ValidateExtractionRequest(request)
			if err == nil {
				t.Fatal("expected validation error")
			}
			var extractionError *ExtractionError
			if !errors.As(err, &extractionError) {
				t.Fatalf("unexpected error type %T", err)
			}
			if extractionError.Code != test.code {
				t.Fatalf("got code %q, want %q", extractionError.Code, test.code)
			}
			if extractionError.Retryable {
				t.Fatal("validation errors must not be retryable")
			}
		})
	}
}

func TestValidateExtractionRequestAcceptsAllowlistedTemplatesAndSources(t *testing.T) {
	for _, template := range []string{TemplateReceiptV1, TemplateInvoiceV1, TemplateDeliveryProofV1} {
		request := validCoreRequest()
		request.Template = template
		if err := ValidateExtractionRequest(request); err != nil {
			t.Fatalf("URL source for %s: %v", template, err)
		}
	}
	request := validCoreRequest()
	request.FileURL = ""
	request.FileData = validCoreFileData()
	request.FileName = "receipt.pdf"
	if err := ValidateExtractionRequest(request); err != nil {
		t.Fatalf("base64 source: %v", err)
	}
	request.FileData = base64.StdEncoding.EncodeToString(bytes.Repeat([]byte{1}, maximumFileBytes))
	if err := ValidateExtractionRequest(request); err != nil {
		t.Fatalf("maximum size source: %v", err)
	}
	request.FileData = "data:image/png;base64," + validCoreFileData()
	if err := ValidateExtractionRequest(request); err != nil {
		t.Fatalf("data URI source: %v", err)
	}
}

func TestValidateExtractionRequestAcceptsMaximumRequestID(t *testing.T) {
	request := validCoreRequest()
	request.RequestID = strings.Repeat("x", 255)
	if err := ValidateExtractionRequest(request); err != nil {
		t.Fatalf("maximum request ID: %v", err)
	}
}
