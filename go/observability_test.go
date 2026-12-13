package ocr

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
	"time"

	"github.com/aws/aws-lambda-go/events"
)

type emfDocument struct {
	AWS struct {
		Timestamp         int64 `json:"Timestamp"`
		CloudWatchMetrics []struct {
			Namespace  string     `json:"Namespace"`
			Dimensions [][]string `json:"Dimensions"`
			Metrics    []struct {
				Name string `json:"Name"`
				Unit string `json:"Unit"`
			} `json:"Metrics"`
		} `json:"CloudWatchMetrics"`
	} `json:"_aws"`
	Template                 string `json:"Template"`
	Extractions              int64  `json:"Extractions"`
	ExtractionSuccesses      int64  `json:"ExtractionSuccesses"`
	ExtractionFailures       int64  `json:"ExtractionFailures"`
	ExtractionLatency        int64  `json:"ExtractionLatency"`
	SQSRetries               int64  `json:"SQSRetries"`
	SQSResultPublishFailures int64  `json:"SQSResultPublishFailures"`
}

func decodeEMF(t *testing.T, buffer *bytes.Buffer) emfDocument {
	t.Helper()
	var document emfDocument
	if err := json.NewDecoder(bytes.NewReader(buffer.Bytes())).Decode(&document); err != nil {
		t.Fatal(err)
	}
	return document
}

func TestObservabilityEmitsStructuredLogAndMetrics(t *testing.T) {
	var logs, metricOutput bytes.Buffer
	observability := NewObservability(&logs, &metricOutput)
	request := ExtractionRequest{RequestID: "request", FileURL: "https://example.com/private.jpg", Template: TemplateReceiptV1}
	result := extractWithObservability(context.Background(), extractorFunc(func(_ context.Context, request ExtractionRequest) Result {
		return successResult(request, map[string]string{"value": "ok"})
	}), request, "http", "", observability)
	if result.Status != StatusSucceeded {
		t.Fatalf("result = %+v", result)
	}
	var logEntry map[string]any
	if err := json.NewDecoder(bytes.NewReader(logs.Bytes())).Decode(&logEntry); err != nil {
		t.Fatal(err)
	}
	if logEntry["message"] != "OCR extraction completed" || logEntry["request_id"] != "request" || logEntry["transport"] != "http" {
		t.Fatalf("log = %+v", logEntry)
	}
	if strings.Contains(logs.String(), "example.com") {
		t.Fatalf("document URL leaked in log: %s", logs.String())
	}
	metric := decodeEMF(t, &metricOutput)
	if metric.AWS.Timestamp == 0 || len(metric.AWS.CloudWatchMetrics) != 1 {
		t.Fatalf("metric metadata = %+v", metric.AWS)
	}
	directive := metric.AWS.CloudWatchMetrics[0]
	if directive.Namespace != "OCRPlumber" || len(directive.Dimensions) != 1 || len(directive.Dimensions[0]) != 1 || directive.Dimensions[0][0] != "Template" || len(directive.Metrics) != 4 {
		t.Fatalf("metric directive = %+v", directive)
	}
	if metric.Template != TemplateReceiptV1 || metric.Extractions != 1 || metric.ExtractionSuccesses != 1 || metric.ExtractionFailures != 0 {
		t.Fatalf("metric = %+v", metric)
	}
}

func TestHTTPObservabilityIntegration(t *testing.T) {
	server := httptest.NewServer(http.HandlerFunc(func(writer http.ResponseWriter, request *http.Request) {
		writer.WriteHeader(http.StatusCreated)
		_, _ = writer.Write([]byte(coreFixture(t, "receipt_response.json")))
	}))
	defer server.Close()
	var logs, metricOutput bytes.Buffer
	observability := NewObservability(&logs, &metricOutput)
	handler := NewHTTPHandler(NewExtractor(coreServerClient(t, server, "")), 1, observability)
	request := httptest.NewRequest(http.MethodPost, "/v1/extractions", strings.NewReader(`[{"request_id":"request","file_url":"https://example.com/receipt.jpg","template":"receipt_v1"}]`))
	request.Header.Set("Content-Type", "application/json")
	response := httptest.NewRecorder()
	handler.ServeHTTP(response, request)
	if response.Code != http.StatusOK {
		t.Fatalf("status = %d, body = %s", response.Code, response.Body.String())
	}
	if !strings.Contains(logs.String(), `"message":"OCR extraction completed"`) || !strings.Contains(logs.String(), `"request_id":"request"`) {
		t.Fatalf("logs = %s", logs.String())
	}
	metric := decodeEMF(t, &metricOutput)
	if metric.Extractions != 1 || metric.ExtractionSuccesses != 1 || metric.ExtractionFailures != 0 {
		t.Fatalf("metric = %+v", metric)
	}
}

func TestMetricTemplateCardinality(t *testing.T) {
	var output bytes.Buffer
	observability := NewObservability(nil, &output)
	attackerControlled := strings.Repeat("x", 1_000)
	observability.Metrics.Increment("SQSRetries", attackerControlled)
	metric := decodeEMF(t, &output)
	if metric.Template != "unknown" || strings.Contains(output.String(), attackerControlled) {
		t.Fatalf("metric = %+v", metric)
	}
}

func TestSQSValidationObservabilityAndCorrelation(t *testing.T) {
	var logs, metricOutput bytes.Buffer
	observability := NewObservability(&logs, &metricOutput)
	var published []Result
	handler := NewSQSHandler(extractorFunc(func(_ context.Context, request ExtractionRequest) Result {
		return successResult(request, nil)
	}), publisherFunc(func(_ context.Context, result Result) error {
		published = append(published, result)
		return nil
	}), observability)
	response, err := handler.Handle(context.Background(), events.SQSEvent{Records: []events.SQSMessage{{MessageId: "message", Body: "{"}}})
	if err != nil || len(response.BatchItemFailures) != 0 || len(published) != 1 {
		t.Fatalf("response = %+v, error = %v, published = %+v", response, err, published)
	}
	var logEntry map[string]any
	if err := json.NewDecoder(bytes.NewReader(logs.Bytes())).Decode(&logEntry); err != nil {
		t.Fatal(err)
	}
	if logEntry["message_id"] != "message" || logEntry["request_id"] != "message" || logEntry["message"] != "OCR extraction failed" {
		t.Fatalf("log = %+v", logEntry)
	}
	metric := decodeEMF(t, &metricOutput)
	if metric.Extractions != 1 || metric.ExtractionFailures != 1 || metric.Template != "unknown" {
		t.Fatalf("metric = %+v", metric)
	}
}

func TestSQSObservabilityCounters(t *testing.T) {
	var retryLogs, retryMetrics bytes.Buffer
	retryHandler := NewSQSHandler(extractorFunc(func(_ context.Context, request ExtractionRequest) Result {
		return failureResult(request, &ExtractionError{Code: CodeTimeout, Message: "timeout", Retryable: true})
	}), publisherFunc(func(_ context.Context, result Result) error { return nil }), NewObservability(&retryLogs, &retryMetrics))
	_, err := retryHandler.Handle(context.Background(), events.SQSEvent{Records: []events.SQSMessage{{MessageId: "retry", Body: `{"request_id":"request","file_url":"https://example.com/receipt.jpg","template":"receipt_v1"}`}}})
	if err != nil || !strings.Contains(retryMetrics.String(), `"SQSRetries":1`) {
		t.Fatalf("error = %v, metrics = %s", err, retryMetrics.String())
	}

	var publicationLogs, publicationMetrics bytes.Buffer
	publicationHandler := NewSQSHandler(extractorFunc(func(_ context.Context, request ExtractionRequest) Result {
		return successResult(request, nil)
	}), publisherFunc(func(_ context.Context, result Result) error { return errors.New("unavailable") }), NewObservability(&publicationLogs, &publicationMetrics))
	_, err = publicationHandler.Handle(context.Background(), events.SQSEvent{Records: []events.SQSMessage{{MessageId: "publication", Body: `{"request_id":"request","file_url":"https://example.com/receipt.jpg","template":"receipt_v1"}`}}})
	if err != nil || !strings.Contains(publicationMetrics.String(), `"SQSResultPublishFailures":1`) || !strings.Contains(publicationMetrics.String(), `"SQSRetries":1`) {
		t.Fatalf("error = %v, metrics = %s", err, publicationMetrics.String())
	}
	if strings.Contains(publicationLogs.String(), "unavailable") {
		t.Fatalf("publication error leaked: %s", publicationLogs.String())
	}
}

func TestObservabilityLatencyIsNonnegative(t *testing.T) {
	var output bytes.Buffer
	metrics := &Metrics{output: &output, now: time.Now}
	metrics.RecordExtraction(Result{Status: StatusFailed, Template: "unknown"}, -time.Second)
	if decodeEMF(t, &output).ExtractionLatency != 0 {
		t.Fatal("negative latency was emitted")
	}
}
