package ocr

import (
	"context"
	"encoding/base64"
	"encoding/json"
	"net/http"
	"testing"

	"github.com/aws/aws-lambda-go/events"
)

func TestFunctionURLHandler(t *testing.T) {
	httpHandler := NewHTTPHandler(extractorFunc(func(_ context.Context, request ExtractionRequest) Result {
		return successResult(request, map[string]string{"source": "lambda"})
	}), 1)
	handler := FunctionURLHandler(httpHandler)
	body := `[{"request_id":"request","file_url":"https://example.com/receipt.jpg","template":"receipt_v1"}]`
	event := events.LambdaFunctionURLRequest{
		RawPath: "/v1/extractions",
		Headers: map[string]string{"host": "example.com", "content-type": "application/json"},
		Body:    body,
	}
	event.RequestContext.HTTP.Method = http.MethodPost
	response, err := handler(context.Background(), event)
	if err != nil {
		t.Fatal(err)
	}
	if response.StatusCode != http.StatusOK || response.Headers["Content-Type"] != "application/json" {
		t.Fatalf("response = %+v", response)
	}
	var results []Result
	if err := json.Unmarshal([]byte(response.Body), &results); err != nil {
		t.Fatal(err)
	}
	if len(results) != 1 || results[0].RequestID != "request" {
		t.Fatalf("results = %+v", results)
	}
}

func TestFunctionURLHandlerDecodesBase64Body(t *testing.T) {
	httpHandler := NewHTTPHandler(extractorFunc(func(_ context.Context, request ExtractionRequest) Result {
		return successResult(request, nil)
	}), 1)
	handler := FunctionURLHandler(httpHandler)
	body := `[{"request_id":"request","file_url":"https://example.com/receipt.jpg","template":"receipt_v1"}]`
	event := events.LambdaFunctionURLRequest{
		RawPath:         "/v1/extractions",
		Headers:         map[string]string{"host": "example.com", "content-type": "application/json"},
		Body:            base64.StdEncoding.EncodeToString([]byte(body)),
		IsBase64Encoded: true,
	}
	event.RequestContext.HTTP.Method = http.MethodPost
	response, err := handler(context.Background(), event)
	if err != nil || response.StatusCode != http.StatusOK {
		t.Fatalf("response = %+v, error = %v", response, err)
	}
}

func TestFunctionURLHandlerRejectsInvalidBase64Body(t *testing.T) {
	handler := FunctionURLHandler(http.NotFoundHandler())
	event := events.LambdaFunctionURLRequest{Body: "not-base64", IsBase64Encoded: true}
	response, err := handler(context.Background(), event)
	if err != nil || response.StatusCode != http.StatusBadRequest {
		t.Fatalf("response = %+v, error = %v", response, err)
	}
}
