package main

import (
	"net/http"
	"os"
	"time"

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
	server := &http.Server{
		Addr:              ":" + cfg.Port,
		Handler:           handler,
		ReadHeaderTimeout: 5 * time.Second,
		ReadTimeout:       time.Minute,
		WriteTimeout:      time.Duration(cfg.HTTPBatchLimit)*cfg.VeryfiTimeout + 30*time.Second,
		IdleTimeout:       time.Minute,
	}
	observability.Logger.Info("OCR HTTP server listening", "port", cfg.Port)
	if err := server.ListenAndServe(); err != nil {
		observability.Logger.Error("OCR HTTP server stopped", "error", err)
		os.Exit(1)
	}
}
