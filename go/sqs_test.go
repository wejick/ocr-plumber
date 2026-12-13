package ocr

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"log/slog"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"

	"github.com/aws/aws-lambda-go/events"
	"github.com/aws/aws-sdk-go-v2/service/sqs"
)

type publisherFunc func(context.Context, Result) error

func (f publisherFunc) Publish(ctx context.Context, result Result) error {
	return f(ctx, result)
}

func sqsEvent(id, body string) events.SQSEvent {
	return events.SQSEvent{Records: []events.SQSMessage{{MessageId: id, Body: body}}}
}

func TestSQSHandlerPublishesSuccess(t *testing.T) {
	var published []Result
	handler := NewSQSHandler(extractorFunc(func(_ context.Context, request ExtractionRequest) Result {
		return successResult(request, map[string]string{"value": "ok"})
	}), publisherFunc(func(_ context.Context, result Result) error {
		published = append(published, result)
		return nil
	}))
	response, err := handler.Handle(context.Background(), sqsEvent("message", `{"request_id":"request","file_url":"https://example.com/receipt.jpg","template":"receipt_v1"}`))
	if err != nil || len(response.BatchItemFailures) != 0 || len(published) != 1 {
		t.Fatalf("response = %+v, error = %v, published = %+v", response, err, published)
	}
}

func TestSQSHandlerPublishesPermanentFailure(t *testing.T) {
	var published []Result
	handler := NewSQSHandler(extractorFunc(func(_ context.Context, request ExtractionRequest) Result {
		return failureResult(request, &ExtractionError{Code: CodeProviderRejected, Message: "rejected"})
	}), publisherFunc(func(_ context.Context, result Result) error {
		published = append(published, result)
		return nil
	}))
	response, err := handler.Handle(context.Background(), sqsEvent("message", `{"request_id":"request","file_url":"https://example.com/receipt.jpg","template":"receipt_v1"}`))
	if err != nil || len(response.BatchItemFailures) != 0 || len(published) != 1 || published[0].Error == nil {
		t.Fatalf("response = %+v, error = %v, published = %+v", response, err, published)
	}
}

func TestSQSHandlerRetriesTransientFailureWithoutPublishing(t *testing.T) {
	published := false
	handler := NewSQSHandler(extractorFunc(func(_ context.Context, request ExtractionRequest) Result {
		return failureResult(request, &ExtractionError{Code: CodeTimeout, Message: "timeout", Retryable: true})
	}), publisherFunc(func(_ context.Context, result Result) error {
		published = true
		return nil
	}))
	response, err := handler.Handle(context.Background(), sqsEvent("message", `{"request_id":"request","file_url":"https://example.com/receipt.jpg","template":"receipt_v1"}`))
	if err != nil || published || len(response.BatchItemFailures) != 1 || response.BatchItemFailures[0].ItemIdentifier != "message" {
		t.Fatalf("response = %+v, error = %v, published = %v", response, err, published)
	}
}

func TestSQSRetryLoggingIsSafeAndDiagnostic(t *testing.T) {
	var logs bytes.Buffer
	previous := slog.Default()
	slog.SetDefault(slog.New(slog.NewTextHandler(&logs, nil)))
	t.Cleanup(func() { slog.SetDefault(previous) })
	handler := NewSQSHandler(extractorFunc(func(_ context.Context, request ExtractionRequest) Result {
		return failureResult(request, &ExtractionError{Code: CodeTimeout, Message: "timeout", Retryable: true})
	}), publisherFunc(func(_ context.Context, result Result) error { return nil }))
	event := sqsEvent("message", `{"request_id":"request","file_url":"https://example.com/private.jpg?signature=secret","template":"receipt_v1"}`)
	_, err := handler.Handle(context.Background(), event)
	if err != nil {
		t.Fatal(err)
	}
	text := logs.String()
	for _, expected := range []string{"message", "request", "receipt_v1", string(CodeTimeout)} {
		if !strings.Contains(text, expected) {
			t.Fatalf("log %q does not contain %q", text, expected)
		}
	}
	if strings.Contains(text, "example.com") || strings.Contains(text, "signature=secret") {
		t.Fatalf("log contains document URL: %q", text)
	}
}

func TestSQSHandlerRetriesNullProviderResponse(t *testing.T) {
	server := httptest.NewServer(http.HandlerFunc(func(writer http.ResponseWriter, request *http.Request) {
		writer.WriteHeader(http.StatusCreated)
		_, _ = writer.Write([]byte("null"))
	}))
	defer server.Close()
	published := false
	handler := NewSQSHandler(NewExtractor(coreServerClient(t, server, "")), publisherFunc(func(_ context.Context, result Result) error {
		published = true
		return nil
	}))
	response, err := handler.Handle(context.Background(), sqsEvent("message", `{"request_id":"request","file_url":"https://example.com/receipt.jpg","template":"receipt_v1"}`))
	if err != nil || published || len(response.BatchItemFailures) != 1 {
		t.Fatalf("response = %+v, error = %v, published = %v", response, err, published)
	}
}

func TestSQSHandlerRetriesWhenResultPublicationFails(t *testing.T) {
	handler := NewSQSHandler(extractorFunc(func(_ context.Context, request ExtractionRequest) Result {
		return successResult(request, nil)
	}), publisherFunc(func(_ context.Context, result Result) error {
		return errors.New("unavailable")
	}))
	response, err := handler.Handle(context.Background(), sqsEvent("message", `{"request_id":"request","file_url":"https://example.com/receipt.jpg","template":"receipt_v1"}`))
	if err != nil || len(response.BatchItemFailures) != 1 {
		t.Fatalf("response = %+v, error = %v", response, err)
	}
}

func TestSQSHandlerRejectsAnyDocsBeforeExtraction(t *testing.T) {
	calls := 0
	var published []Result
	handler := NewSQSHandler(extractorFunc(func(_ context.Context, request ExtractionRequest) Result {
		calls++
		return successResult(request, nil)
	}), publisherFunc(func(_ context.Context, result Result) error {
		published = append(published, result)
		return nil
	}))
	response, err := handler.Handle(context.Background(), sqsEvent("message", `{"request_id":"request","file_url":"https://example.com/proof.jpg","template":"delivery_proof_v1"}`))
	if err != nil || calls != 0 || len(response.BatchItemFailures) != 0 || len(published) != 1 || published[0].Error == nil || published[0].Error.Retryable {
		t.Fatalf("response = %+v, error = %v, calls = %d, published = %+v", response, err, calls, published)
	}
}

func TestSQSHandlerRejectsBase64BeforeExtraction(t *testing.T) {
	calls := 0
	handler := NewSQSHandler(extractorFunc(func(_ context.Context, request ExtractionRequest) Result {
		calls++
		return successResult(request, nil)
	}), publisherFunc(func(_ context.Context, result Result) error { return nil }))
	response, err := handler.Handle(context.Background(), sqsEvent("message", `{"request_id":"request","file_data":"YQ==","file_name":"a.jpg","template":"receipt_v1"}`))
	if err != nil || calls != 0 || len(response.BatchItemFailures) != 0 {
		t.Fatalf("response = %+v, error = %v, calls = %d", response, err, calls)
	}
}

func TestSQSHandlerHandlesMalformedAndPartialBatch(t *testing.T) {
	var published []Result
	handler := NewSQSHandler(extractorFunc(func(_ context.Context, request ExtractionRequest) Result {
		return successResult(request, nil)
	}), publisherFunc(func(_ context.Context, result Result) error {
		published = append(published, result)
		return nil
	}))
	event := events.SQSEvent{Records: []events.SQSMessage{
		{MessageId: "bad-json", Body: `{`},
		{MessageId: "trailing", Body: `{} {}`},
		{MessageId: "unknown", Body: `{"unknown":true}`},
		{MessageId: "good", Body: `{"request_id":"request","file_url":"https://example.com/receipt.jpg","template":"receipt_v1"}`},
	}}
	response, err := handler.Handle(context.Background(), event)
	if err != nil || len(response.BatchItemFailures) != 0 || len(published) != 4 {
		t.Fatalf("response = %+v, error = %v, published = %+v", response, err, published)
	}
	for index := 0; index < 3; index++ {
		if published[index].Status != StatusFailed || published[index].RequestID == "" {
			t.Fatalf("unexpected malformed result: %+v", published[index])
		}
	}
}

func TestSQSHandlerTransportValidationUsesMessageID(t *testing.T) {
	var published []Result
	handler := NewSQSHandler(NewExtractor(nil), publisherFunc(func(_ context.Context, result Result) error {
		published = append(published, result)
		return nil
	}))
	response, err := handler.Handle(context.Background(), sqsEvent("message", `{"file_data":"YQ==","file_name":"a.jpg","template":"receipt_v1"}`))
	if err != nil || len(response.BatchItemFailures) != 0 || len(published) != 1 || published[0].RequestID != "message" {
		t.Fatalf("response = %+v, error = %v, published = %+v", response, err, published)
	}
}

func TestSQSHandlerUsesMessageIDForMissingRequestID(t *testing.T) {
	var published []Result
	handler := NewSQSHandler(NewExtractor(nil), publisherFunc(func(_ context.Context, result Result) error {
		published = append(published, result)
		return nil
	}))
	response, err := handler.Handle(context.Background(), sqsEvent("message", `{"file_url":"https://example.com/receipt.jpg","template":"receipt_v1"}`))
	if err != nil || len(response.BatchItemFailures) != 0 || len(published) != 1 || published[0].RequestID != "message" {
		t.Fatalf("response = %+v, error = %v, published = %+v", response, err, published)
	}
}

func TestSQSHandlerMixedBatchReturnsOnlyRetryableIDs(t *testing.T) {
	var published []Result
	handler := NewSQSHandler(extractorFunc(func(_ context.Context, request ExtractionRequest) Result {
		switch request.RequestID {
		case "permanent":
			return failureResult(request, &ExtractionError{Code: CodeProviderRejected, Message: "rejected"})
		case "retry":
			return failureResult(request, &ExtractionError{Code: CodeTimeout, Message: "timeout", Retryable: true})
		default:
			return successResult(request, nil)
		}
	}), publisherFunc(func(_ context.Context, result Result) error {
		published = append(published, result)
		return nil
	}))
	event := events.SQSEvent{Records: []events.SQSMessage{
		{MessageId: "success-message", Body: `{"request_id":"success","file_url":"https://example.com/receipt.jpg","template":"receipt_v1"}`},
		{MessageId: "permanent-message", Body: `{"request_id":"permanent","file_url":"https://example.com/receipt.jpg","template":"receipt_v1"}`},
		{MessageId: "retry-message", Body: `{"request_id":"retry","file_url":"https://example.com/receipt.jpg","template":"receipt_v1"}`},
	}}
	response, err := handler.Handle(context.Background(), event)
	if err != nil || len(response.BatchItemFailures) != 1 || response.BatchItemFailures[0].ItemIdentifier != "retry-message" || len(published) != 2 {
		t.Fatalf("response = %+v, error = %v, published = %+v", response, err, published)
	}
}

func TestSQSHandlerRepeatedDeliveryCanPublishDuplicateResult(t *testing.T) {
	published := 0
	handler := NewSQSHandler(extractorFunc(func(_ context.Context, request ExtractionRequest) Result {
		return successResult(request, nil)
	}), publisherFunc(func(_ context.Context, result Result) error {
		published++
		return nil
	}))
	event := sqsEvent("message", `{"request_id":"request","file_url":"https://example.com/receipt.jpg","template":"receipt_v1"}`)
	for range 2 {
		response, err := handler.Handle(context.Background(), event)
		if err != nil || len(response.BatchItemFailures) != 0 {
			t.Fatalf("response = %+v, error = %v", response, err)
		}
	}
	if published != 2 {
		t.Fatalf("published = %d", published)
	}
}

type sqsAPIFunc func(context.Context, *sqs.SendMessageInput, ...func(*sqs.Options)) (*sqs.SendMessageOutput, error)

func (f sqsAPIFunc) SendMessage(ctx context.Context, input *sqs.SendMessageInput, options ...func(*sqs.Options)) (*sqs.SendMessageOutput, error) {
	return f(ctx, input, options...)
}

func TestSQSPublisher(t *testing.T) {
	var input *sqs.SendMessageInput
	publisher := NewSQSPublisher(sqsAPIFunc(func(_ context.Context, sent *sqs.SendMessageInput, _ ...func(*sqs.Options)) (*sqs.SendMessageOutput, error) {
		input = sent
		return &sqs.SendMessageOutput{}, nil
	}), "queue")
	result := Result{RequestID: "request", Status: StatusSucceeded, Template: TemplateReceiptV1}
	if err := publisher.Publish(context.Background(), result); err != nil {
		t.Fatal(err)
	}
	if input == nil || *input.QueueUrl != "queue" {
		t.Fatalf("input = %+v", input)
	}
	var decoded Result
	if err := json.Unmarshal([]byte(*input.MessageBody), &decoded); err != nil {
		t.Fatal(err)
	}
	if decoded.RequestID != result.RequestID {
		t.Fatalf("decoded = %+v", decoded)
	}
}
