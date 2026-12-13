package main

import (
	"log"
	"net/http"
	"time"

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
	server := &http.Server{
		Addr:              ":" + cfg.Port,
		Handler:           handler,
		ReadHeaderTimeout: 5 * time.Second,
		ReadTimeout:       time.Minute,
		WriteTimeout:      time.Duration(cfg.HTTPBatchLimit)*cfg.VeryfiTimeout + 30*time.Second,
		IdleTimeout:       time.Minute,
	}
	log.Printf("OCR HTTP server listening on port %s", cfg.Port)
	log.Fatal(server.ListenAndServe())
}
