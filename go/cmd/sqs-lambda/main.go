package main

import (
	"context"
	"log"

	"github.com/aws/aws-lambda-go/lambda"
	awsconfig "github.com/aws/aws-sdk-go-v2/config"
	"github.com/aws/aws-sdk-go-v2/service/sqs"
	"ocr"
)

func main() {
	cfg, err := ocr.ConfigFromEnv()
	if err != nil {
		log.Fatal(err)
	}
	if cfg.OutputQueueURL == "" {
		log.Fatal("OUTPUT_QUEUE_URL is required")
	}
	client, err := ocr.NewVeryfiClient(ocr.VeryfiConfig{
		APIKey:                 cfg.VeryfiAPIKey,
		ClientID:               cfg.VeryfiClientID,
		BaseURL:                cfg.VeryfiBaseURL,
		DeliveryProofBlueprint: cfg.DeliveryProofBlueprint,
		Timeout:                cfg.VeryfiTimeout,
	})
	if err != nil {
		log.Fatal(err)
	}
	awsConfig, err := awsconfig.LoadDefaultConfig(context.Background())
	if err != nil {
		log.Fatal(err)
	}
	publisher := ocr.NewSQSPublisher(sqs.NewFromConfig(awsConfig), cfg.OutputQueueURL)
	handler := ocr.NewSQSHandler(ocr.NewExtractor(client), publisher)
	lambda.Start(handler.Handle)
}
