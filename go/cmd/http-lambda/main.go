package main

import (
	"os"

	"github.com/aws/aws-lambda-go/lambda"
	"ocr"
)

func main() {
	observability := ocr.NewObservability(os.Stderr, os.Stdout)
	cfg, err := ocr.ConfigFromEnv()
	if err != nil {
		observability.Logger.Error("startup failed", "error", err)
		os.Exit(1)
	}
	client, err := ocr.NewVeryfiClient(ocr.VeryfiConfig{
		APIKey:                 cfg.VeryfiAPIKey,
		ClientID:               cfg.VeryfiClientID,
		BaseURL:                cfg.VeryfiBaseURL,
		DeliveryProofBlueprint: cfg.DeliveryProofBlueprint,
		Timeout:                cfg.VeryfiTimeout,
	})
	if err != nil {
		observability.Logger.Error("startup failed", "error", err)
		os.Exit(1)
	}
	handler := ocr.NewHTTPHandler(ocr.NewExtractor(client), cfg.HTTPBatchLimit, observability)
	lambda.Start(ocr.FunctionURLHandler(handler))
}
