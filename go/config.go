package ocr

import (
	"fmt"
	"net/url"
	"os"
	"strconv"
	"strings"
	"time"
)

const (
	defaultVeryfiBaseURL  = "https://api.veryfi.com"
	defaultHTTPBatchLimit = 10
	defaultVeryfiTimeout  = 60 * time.Second
)

type Config struct {
	VeryfiBaseURL          string
	VeryfiClientID         string
	VeryfiAPIKey           string
	DeliveryProofBlueprint string
	HTTPBatchLimit         int
	VeryfiTimeout          time.Duration
	OutputQueueURL         string
	Port                   string
}

func ConfigFromEnv() (Config, error) {
	cfg := Config{
		VeryfiBaseURL:          strings.TrimRight(strings.TrimSpace(os.Getenv("VERYFI_BASE_URL")), "/"),
		VeryfiClientID:         strings.TrimSpace(os.Getenv("VERYFI_CLIENT_ID")),
		VeryfiAPIKey:           strings.TrimSpace(os.Getenv("VERYFI_API_KEY")),
		DeliveryProofBlueprint: strings.TrimSpace(os.Getenv("VERYFI_DELIVERY_PROOF_BLUEPRINT")),
		OutputQueueURL:         strings.TrimSpace(os.Getenv("OUTPUT_QUEUE_URL")),
		Port:                   strings.TrimSpace(os.Getenv("PORT")),
		HTTPBatchLimit:         defaultHTTPBatchLimit,
		VeryfiTimeout:          defaultVeryfiTimeout,
	}
	if cfg.VeryfiBaseURL == "" {
		cfg.VeryfiBaseURL = defaultVeryfiBaseURL
	}
	if cfg.Port == "" {
		cfg.Port = "8080"
	}
	if cfg.VeryfiClientID == "" {
		return Config{}, fmt.Errorf("VERYFI_CLIENT_ID is required")
	}
	if cfg.VeryfiAPIKey == "" {
		return Config{}, fmt.Errorf("VERYFI_API_KEY is required")
	}
	u, err := url.Parse(cfg.VeryfiBaseURL)
	if err != nil || u.Host == "" || (u.Scheme != "http" && u.Scheme != "https") || u.User != nil || u.RawQuery != "" || u.Fragment != "" {
		return Config{}, fmt.Errorf("VERYFI_BASE_URL must be an HTTP(S) origin")
	}
	if u.Path != "" && u.Path != "/" {
		return Config{}, fmt.Errorf("VERYFI_BASE_URL must not contain a path")
	}
	if value := strings.TrimSpace(os.Getenv("HTTP_BATCH_LIMIT")); value != "" {
		limit, err := strconv.Atoi(value)
		if err != nil || limit < 1 || limit > 100 {
			return Config{}, fmt.Errorf("HTTP_BATCH_LIMIT must be between 1 and 100")
		}
		cfg.HTTPBatchLimit = limit
	}
	if value := strings.TrimSpace(os.Getenv("VERYFI_TIMEOUT")); value != "" {
		timeout, err := time.ParseDuration(value)
		if err != nil || timeout < time.Second || timeout > 5*time.Minute {
			return Config{}, fmt.Errorf("VERYFI_TIMEOUT must be between 1s and 5m")
		}
		cfg.VeryfiTimeout = timeout
	}
	port, err := strconv.ParseUint(cfg.Port, 10, 16)
	if err != nil || port == 0 {
		return Config{}, fmt.Errorf("PORT must be a valid nonzero port")
	}
	return cfg, nil
}
