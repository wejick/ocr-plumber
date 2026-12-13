package ocr

import (
	"encoding/base64"
	"net/url"
	"strings"
	"unicode"
)

const (
	minimumFileBytes = 250
	maximumFileBytes = 20 << 20
)

func ValidateExtractionRequest(request ExtractionRequest) error {
	if err := validateRequestID(request.RequestID); err != nil {
		return err
	}
	if strings.TrimSpace(request.Template) == "" {
		return &ExtractionError{Code: CodeInvalidRequest, Message: "template is required"}
	}
	switch request.Template {
	case TemplateReceiptV1, TemplateInvoiceV1, TemplateDeliveryProofV1:
	default:
		return &ExtractionError{Code: CodeUnknownTemplate, Message: "template is not supported"}
	}
	return validateDocumentSource(request)
}

func validateRequestID(requestID string) error {
	if strings.TrimSpace(requestID) == "" {
		return &ExtractionError{Code: CodeInvalidRequest, Message: "request_id is required"}
	}
	if len(requestID) > 255 {
		return &ExtractionError{Code: CodeInvalidRequest, Message: "request_id must not exceed 255 bytes"}
	}
	if requestID != strings.TrimSpace(requestID) {
		return &ExtractionError{Code: CodeInvalidRequest, Message: "request_id must not have surrounding whitespace"}
	}
	for index := 0; index < len(requestID); index++ {
		if requestID[index] < 0x20 || requestID[index] > 0x7e {
			return &ExtractionError{Code: CodeInvalidRequest, Message: "request_id must contain only header-safe ASCII characters"}
		}
	}
	return nil
}

func validateDocumentSource(request ExtractionRequest) error {
	hasURL := strings.TrimSpace(request.FileURL) != ""
	hasData := strings.TrimSpace(request.FileData) != ""
	if hasURL == hasData {
		return &ExtractionError{Code: CodeInvalidRequest, Message: "exactly one of file_url or file_data is required"}
	}
	if hasURL {
		if strings.IndexFunc(request.FileURL, unicode.IsControl) >= 0 {
			return &ExtractionError{Code: CodeInvalidRequest, Message: "file_url must not contain control characters"}
		}
		parsed, err := url.ParseRequestURI(request.FileURL)
		if err != nil || parsed.Host == "" || (!strings.EqualFold(parsed.Scheme, "http") && !strings.EqualFold(parsed.Scheme, "https")) {
			return &ExtractionError{Code: CodeInvalidRequest, Message: "file_url must be a valid HTTP or HTTPS URL"}
		}
		if parsed.User != nil {
			return &ExtractionError{Code: CodeInvalidRequest, Message: "file_url must not contain credentials"}
		}
		return nil
	}
	if strings.TrimSpace(request.FileName) == "" {
		return &ExtractionError{Code: CodeInvalidRequest, Message: "file_name is required with file_data"}
	}
	if !validBase64Document(request.FileData) {
		return &ExtractionError{Code: CodeInvalidRequest, Message: "file_data must be valid non-empty base64"}
	}
	return nil
}

func validBase64Document(data string) bool {
	payload := data
	if strings.HasPrefix(strings.ToLower(data), "data:") {
		comma := strings.IndexByte(data, ',')
		if comma < 0 || !strings.Contains(strings.ToLower(data[:comma]), ";base64") {
			return false
		}
		payload = data[comma+1:]
	}
	for index := 0; index < len(payload); index++ {
		character := payload[index]
		if (character < 'A' || character > 'Z') && (character < 'a' || character > 'z') && (character < '0' || character > '9') && character != '+' && character != '/' && character != '=' {
			return false
		}
	}
	decoded, err := base64.StdEncoding.Strict().DecodeString(payload)
	return err == nil && len(decoded) >= minimumFileBytes && len(decoded) <= maximumFileBytes
}
