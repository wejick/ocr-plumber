package ocr

import (
	"testing"
	"time"
)

func setConfigEnvironment(t *testing.T) {
	t.Helper()
	t.Setenv("VERYFI_CLIENT_ID", "client")
	t.Setenv("VERYFI_API_KEY", "key")
	t.Setenv("VERYFI_BASE_URL", "")
	t.Setenv("VERYFI_DELIVERY_PROOF_BLUEPRINT", "")
	t.Setenv("HTTP_BATCH_LIMIT", "")
	t.Setenv("VERYFI_TIMEOUT", "")
	t.Setenv("OUTPUT_QUEUE_URL", "")
	t.Setenv("PORT", "")
}

func TestConfigFromEnvDefaults(t *testing.T) {
	setConfigEnvironment(t)
	cfg, err := ConfigFromEnv()
	if err != nil {
		t.Fatal(err)
	}
	if cfg.VeryfiBaseURL != defaultVeryfiBaseURL || cfg.HTTPBatchLimit != 10 || cfg.VeryfiTimeout != time.Minute || cfg.Port != "8080" {
		t.Fatalf("unexpected defaults: %+v", cfg)
	}
}

func TestConfigFromEnvOverrides(t *testing.T) {
	setConfigEnvironment(t)
	t.Setenv("VERYFI_BASE_URL", "https://example.com/")
	t.Setenv("HTTP_BATCH_LIMIT", "25")
	t.Setenv("VERYFI_TIMEOUT", "15s")
	t.Setenv("PORT", "9000")
	cfg, err := ConfigFromEnv()
	if err != nil {
		t.Fatal(err)
	}
	if cfg.VeryfiBaseURL != "https://example.com" || cfg.HTTPBatchLimit != 25 || cfg.VeryfiTimeout != 15*time.Second || cfg.Port != "9000" {
		t.Fatalf("unexpected overrides: %+v", cfg)
	}
}

func TestConfigFromEnvRejectsInvalidValues(t *testing.T) {
	tests := []struct {
		name  string
		key   string
		value string
	}{
		{name: "client id", key: "VERYFI_CLIENT_ID", value: ""},
		{name: "api key", key: "VERYFI_API_KEY", value: ""},
		{name: "base URL scheme", key: "VERYFI_BASE_URL", value: "file:///tmp/veryfi"},
		{name: "base URL credentials", key: "VERYFI_BASE_URL", value: "https://user:pass@example.com"},
		{name: "base URL path", key: "VERYFI_BASE_URL", value: "https://example.com/api"},
		{name: "batch syntax", key: "HTTP_BATCH_LIMIT", value: "many"},
		{name: "batch zero", key: "HTTP_BATCH_LIMIT", value: "0"},
		{name: "batch maximum", key: "HTTP_BATCH_LIMIT", value: "101"},
		{name: "timeout syntax", key: "VERYFI_TIMEOUT", value: "soon"},
		{name: "timeout zero", key: "VERYFI_TIMEOUT", value: "0s"},
		{name: "timeout maximum", key: "VERYFI_TIMEOUT", value: "6m"},
		{name: "port syntax", key: "PORT", value: "http"},
		{name: "port zero", key: "PORT", value: "000"},
	}
	for _, tt := range tests {
		t.Run(tt.name, func(t *testing.T) {
			setConfigEnvironment(t)
			t.Setenv(tt.key, tt.value)
			if _, err := ConfigFromEnv(); err == nil {
				t.Fatal("expected an error")
			}
		})
	}
}
