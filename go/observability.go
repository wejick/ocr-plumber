package ocr

import (
	"context"
	"encoding/json"
	"io"
	"log/slog"
	"sync"
	"time"
)

type Observability struct {
	Logger  *slog.Logger
	Metrics *Metrics
}

type Metrics struct {
	mu     sync.Mutex
	output io.Writer
	now    func() time.Time
}

type metricValue struct {
	name  string
	unit  string
	value int64
}

func NewObservability(logOutput, metricOutput io.Writer) *Observability {
	if logOutput == nil {
		logOutput = io.Discard
	}
	if metricOutput == nil {
		metricOutput = io.Discard
	}
	return &Observability{
		Logger: slog.New(slog.NewJSONHandler(logOutput, &slog.HandlerOptions{ReplaceAttr: func(_ []string, attribute slog.Attr) slog.Attr {
			switch attribute.Key {
			case slog.TimeKey:
				attribute.Key = "timestamp"
			case slog.MessageKey:
				attribute.Key = "message"
			}
			return attribute
		}})),
		Metrics: &Metrics{output: metricOutput, now: time.Now},
	}
}

func (m *Metrics) RecordExtraction(result Result, duration time.Duration) {
	milliseconds := duration.Milliseconds()
	if milliseconds < 0 {
		milliseconds = 0
	}
	m.emit(result.Template, []metricValue{
		{name: "Extractions", unit: "Count", value: 1},
		{name: "ExtractionSuccesses", unit: "Count", value: metricBool(result.Status == StatusSucceeded)},
		{name: "ExtractionFailures", unit: "Count", value: metricBool(result.Status == StatusFailed)},
		{name: "ExtractionLatency", unit: "Milliseconds", value: milliseconds},
	})
}

func (m *Metrics) Increment(name, template string) {
	m.emit(template, []metricValue{{name: name, unit: "Count", value: 1}})
}

func (m *Metrics) emit(template string, values []metricValue) {
	if m == nil || m.output == nil {
		return
	}
	definitions := make([]map[string]string, len(values))
	document := map[string]any{"Template": metricTemplate(template)}
	for index, value := range values {
		definitions[index] = map[string]string{"Name": value.name, "Unit": value.unit}
		document[value.name] = value.value
	}
	document["_aws"] = map[string]any{
		"Timestamp": m.now().UnixMilli(),
		"CloudWatchMetrics": []any{map[string]any{
			"Namespace":  "OCRPlumber",
			"Dimensions": [][]string{{"Template"}},
			"Metrics":    definitions,
		}},
	}
	m.mu.Lock()
	defer m.mu.Unlock()
	_ = json.NewEncoder(m.output).Encode(document)
}

func metricBool(value bool) int64 {
	if value {
		return 1
	}
	return 0
}

func metricTemplate(template string) string {
	if supportedTemplate(template) {
		return template
	}
	return "unknown"
}

func optionalObservability(options []*Observability) *Observability {
	if len(options) == 0 {
		return nil
	}
	return options[0]
}

func extractWithObservability(ctx context.Context, extractor ItemExtractor, request ExtractionRequest, transport, messageID string, observability *Observability) Result {
	started := time.Now()
	var result Result
	if extractor == nil {
		result = failureResult(request, &ExtractionError{Code: CodeConfiguration, Message: "extractor is not configured", Retryable: true})
	} else {
		result = extractor.Extract(ctx, request)
	}
	return observeResult(ctx, result, transport, messageID, time.Since(started), observability)
}

func observeResult(ctx context.Context, result Result, transport, messageID string, duration time.Duration, observability *Observability) Result {
	if result.RequestID == "" {
		result.RequestID = messageID
	}
	if observability == nil {
		return result
	}
	milliseconds := duration.Milliseconds()
	if milliseconds < 0 {
		milliseconds = 0
	}
	attributes := []any{
		"request_id", result.RequestID,
		"template", result.Template,
		"status", result.Status,
		"transport", transport,
		"duration_ms", milliseconds,
	}
	if messageID != "" {
		attributes = append(attributes, "message_id", messageID)
	}
	if observability.Logger != nil {
		if result.Error != nil {
			attributes = append(attributes, "error_code", result.Error.Code)
			observability.Logger.WarnContext(ctx, "OCR extraction failed", attributes...)
		} else {
			observability.Logger.InfoContext(ctx, "OCR extraction completed", attributes...)
		}
	}
	if observability.Metrics != nil {
		observability.Metrics.RecordExtraction(result, duration)
	}
	return result
}
