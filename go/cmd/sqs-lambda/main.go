package main

import (
	"context"
	"errors"
	"os"

	"github.com/aws/aws-lambda-go/lambda"
	awsconfig "github.com/aws/aws-sdk-go-v2/config"
	"github.com/aws/aws-sdk-go-v2/service/sqs"
	"ocr"
)

func main() {
	observability := ocr.NewObservability(os.Stderr, os.Stdout)
	cfg, err := ocr.ConfigFromEnv()
	if err != nil {
		observability.Logger.Error("startup failed", "error", err)
		os.Exit(1)
	}
	if cfg.OutputQueueURL == "" {
		observability.Logger.Error("startup failed", "error", errors.New("OUTPUT_QUEUE_URL is required"))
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
	awsConfig, err := awsconfig.LoadDefaultConfig(context.Background())
	if err != nil {
		observability.Logger.Error("startup failed", "error", err)
		os.Exit(1)
	}
	publisher := ocr.NewSQSPublisher(sqs.NewFromConfig(awsConfig), cfg.OutputQueueURL)
	handler := ocr.NewSQSHandler(ocr.NewExtractor(client), publisher, observability)
	lambda.Start(handler.Handle)
}
