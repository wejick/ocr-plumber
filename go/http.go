package ocr

import (
	"context"
	"encoding/json"
	"errors"
	"io"
	"net/http"
	"strings"
)

const maxHTTPBodyBytes = 29 << 20

type ItemExtractor interface {
	Extract(context.Context, ExtractionRequest) Result
}

func NewHTTPHandler(extractor ItemExtractor, batchLimit int) http.Handler {
	if batchLimit < 1 {
		batchLimit = defaultHTTPBatchLimit
	}
	mux := http.NewServeMux()
	mux.HandleFunc("POST /v1/extractions", func(w http.ResponseWriter, r *http.Request) {
		mediaType := strings.TrimSpace(strings.Split(r.Header.Get("Content-Type"), ";")[0])
		if !strings.EqualFold(mediaType, "application/json") {
			writeBatchError(w, "Content-Type must be application/json")
			return
		}
		r.Body = http.MaxBytesReader(w, r.Body, maxHTTPBodyBytes)
		decoder := json.NewDecoder(r.Body)
		decoder.DisallowUnknownFields()
		var requests []ExtractionRequest
		if err := decoder.Decode(&requests); err != nil {
			writeBatchError(w, "request body must be a valid JSON array")
			return
		}
		var trailing any
		if err := decoder.Decode(&trailing); !errors.Is(err, io.EOF) {
			writeBatchError(w, "request body must contain only one JSON array")
			return
		}
		if requests == nil || len(requests) == 0 {
			writeBatchError(w, "batch must not be null or empty")
			return
		}
		if len(requests) > batchLimit {
			writeBatchError(w, "batch exceeds the configured limit")
			return
		}
		seen := make(map[string]struct{}, len(requests))
		for _, request := range requests {
			if request.RequestID == "" {
				continue
			}
			if _, exists := seen[request.RequestID]; exists {
				writeBatchError(w, "request_id values must be unique within a batch")
				return
			}
			seen[request.RequestID] = struct{}{}
		}
		results := make([]Result, len(requests))
		for index, request := range requests {
			if extractor == nil {
				results[index] = failureResult(request, &ExtractionError{Code: CodeConfiguration, Message: "extractor is not configured", Retryable: true})
				continue
			}
			results[index] = extractor.Extract(r.Context(), request)
		}
		w.Header().Set("Content-Type", "application/json")
		w.WriteHeader(http.StatusOK)
		_ = json.NewEncoder(w).Encode(results)
	})
	return mux
}

func writeBatchError(w http.ResponseWriter, message string) {
	w.Header().Set("Content-Type", "application/json")
	w.WriteHeader(http.StatusBadRequest)
	_ = json.NewEncoder(w).Encode(struct {
		Error *ExtractionError `json:"error"`
	}{Error: &ExtractionError{Code: CodeInvalidRequest, Message: message}})
}
