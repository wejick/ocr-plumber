package ocr

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"log/slog"

	"github.com/aws/aws-lambda-go/events"
	"github.com/aws/aws-sdk-go-v2/aws"
	"github.com/aws/aws-sdk-go-v2/service/sqs"
)

type ResultPublisher interface {
	Publish(context.Context, Result) error
}

type SQSAPI interface {
	SendMessage(context.Context, *sqs.SendMessageInput, ...func(*sqs.Options)) (*sqs.SendMessageOutput, error)
}

type SQSPublisher struct {
	client   SQSAPI
	queueURL string
}

func NewSQSPublisher(client SQSAPI, queueURL string) *SQSPublisher {
	return &SQSPublisher{client: client, queueURL: queueURL}
}

func (p *SQSPublisher) Publish(ctx context.Context, result Result) error {
	if p == nil || p.client == nil || p.queueURL == "" {
		return errors.New("SQS publisher is not configured")
	}
	body, err := json.Marshal(result)
	if err != nil {
		return fmt.Errorf("encode result: %w", err)
	}
	_, err = p.client.SendMessage(ctx, &sqs.SendMessageInput{QueueUrl: aws.String(p.queueURL), MessageBody: aws.String(string(body))})
	if err != nil {
		return fmt.Errorf("publish result: %w", err)
	}
	return nil
}

type SQSHandler struct {
	extractor     ItemExtractor
	publisher     ResultPublisher
	observability *Observability
	logger        *slog.Logger
}

func NewSQSHandler(extractor ItemExtractor, publisher ResultPublisher, observers ...*Observability) *SQSHandler {
	observability := optionalObservability(observers)
	logger := slog.Default()
	if observability != nil && observability.Logger != nil {
		logger = observability.Logger
	}
	return &SQSHandler{extractor: extractor, publisher: publisher, observability: observability, logger: logger}
}

func (h *SQSHandler) Handle(ctx context.Context, event events.SQSEvent) (events.SQSEventResponse, error) {
	response := events.SQSEventResponse{BatchItemFailures: make([]events.SQSBatchItemFailure, 0)}
	var observability *Observability
	if h != nil {
		observability = h.observability
	}
	for _, message := range event.Records {
		request, decodeErr := decodeSQSRequest(message.Body)
		var validationError *ExtractionError
		if decodeErr != nil {
			request = ExtractionRequest{RequestID: message.MessageId}
			validationError = &ExtractionError{Code: CodeInvalidRequest, Message: "SQS body must contain one valid extraction object"}
		} else {
			validationError = validateSQSRequest(request)
		}
		if validationError != nil {
			result := failureResult(request, validationError)
			result = observeResult(ctx, result, "sqs", message.MessageId, 0, observability)
			if !h.publish(ctx, message.MessageId, result) {
				response.BatchItemFailures = append(response.BatchItemFailures, events.SQSBatchItemFailure{ItemIdentifier: message.MessageId})
			}
			continue
		}
		var extractor ItemExtractor
		if h != nil {
			extractor = h.extractor
		}
		result := extractWithObservability(ctx, extractor, request, "sqs", message.MessageId, observability)
		if result.Error != nil && result.Error.Retryable {
			h.increment("SQSRetries", result.Template)
			h.log().WarnContext(ctx, "SQS extraction will be retried", "message_id", message.MessageId, "request_id", result.RequestID, "template", result.Template, "error_code", result.Error.Code)
			response.BatchItemFailures = append(response.BatchItemFailures, events.SQSBatchItemFailure{ItemIdentifier: message.MessageId})
			continue
		}
		if !h.publish(ctx, message.MessageId, result) {
			response.BatchItemFailures = append(response.BatchItemFailures, events.SQSBatchItemFailure{ItemIdentifier: message.MessageId})
		}
	}
	return response, nil
}

func validateSQSRequest(request ExtractionRequest) *ExtractionError {
	if request.Template == TemplateDeliveryProofV1 {
		return &ExtractionError{Code: CodeInvalidRequest, Message: "delivery_proof_v1 is supported only through HTTP"}
	}
	if request.FileData != "" {
		return &ExtractionError{Code: CodeInvalidRequest, Message: "SQS supports file_url only"}
	}
	return nil
}

func (h *SQSHandler) publish(ctx context.Context, messageID string, result Result) bool {
	var err error
	if h == nil || h.publisher == nil {
		err = errors.New("SQS publisher is not configured")
	} else {
		err = h.publisher.Publish(ctx, result)
	}
	attributes := []any{"message_id", messageID, "request_id", result.RequestID, "template", result.Template, "status", result.Status}
	if result.Error != nil {
		attributes = append(attributes, "error_code", result.Error.Code)
	}
	if err != nil {
		h.increment("SQSResultPublishFailures", result.Template)
		h.increment("SQSRetries", result.Template)
		attributes = append(attributes, "error_type", fmt.Sprintf("%T", err))
		h.log().ErrorContext(ctx, "SQS result publication failed", attributes...)
		return false
	}
	h.log().InfoContext(ctx, "SQS result published", attributes...)
	return true
}

func (h *SQSHandler) log() *slog.Logger {
	if h != nil && h.logger != nil {
		return h.logger
	}
	return slog.Default()
}

func (h *SQSHandler) increment(name, template string) {
	if h != nil && h.observability != nil && h.observability.Metrics != nil {
		h.observability.Metrics.Increment(name, template)
	}
}

func decodeSQSRequest(body string) (ExtractionRequest, error) {
	decoder := json.NewDecoder(bytes.NewBufferString(body))
	decoder.DisallowUnknownFields()
	var request ExtractionRequest
	if err := decoder.Decode(&request); err != nil {
		return ExtractionRequest{}, err
	}
	var trailing any
	if err := decoder.Decode(&trailing); !errors.Is(err, io.EOF) {
		if err == nil {
			return ExtractionRequest{}, errors.New("multiple JSON values")
		}
		return ExtractionRequest{}, err
	}
	return request, nil
}
