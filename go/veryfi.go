package ocr

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"io"
	"net"
	"net/http"
	"net/url"
	"strings"
	"time"
)

const (
	documentsPath    = "/api/v8/partner/documents/"
	anyDocumentsPath = "/api/v8/partner/any-documents/"
	defaultTimeout   = 120 * time.Second
	defaultBodyLimit = 10 << 20
)

type VeryfiConfig struct {
	APIKey                 string
	ClientID               string
	BaseURL                string
	DeliveryProofBlueprint string
	HTTPClient             *http.Client
	Timeout                time.Duration
	MaxResponseBytes       int64
}

type VeryfiClient struct {
	apiKey                 string
	clientID               string
	baseURL                string
	deliveryProofBlueprint string
	httpClient             *http.Client
	timeout                time.Duration
	maxResponseBytes       int64
}

type documentPayload struct {
	FileURL           string `json:"file_url,omitempty"`
	FileData          string `json:"file_data,omitempty"`
	FileName          string `json:"file_name,omitempty"`
	ExternalID        string `json:"external_id"`
	ConfidenceDetails bool   `json:"confidence_details"`
}

type anyDocumentPayload struct {
	FileURL       string `json:"file_url,omitempty"`
	FileData      string `json:"file_data,omitempty"`
	FileName      string `json:"file_name,omitempty"`
	BlueprintName string `json:"blueprint_name"`
}

func NewVeryfiClient(config VeryfiConfig) (*VeryfiClient, error) {
	if strings.TrimSpace(config.ClientID) == "" {
		return nil, &ExtractionError{Code: CodeConfiguration, Message: "Veryfi Client-Id is required", Retryable: true}
	}
	if strings.TrimSpace(config.APIKey) == "" {
		return nil, &ExtractionError{Code: CodeConfiguration, Message: "Veryfi Bearer API key is required", Retryable: true}
	}
	baseURL := config.BaseURL
	if baseURL == "" {
		baseURL = defaultVeryfiBaseURL
	}
	parsed, err := url.ParseRequestURI(baseURL)
	if err != nil || parsed.Host == "" || (parsed.Scheme != "http" && parsed.Scheme != "https") {
		return nil, &ExtractionError{Code: CodeConfiguration, Message: "Veryfi base URL is invalid", Retryable: true}
	}
	if config.Timeout < 0 || config.MaxResponseBytes < 0 {
		return nil, &ExtractionError{Code: CodeConfiguration, Message: "Veryfi client limits are invalid", Retryable: true}
	}
	timeout := config.Timeout
	if timeout == 0 {
		timeout = defaultTimeout
	}
	bodyLimit := config.MaxResponseBytes
	if bodyLimit == 0 {
		bodyLimit = defaultBodyLimit
	}
	httpClient := config.HTTPClient
	if httpClient == nil {
		httpClient = http.DefaultClient
	}
	return &VeryfiClient{
		apiKey:                 config.APIKey,
		clientID:               config.ClientID,
		baseURL:                strings.TrimRight(baseURL, "/"),
		deliveryProofBlueprint: config.DeliveryProofBlueprint,
		httpClient:             httpClient,
		timeout:                timeout,
		maxResponseBytes:       bodyLimit,
	}, nil
}

func (c *VeryfiClient) ProcessDocument(ctx context.Context, request ExtractionRequest) (VeryfiResponse, error) {
	if err := validateRequestID(request.RequestID); err != nil {
		return VeryfiResponse{}, err
	}
	if err := validateDocumentSource(request); err != nil {
		return VeryfiResponse{}, err
	}
	payload := documentPayload{FileURL: request.FileURL, FileData: request.FileData, FileName: request.FileName, ExternalID: request.RequestID, ConfidenceDetails: false}
	body, err := c.post(ctx, documentsPath, payload, request.RequestID, false)
	if err != nil {
		return VeryfiResponse{}, err
	}
	var document veryfiDocument
	if err := decodeProviderResponse(body, &document, false); err != nil {
		return VeryfiResponse{}, err
	}
	if document.ID <= 0 {
		return VeryfiResponse{}, invalidProviderResponse(false, errors.New("missing Veryfi document ID"))
	}
	return VeryfiResponse{DocumentID: document.ID, document: &document}, nil
}

func (c *VeryfiClient) ProcessAnyDocument(ctx context.Context, request ExtractionRequest, blueprintName string) (VeryfiResponse, error) {
	if err := validateRequestID(request.RequestID); err != nil {
		return VeryfiResponse{}, err
	}
	if err := validateDocumentSource(request); err != nil {
		return VeryfiResponse{}, err
	}
	if strings.TrimSpace(blueprintName) == "" {
		return VeryfiResponse{}, &ExtractionError{Code: CodeConfiguration, Message: "AnyDocs Blueprint is not configured", Retryable: true}
	}
	payload := anyDocumentPayload{FileURL: request.FileURL, FileData: request.FileData, FileName: request.FileName, BlueprintName: blueprintName}
	body, err := c.post(ctx, anyDocumentsPath, payload, "", true)
	if err != nil {
		return VeryfiResponse{}, err
	}
	var document veryfiAnyDocument
	if err := decodeProviderResponse(body, &document, true); err != nil {
		return VeryfiResponse{}, err
	}
	if document.ID <= 0 {
		return VeryfiResponse{}, invalidProviderResponse(true, errors.New("missing Veryfi document ID"))
	}
	return VeryfiResponse{DocumentID: document.ID, anyDoc: &document}, nil
}

func (c *VeryfiClient) post(ctx context.Context, path string, payload any, idempotencyKey string, anyDocument bool) ([]byte, error) {
	encoded, err := json.Marshal(payload)
	if err != nil {
		return nil, mappingFailure(err)
	}
	requestContext := ctx
	cancel := func() {}
	if c.timeout > 0 {
		requestContext, cancel = context.WithTimeout(ctx, c.timeout)
	}
	defer cancel()
	request, err := http.NewRequestWithContext(requestContext, http.MethodPost, c.baseURL+path, bytes.NewReader(encoded))
	if err != nil {
		return nil, &ExtractionError{Code: CodeConfiguration, Message: "Veryfi request could not be created", Retryable: true, cause: err}
	}
	request.Header.Set("Authorization", "Bearer "+c.apiKey)
	request.Header.Set("Client-Id", c.clientID)
	request.Header.Set("Content-Type", "application/json")
	request.Header.Set("Accept", "application/json")
	if idempotencyKey != "" {
		request.Header.Set("Idempotency-Key", idempotencyKey)
	}
	response, err := c.httpClient.Do(request)
	if err != nil {
		return nil, classifyTransportError(err, anyDocument)
	}
	defer response.Body.Close()
	if response.StatusCode < http.StatusOK || response.StatusCode >= http.StatusMultipleChoices {
		_, _ = io.Copy(io.Discard, io.LimitReader(response.Body, c.maxResponseBytes))
		return nil, classifyHTTPError(response.StatusCode, anyDocument)
	}
	body, err := io.ReadAll(io.LimitReader(response.Body, c.maxResponseBytes+1))
	if err != nil {
		return nil, classifyTransportError(err, anyDocument)
	}
	if int64(len(body)) > c.maxResponseBytes {
		return nil, invalidProviderResponse(anyDocument, errors.New("Veryfi response exceeds the configured size limit"))
	}
	return body, nil
}

func decodeProviderResponse(body []byte, target any, anyDocument bool) error {
	decoder := json.NewDecoder(bytes.NewReader(body))
	decoder.UseNumber()
	if err := decoder.Decode(target); err != nil {
		return classifyDecodeError(err, anyDocument)
	}
	var extra any
	if err := decoder.Decode(&extra); err != io.EOF {
		if err == nil {
			err = errors.New("multiple JSON values")
		}
		return invalidProviderResponse(anyDocument, err)
	}
	return nil
}

func classifyDecodeError(err error, anyDocument bool) error {
	var syntaxError *json.SyntaxError
	if errors.Is(err, io.EOF) || errors.Is(err, io.ErrUnexpectedEOF) || errors.As(err, &syntaxError) {
		return invalidProviderResponse(anyDocument, err)
	}
	return mappingFailure(err)
}

func invalidProviderResponse(anyDocument bool, err error) error {
	if anyDocument {
		return &ExtractionError{Code: CodeProviderOutcomeUnknown, Message: "AnyDocs request outcome is unknown; manual reconciliation is required", cause: err}
	}
	return &ExtractionError{Code: CodeProviderUnavailable, Message: "Veryfi returned an invalid success response", Retryable: true, cause: err}
}

func classifyHTTPError(status int, anyDocument bool) *ExtractionError {
	if anyDocument && (status == 499 || status >= 500 && status <= 599) {
		return &ExtractionError{Code: CodeProviderOutcomeUnknown, Message: "AnyDocs request outcome is unknown; manual reconciliation is required"}
	}
	failure := &ExtractionError{}
	switch {
	case status == http.StatusBadRequest || status == http.StatusRequestEntityTooLarge:
		failure.Code = CodeProviderRejected
		failure.Message = "Veryfi rejected the document"
	case status == http.StatusUnauthorized || status == http.StatusForbidden:
		failure.Code = CodeConfiguration
		failure.Message = "Veryfi authentication or authorization failed"
		failure.Retryable = true
	case status == 499:
		failure.Code = CodeNetwork
		failure.Message = "Veryfi request was interrupted"
		failure.Retryable = true
	case status == http.StatusTooManyRequests:
		failure.Code = CodeRateLimited
		failure.Message = "Veryfi rate limit exceeded"
		failure.Retryable = true
	case status >= 500 && status <= 599:
		failure.Code = CodeProviderUnavailable
		failure.Message = "Veryfi service is unavailable"
		failure.Retryable = true
	default:
		failure.Code = CodeProviderRejected
		failure.Message = "Veryfi rejected the request"
	}
	return failure
}

func classifyTransportError(err error, anyDocument bool) *ExtractionError {
	if anyDocument {
		return &ExtractionError{Code: CodeProviderOutcomeUnknown, Message: "AnyDocs request outcome is unknown; manual reconciliation is required", cause: err}
	}
	var networkError net.Error
	if errors.Is(err, context.DeadlineExceeded) || (errors.As(err, &networkError) && networkError.Timeout()) {
		return &ExtractionError{Code: CodeTimeout, Message: "Document extraction timed out", Retryable: true, cause: err}
	}
	return &ExtractionError{Code: CodeNetwork, Message: "Veryfi request failed", Retryable: true, cause: err}
}

func mappingFailure(err error) *ExtractionError {
	return &ExtractionError{Code: CodeMappingFailed, Message: "Veryfi response could not be mapped", cause: err}
}
