package ocr

import (
	"context"
	"encoding/json"
	"errors"
	"io"
	"net/http"
	"net/http/httptest"
	"os"
	"reflect"
	"strings"
	"testing"
	"time"
)

type coreRoundTripFunc func(*http.Request) (*http.Response, error)

func (function coreRoundTripFunc) RoundTrip(request *http.Request) (*http.Response, error) {
	return function(request)
}

type coreBrokenBody struct {
	err error
}

func (body coreBrokenBody) Read([]byte) (int, error) {
	return 0, body.err
}

func (body coreBrokenBody) Close() error {
	return nil
}

func coreFixture(t *testing.T, name string) string {
	t.Helper()
	contents, err := os.ReadFile("testdata/" + name)
	if err != nil {
		t.Fatal(err)
	}
	return string(contents)
}

func coreServerClient(t *testing.T, server *httptest.Server, blueprint string) *VeryfiClient {
	t.Helper()
	client, err := NewVeryfiClient(VeryfiConfig{APIKey: "test-api-key", ClientID: "test-client-id", BaseURL: server.URL, DeliveryProofBlueprint: blueprint})
	if err != nil {
		t.Fatal(err)
	}
	return client
}

func TestProcessDocumentExactRequest(t *testing.T) {
	var calls int
	server := httptest.NewServer(http.HandlerFunc(func(writer http.ResponseWriter, request *http.Request) {
		calls++
		if request.Method != http.MethodPost {
			t.Errorf("method = %s", request.Method)
		}
		if request.URL.Path != documentsPath {
			t.Errorf("path = %s", request.URL.Path)
		}
		if got := request.Header.Get("Authorization"); got != "Bearer test-api-key" {
			t.Errorf("Authorization = %q", got)
		}
		if got := request.Header.Get("Client-Id"); got != "test-client-id" {
			t.Errorf("Client-Id = %q", got)
		}
		if got := request.Header.Get("Idempotency-Key"); got != "request-1" {
			t.Errorf("Idempotency-Key = %q", got)
		}
		if got := request.Header.Get("Content-Type"); got != "application/json" {
			t.Errorf("Content-Type = %q", got)
		}
		if request.Header.Get("X-Veryfi-Request-Signature") != "" || request.Header.Get("X-Veryfi-Request-Timestamp") != "" {
			t.Error("unexpected signing headers")
		}
		decoder := json.NewDecoder(request.Body)
		decoder.UseNumber()
		var payload map[string]any
		if err := decoder.Decode(&payload); err != nil {
			t.Errorf("decode payload: %v", err)
		}
		expected := map[string]any{
			"file_url":           "https://example.com/receipt.jpg",
			"file_name":          "receipt.jpg",
			"external_id":        "request-1",
			"confidence_details": false,
		}
		if !reflect.DeepEqual(payload, expected) {
			t.Errorf("payload = %#v, want %#v", payload, expected)
		}
		writer.Header().Set("Content-Type", "application/json")
		writer.WriteHeader(http.StatusCreated)
		_, _ = io.WriteString(writer, coreFixture(t, "receipt_response.json"))
	}))
	defer server.Close()
	client := coreServerClient(t, server, "")
	request := validCoreRequest()
	request.FileName = "receipt.jpg"
	response, err := client.ProcessDocument(context.Background(), request)
	if err != nil {
		t.Fatal(err)
	}
	if response.DocumentID != 101 {
		t.Fatalf("document ID = %d", response.DocumentID)
	}
	if calls != 1 {
		t.Fatalf("calls = %d", calls)
	}
}

func TestProcessAnyDocumentExactRequest(t *testing.T) {
	fileData := validCoreFileData()
	server := httptest.NewServer(http.HandlerFunc(func(writer http.ResponseWriter, request *http.Request) {
		if request.Method != http.MethodPost {
			t.Errorf("method = %s", request.Method)
		}
		if request.URL.Path != anyDocumentsPath {
			t.Errorf("path = %s", request.URL.Path)
		}
		if got := request.Header.Get("Authorization"); got != "Bearer test-api-key" {
			t.Errorf("Authorization = %q", got)
		}
		if got := request.Header.Get("Client-Id"); got != "test-client-id" {
			t.Errorf("Client-Id = %q", got)
		}
		if values := request.Header.Values("Idempotency-Key"); len(values) != 0 {
			t.Errorf("Idempotency-Key values = %v", values)
		}
		decoder := json.NewDecoder(request.Body)
		decoder.UseNumber()
		var payload map[string]any
		if err := decoder.Decode(&payload); err != nil {
			t.Errorf("decode payload: %v", err)
		}
		expected := map[string]any{
			"file_data":      fileData,
			"file_name":      "delivery.pdf",
			"blueprint_name": "delivery_proof_test",
		}
		if !reflect.DeepEqual(payload, expected) {
			t.Errorf("payload = %#v, want %#v", payload, expected)
		}
		writer.Header().Set("Content-Type", "application/json")
		writer.WriteHeader(http.StatusCreated)
		_, _ = io.WriteString(writer, coreFixture(t, "delivery_proof_response.json"))
	}))
	defer server.Close()
	client := coreServerClient(t, server, "delivery_proof_test")
	request := validCoreRequest()
	request.Template = TemplateDeliveryProofV1
	request.FileURL = ""
	request.FileData = fileData
	request.FileName = "delivery.pdf"
	response, err := client.ProcessAnyDocument(context.Background(), request, "delivery_proof_test")
	if err != nil {
		t.Fatal(err)
	}
	if response.DocumentID != 303 {
		t.Fatalf("document ID = %d", response.DocumentID)
	}
}

func TestDocumentHTTPErrorClassification(t *testing.T) {
	tests := []struct {
		status    int
		code      ErrorCode
		retryable bool
	}{
		{status: 400, code: CodeProviderRejected},
		{status: 401, code: CodeConfiguration, retryable: true},
		{status: 403, code: CodeConfiguration, retryable: true},
		{status: 409, code: CodeProviderRejected},
		{status: 413, code: CodeProviderRejected},
		{status: 418, code: CodeProviderRejected},
		{status: 429, code: CodeRateLimited, retryable: true},
		{status: 499, code: CodeNetwork, retryable: true},
		{status: 500, code: CodeProviderUnavailable, retryable: true},
		{status: 502, code: CodeProviderUnavailable, retryable: true},
		{status: 503, code: CodeProviderUnavailable, retryable: true},
		{status: 504, code: CodeProviderUnavailable, retryable: true},
	}
	for _, test := range tests {
		t.Run(http.StatusText(test.status), func(t *testing.T) {
			server := httptest.NewServer(http.HandlerFunc(func(writer http.ResponseWriter, request *http.Request) {
				writer.WriteHeader(test.status)
				_, _ = io.WriteString(writer, `{"secret":"provider response must not escape"}`)
			}))
			defer server.Close()
			client := coreServerClient(t, server, "")
			result := NewExtractor(client).Extract(context.Background(), validCoreRequest())
			assertCoreFailure(t, result, test.code, test.retryable)
			if strings.Contains(result.Error.Message, "secret") || strings.Contains(result.Error.Message, "provider response") {
				t.Fatalf("unsafe provider error message %q", result.Error.Message)
			}
		})
	}
}

func TestAnyDocumentHTTPErrorClassification(t *testing.T) {
	tests := []struct {
		status    int
		code      ErrorCode
		retryable bool
	}{
		{status: 400, code: CodeProviderRejected},
		{status: 401, code: CodeConfiguration, retryable: true},
		{status: 403, code: CodeConfiguration, retryable: true},
		{status: 409, code: CodeProviderRejected},
		{status: 413, code: CodeProviderRejected},
		{status: 418, code: CodeProviderRejected},
		{status: 429, code: CodeRateLimited, retryable: true},
		{status: 499, code: CodeProviderOutcomeUnknown},
		{status: 500, code: CodeProviderOutcomeUnknown},
		{status: 502, code: CodeProviderOutcomeUnknown},
		{status: 503, code: CodeProviderOutcomeUnknown},
		{status: 504, code: CodeProviderOutcomeUnknown},
	}
	for _, test := range tests {
		t.Run(http.StatusText(test.status), func(t *testing.T) {
			server := httptest.NewServer(http.HandlerFunc(func(writer http.ResponseWriter, request *http.Request) {
				writer.WriteHeader(test.status)
			}))
			defer server.Close()
			client := coreServerClient(t, server, "delivery_proof_test")
			request := validCoreRequest()
			request.Template = TemplateDeliveryProofV1
			result := NewExtractor(client).Extract(context.Background(), request)
			assertCoreFailure(t, result, test.code, test.retryable)
		})
	}
}

func TestTransportErrorClassification(t *testing.T) {
	tests := []struct {
		name      string
		err       error
		template  string
		code      ErrorCode
		retryable bool
	}{
		{name: "document network", err: errors.New("connection lost"), template: TemplateReceiptV1, code: CodeNetwork, retryable: true},
		{name: "document timeout", err: context.DeadlineExceeded, template: TemplateReceiptV1, code: CodeTimeout, retryable: true},
		{name: "AnyDocs network", err: errors.New("connection lost"), template: TemplateDeliveryProofV1, code: CodeProviderOutcomeUnknown},
		{name: "AnyDocs timeout", err: context.DeadlineExceeded, template: TemplateDeliveryProofV1, code: CodeProviderOutcomeUnknown},
	}
	for _, test := range tests {
		t.Run(test.name, func(t *testing.T) {
			httpClient := &http.Client{Transport: coreRoundTripFunc(func(request *http.Request) (*http.Response, error) {
				return nil, test.err
			})}
			client, err := NewVeryfiClient(VeryfiConfig{APIKey: "test-api-key", ClientID: "test-client-id", BaseURL: "https://veryfi.invalid", DeliveryProofBlueprint: "delivery_proof_test", HTTPClient: httpClient})
			if err != nil {
				t.Fatal(err)
			}
			request := validCoreRequest()
			request.Template = test.template
			result := NewExtractor(client).Extract(context.Background(), request)
			assertCoreFailure(t, result, test.code, test.retryable)
		})
	}
}

func TestUnreadableSuccessResponseClassification(t *testing.T) {
	for _, test := range []struct {
		template  string
		code      ErrorCode
		retryable bool
	}{
		{template: TemplateReceiptV1, code: CodeNetwork, retryable: true},
		{template: TemplateDeliveryProofV1, code: CodeProviderOutcomeUnknown},
	} {
		t.Run(test.template, func(t *testing.T) {
			httpClient := &http.Client{Transport: coreRoundTripFunc(func(request *http.Request) (*http.Response, error) {
				return &http.Response{StatusCode: http.StatusCreated, Header: make(http.Header), Body: coreBrokenBody{err: errors.New("read failed")}, Request: request}, nil
			})}
			client, err := NewVeryfiClient(VeryfiConfig{APIKey: "test-api-key", ClientID: "test-client-id", BaseURL: "https://veryfi.invalid", DeliveryProofBlueprint: "delivery_proof_test", HTTPClient: httpClient})
			if err != nil {
				t.Fatal(err)
			}
			request := validCoreRequest()
			request.Template = test.template
			result := NewExtractor(client).Extract(context.Background(), request)
			assertCoreFailure(t, result, test.code, test.retryable)
		})
	}
}

func TestInvalidSuccessJSONClassification(t *testing.T) {
	for _, test := range []struct {
		name      string
		template  string
		body      string
		code      ErrorCode
		retryable bool
	}{
		{name: "document empty", template: TemplateReceiptV1, code: CodeProviderUnavailable, retryable: true},
		{name: "document truncated", template: TemplateReceiptV1, body: `{"id":`, code: CodeProviderUnavailable, retryable: true},
		{name: "document multiple values", template: TemplateReceiptV1, body: `{} {}`, code: CodeProviderUnavailable, retryable: true},
		{name: "document null", template: TemplateReceiptV1, body: `null`, code: CodeProviderUnavailable, retryable: true},
		{name: "document empty object", template: TemplateReceiptV1, body: `{}`, code: CodeProviderUnavailable, retryable: true},
		{name: "document zero ID", template: TemplateReceiptV1, body: `{"id":0}`, code: CodeProviderUnavailable, retryable: true},
		{name: "AnyDocs empty", template: TemplateDeliveryProofV1, code: CodeProviderOutcomeUnknown},
		{name: "AnyDocs truncated", template: TemplateDeliveryProofV1, body: `{"id":`, code: CodeProviderOutcomeUnknown},
		{name: "AnyDocs multiple values", template: TemplateDeliveryProofV1, body: `{} {}`, code: CodeProviderOutcomeUnknown},
		{name: "AnyDocs null", template: TemplateDeliveryProofV1, body: `null`, code: CodeProviderOutcomeUnknown},
		{name: "AnyDocs empty object", template: TemplateDeliveryProofV1, body: `{}`, code: CodeProviderOutcomeUnknown},
		{name: "AnyDocs zero ID", template: TemplateDeliveryProofV1, body: `{"id":0}`, code: CodeProviderOutcomeUnknown},
	} {
		t.Run(test.name, func(t *testing.T) {
			server := httptest.NewServer(http.HandlerFunc(func(writer http.ResponseWriter, request *http.Request) {
				writer.WriteHeader(http.StatusCreated)
				_, _ = io.WriteString(writer, test.body)
			}))
			defer server.Close()
			client := coreServerClient(t, server, "delivery_proof_test")
			request := validCoreRequest()
			request.Template = test.template
			result := NewExtractor(client).Extract(context.Background(), request)
			assertCoreFailure(t, result, test.code, test.retryable)
		})
	}
}

func TestMappingFailureIsPermanentAndDoesNotRepeatUpload(t *testing.T) {
	for _, template := range []string{TemplateReceiptV1, TemplateDeliveryProofV1} {
		t.Run(template, func(t *testing.T) {
			calls := 0
			server := httptest.NewServer(http.HandlerFunc(func(writer http.ResponseWriter, request *http.Request) {
				calls++
				writer.WriteHeader(http.StatusCreated)
				if template == TemplateReceiptV1 {
					_, _ = io.WriteString(writer, `{"id":1,"total":{}}`)
				} else {
					_, _ = io.WriteString(writer, `{"id":1,"line_items":{}}`)
				}
			}))
			defer server.Close()
			client := coreServerClient(t, server, "delivery_proof_test")
			request := validCoreRequest()
			request.Template = template
			result := NewExtractor(client).Extract(context.Background(), request)
			assertCoreFailure(t, result, CodeMappingFailed, false)
			if calls != 1 {
				t.Fatalf("provider calls = %d, want 1", calls)
			}
		})
	}
}

func TestInvalidDecimalIsPermanentMappingFailure(t *testing.T) {
	for _, value := range []string{`"+1"`, `"01"`, `"NaN"`} {
		server := httptest.NewServer(http.HandlerFunc(func(writer http.ResponseWriter, request *http.Request) {
			writer.WriteHeader(http.StatusCreated)
			_, _ = io.WriteString(writer, `{"id":1,"line_items":[{"quantity":`+value+`}]}`)
		}))
		client := coreServerClient(t, server, "")
		result := NewExtractor(client).Extract(context.Background(), validCoreRequest())
		assertCoreFailure(t, result, CodeMappingFailed, false)
		server.Close()
	}
}

func TestResponseBodyLimit(t *testing.T) {
	for _, test := range []struct {
		template  string
		code      ErrorCode
		retryable bool
	}{
		{template: TemplateReceiptV1, code: CodeProviderUnavailable, retryable: true},
		{template: TemplateDeliveryProofV1, code: CodeProviderOutcomeUnknown},
	} {
		t.Run(test.template, func(t *testing.T) {
			server := httptest.NewServer(http.HandlerFunc(func(writer http.ResponseWriter, request *http.Request) {
				writer.WriteHeader(http.StatusCreated)
				_, _ = io.WriteString(writer, `{"id":101}`)
			}))
			defer server.Close()
			client, err := NewVeryfiClient(VeryfiConfig{APIKey: "test-api-key", ClientID: "test-client-id", BaseURL: server.URL, DeliveryProofBlueprint: "delivery_proof_test", MaxResponseBytes: 4})
			if err != nil {
				t.Fatal(err)
			}
			request := validCoreRequest()
			request.Template = test.template
			result := NewExtractor(client).Extract(context.Background(), request)
			assertCoreFailure(t, result, test.code, test.retryable)
		})
	}
}

func TestVeryfiClientConfigurationValidation(t *testing.T) {
	for _, config := range []VeryfiConfig{
		{APIKey: "key"},
		{ClientID: "client"},
		{APIKey: "key", ClientID: "client", BaseURL: "file:///veryfi"},
		{APIKey: "key", ClientID: "client", Timeout: -time.Second},
	} {
		if _, err := NewVeryfiClient(config); err == nil {
			t.Fatalf("expected configuration error for %#v", config)
		}
	}
}

func assertCoreFailure(t *testing.T, result Result, code ErrorCode, retryable bool) {
	t.Helper()
	if result.Status != StatusFailed {
		t.Fatalf("status = %q", result.Status)
	}
	if result.Error == nil {
		t.Fatal("missing error")
	}
	if result.Error.Code != code || result.Error.Retryable != retryable {
		t.Fatalf("error = %#v, want code %q retryable %v", result.Error, code, retryable)
	}
	if result.Data != nil {
		t.Fatalf("failure data = %#v", result.Data)
	}
}
