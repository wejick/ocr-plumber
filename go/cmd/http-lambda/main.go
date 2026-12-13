package main

import (
	"log"

	"github.com/aws/aws-lambda-go/lambda"
	"ocr"
)

func main() {
	cfg, err := ocr.ConfigFromEnv()
	if err != nil {
		log.Fatal(err)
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
	handler := ocr.NewHTTPHandler(ocr.NewExtractor(client), cfg.HTTPBatchLimit)
	lambda.Start(ocr.FunctionURLHandler(handler))
}
