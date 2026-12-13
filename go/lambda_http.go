package ocr

import (
	"bytes"
	"context"
	"encoding/base64"
	"net/http"
	"net/url"
	"strings"

	"github.com/aws/aws-lambda-go/events"
)

func FunctionURLHandler(handler http.Handler) func(context.Context, events.LambdaFunctionURLRequest) (events.LambdaFunctionURLResponse, error) {
	return func(ctx context.Context, event events.LambdaFunctionURLRequest) (events.LambdaFunctionURLResponse, error) {
		body := []byte(event.Body)
		if event.IsBase64Encoded {
			decoded, err := base64.StdEncoding.DecodeString(event.Body)
			if err != nil {
				return functionURLResponse(http.StatusBadRequest, "invalid base64 request body"), nil
			}
			body = decoded
		}
		host := event.Headers["host"]
		target := &url.URL{Scheme: "https", Host: host, Path: event.RawPath, RawQuery: event.RawQueryString}
		request, err := http.NewRequestWithContext(ctx, event.RequestContext.HTTP.Method, target.String(), bytes.NewReader(body))
		if err != nil {
			return functionURLResponse(http.StatusBadRequest, "invalid HTTP request"), nil
		}
		for name, value := range event.Headers {
			request.Header.Set(name, value)
		}
		request.Host = host
		writer := &functionURLWriter{header: make(http.Header), status: http.StatusOK}
		handler.ServeHTTP(writer, request)
		headers := make(map[string]string, len(writer.header))
		for name, values := range writer.header {
			headers[name] = strings.Join(values, ",")
		}
		return events.LambdaFunctionURLResponse{StatusCode: writer.status, Headers: headers, Body: writer.body.String()}, nil
	}
}

func functionURLResponse(status int, message string) events.LambdaFunctionURLResponse {
	return events.LambdaFunctionURLResponse{StatusCode: status, Headers: map[string]string{"Content-Type": "text/plain"}, Body: message}
}

type functionURLWriter struct {
	header http.Header
	body   bytes.Buffer
	status int
}

func (w *functionURLWriter) Header() http.Header {
	return w.header
}

func (w *functionURLWriter) WriteHeader(status int) {
	w.status = status
}

func (w *functionURLWriter) Write(data []byte) (int, error) {
	return w.body.Write(data)
}
