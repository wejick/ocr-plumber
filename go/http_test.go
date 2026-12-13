package ocr

import (
	"bytes"
	"context"
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"strings"
	"sync/atomic"
	"testing"
)

type extractorFunc func(context.Context, ExtractionRequest) Result

func (f extractorFunc) Extract(ctx context.Context, request ExtractionRequest) Result {
	return f(ctx, request)
}

func TestHTTPBatchReturnsOrderedIndependentResults(t *testing.T) {
	handler := NewHTTPHandler(extractorFunc(func(_ context.Context, request ExtractionRequest) Result {
		if request.Template == "bad" {
			return failureResult(request, &ExtractionError{Code: CodeInvalidRequest, Message: "invalid item"})
		}
		return successResult(request, map[string]string{"id": request.RequestID})
	}), 10)
	body := `[
		{"request_id":"one","file_url":"https://example.com/1.jpg","template":"receipt_v1"},
		{"request_id":"two","file_url":"https://example.com/2.jpg","template":"bad"},
		{"request_id":"three","file_url":"https://example.com/3.jpg","template":"invoice_v1"}
	]`
	request := httptest.NewRequest(http.MethodPost, "/v1/extractions", strings.NewReader(body))
	request.Header.Set("Content-Type", "application/json; charset=utf-8")
	response := httptest.NewRecorder()
	handler.ServeHTTP(response, request)
	if response.Code != http.StatusOK {
		t.Fatalf("status = %d, body = %s", response.Code, response.Body.String())
	}
	var results []Result
	if err := json.Unmarshal(response.Body.Bytes(), &results); err != nil {
		t.Fatal(err)
	}
	if len(results) != 3 || results[0].RequestID != "one" || results[1].RequestID != "two" || results[2].RequestID != "three" {
		t.Fatalf("unexpected result order: %+v", results)
	}
	if results[0].Status != StatusSucceeded || results[1].Status != StatusFailed || results[2].Status != StatusSucceeded {
		t.Fatalf("unexpected outcomes: %+v", results)
	}
}

func TestHTTPBatchWithVeryfiBackend(t *testing.T) {
	server := httptest.NewServer(http.HandlerFunc(func(writer http.ResponseWriter, request *http.Request) {
		var payload documentPayload
		if err := json.NewDecoder(request.Body).Decode(&payload); err != nil {
			t.Error(err)
			writer.WriteHeader(http.StatusBadRequest)
			return
		}
		fixture := "receipt_response.json"
		if payload.ExternalID == "invoice" {
			fixture = "invoice_response.json"
		}
		writer.WriteHeader(http.StatusCreated)
		_, _ = writer.Write([]byte(coreFixture(t, fixture)))
	}))
	defer server.Close()
	client := coreServerClient(t, server, "")
	handler := NewHTTPHandler(NewExtractor(client), 2)
	body := `[
		{"request_id":"receipt","file_url":"https://example.com/receipt.jpg","template":"receipt_v1"},
		{"request_id":"invoice","file_url":"https://example.com/invoice.pdf","template":"invoice_v1"}
	]`
	request := httptest.NewRequest(http.MethodPost, "/v1/extractions", strings.NewReader(body))
	request.Header.Set("Content-Type", "application/json")
	response := httptest.NewRecorder()
	handler.ServeHTTP(response, request)
	if response.Code != http.StatusOK {
		t.Fatalf("status = %d, body = %s", response.Code, response.Body.String())
	}
	var results []struct {
		RequestID string          `json:"request_id"`
		Status    ResultStatus    `json:"status"`
		Data      json.RawMessage `json:"data"`
	}
	if err := json.Unmarshal(response.Body.Bytes(), &results); err != nil {
		t.Fatal(err)
	}
	if len(results) != 2 || results[0].Status != StatusSucceeded || results[1].Status != StatusSucceeded {
		t.Fatalf("results = %+v", results)
	}
	var receipt ReceiptV1
	var invoice InvoiceV1
	if err := json.Unmarshal(results[0].Data, &receipt); err != nil {
		t.Fatal(err)
	}
	if err := json.Unmarshal(results[1].Data, &invoice); err != nil {
		t.Fatal(err)
	}
	if receipt.Merchant == nil || *receipt.Merchant != "Example Cafe" || invoice.InvoiceNumber == nil || *invoice.InvoiceNumber != "INV-42" {
		t.Fatalf("receipt = %+v, invoice = %+v", receipt, invoice)
	}
}

func TestHTTPNullProviderResponseIsFailure(t *testing.T) {
	server := httptest.NewServer(http.HandlerFunc(func(writer http.ResponseWriter, request *http.Request) {
		writer.WriteHeader(http.StatusCreated)
		_, _ = writer.Write([]byte("null"))
	}))
	defer server.Close()
	handler := NewHTTPHandler(NewExtractor(coreServerClient(t, server, "")), 1)
	body := `[{"request_id":"request","file_url":"https://example.com/receipt.jpg","template":"receipt_v1"}]`
	request := httptest.NewRequest(http.MethodPost, "/v1/extractions", strings.NewReader(body))
	request.Header.Set("Content-Type", "application/json")
	response := httptest.NewRecorder()
	handler.ServeHTTP(response, request)
	var results []Result
	if err := json.Unmarshal(response.Body.Bytes(), &results); err != nil {
		t.Fatal(err)
	}
	if response.Code != http.StatusOK || len(results) != 1 || results[0].Status != StatusFailed || results[0].Error == nil || results[0].Error.Code != CodeProviderUnavailable {
		t.Fatalf("status = %d, results = %+v", response.Code, results)
	}
}

func TestHTTPBatchRejectsInvalidEnvelopes(t *testing.T) {
	var calls atomic.Int32
	handler := NewHTTPHandler(extractorFunc(func(_ context.Context, request ExtractionRequest) Result {
		calls.Add(1)
		return successResult(request, nil)
	}), 2)
	tests := []struct {
		name        string
		body        string
		contentType string
	}{
		{name: "content type", body: `[]`, contentType: "text/plain"},
		{name: "malformed", body: `[`, contentType: "application/json"},
		{name: "object", body: `{}`, contentType: "application/json"},
		{name: "null", body: `null`, contentType: "application/json"},
		{name: "empty", body: `[]`, contentType: "application/json"},
		{name: "trailing value", body: `[] []`, contentType: "application/json"},
		{name: "unknown field", body: `[{"request_id":"one","unexpected":true}]`, contentType: "application/json"},
		{name: "too many items", body: `[{"request_id":"one"},{"request_id":"two"},{"request_id":"three"}]`, contentType: "application/json"},
		{name: "duplicate IDs", body: `[{"request_id":"same"},{"request_id":"same"}]`, contentType: "application/json"},
	}
	for _, tt := range tests {
		t.Run(tt.name, func(t *testing.T) {
			request := httptest.NewRequest(http.MethodPost, "/v1/extractions", strings.NewReader(tt.body))
			request.Header.Set("Content-Type", tt.contentType)
			response := httptest.NewRecorder()
			handler.ServeHTTP(response, request)
			if response.Code != http.StatusBadRequest {
				t.Fatalf("status = %d, body = %s", response.Code, response.Body.String())
			}
		})
	}
	if calls.Load() != 0 {
		t.Fatalf("extractor called %d times", calls.Load())
	}
}

func TestHTTPBatchBodyLimit(t *testing.T) {
	handler := NewHTTPHandler(extractorFunc(func(_ context.Context, request ExtractionRequest) Result {
		return successResult(request, nil)
	}), 1)
	body := make([]byte, maxHTTPBodyBytes+2)
	body[0] = '['
	body[1] = ']'
	for index := 2; index < len(body); index++ {
		body[index] = ' '
	}
	request := httptest.NewRequest(http.MethodPost, "/v1/extractions", bytes.NewReader(body))
	request.Header.Set("Content-Type", "application/json")
	response := httptest.NewRecorder()
	handler.ServeHTTP(response, request)
	if response.Code != http.StatusBadRequest {
		t.Fatalf("status = %d", response.Code)
	}
}

func TestHTTPRoutes(t *testing.T) {
	handler := NewHTTPHandler(nil, 1)
	for _, tt := range []struct {
		method string
		path   string
		status int
	}{
		{method: http.MethodGet, path: "/v1/extractions", status: http.StatusMethodNotAllowed},
		{method: http.MethodPost, path: "/unknown", status: http.StatusNotFound},
	} {
		request := httptest.NewRequest(tt.method, tt.path, nil)
		response := httptest.NewRecorder()
		handler.ServeHTTP(response, request)
		if response.Code != tt.status {
			t.Fatalf("%s %s: status = %d", tt.method, tt.path, response.Code)
		}
	}
}
