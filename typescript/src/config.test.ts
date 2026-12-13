import assert from "node:assert/strict";
import { test } from "node:test";
import {
  DEFAULT_HTTP_BATCH_LIMIT,
  DEFAULT_VERYFI_BASE_URL,
  DEFAULT_VERYFI_TIMEOUT_MS,
  configFromEnv,
  parseGoDurationMs,
  type Environment,
} from "./config.js";

function environment(): Environment {
  return {
    VERYFI_CLIENT_ID: "client",
    VERYFI_API_KEY: "key",
    VERYFI_BASE_URL: "",
    VERYFI_DELIVERY_PROOF_BLUEPRINT: "",
    HTTP_BATCH_LIMIT: "",
    VERYFI_TIMEOUT: "",
    OUTPUT_QUEUE_URL: "",
    PORT: "",
  };
}

test("config defaults", () => {
  const config = configFromEnv(environment());
  assert.equal(config.veryfiBaseURL, DEFAULT_VERYFI_BASE_URL);
  assert.equal(config.httpBatchLimit, DEFAULT_HTTP_BATCH_LIMIT);
  assert.equal(config.veryfiTimeoutMs, DEFAULT_VERYFI_TIMEOUT_MS);
  assert.equal(config.port, "8080");
});

test("config overrides", () => {
  const env = environment();
  env.VERYFI_BASE_URL = "https://example.com/";
  env.HTTP_BATCH_LIMIT = "25";
  env.VERYFI_TIMEOUT = "15s";
  env.PORT = "9000";
  env.VERYFI_DELIVERY_PROOF_BLUEPRINT = " proof ";
  const config = configFromEnv(env);
  assert.equal(config.veryfiBaseURL, "https://example.com");
  assert.equal(config.httpBatchLimit, 25);
  assert.equal(config.veryfiTimeoutMs, 15_000);
  assert.equal(config.port, "9000");
  assert.equal(config.deliveryProofBlueprint, "proof");
});

const invalid = [
  ["client id", "VERYFI_CLIENT_ID", ""],
  ["api key", "VERYFI_API_KEY", ""],
  ["base URL scheme", "VERYFI_BASE_URL", "file:///tmp/veryfi"],
  ["base URL credentials", "VERYFI_BASE_URL", "https://user:pass@example.com"],
  ["base URL path", "VERYFI_BASE_URL", "https://example.com/api"],
  ["base URL normalized path", "VERYFI_BASE_URL", "https://example.com/./"],
  ["base URL query", "VERYFI_BASE_URL", "https://example.com?x=1"],
  ["base URL empty query", "VERYFI_BASE_URL", "https://example.com?"],
  ["base URL empty fragment", "VERYFI_BASE_URL", "https://example.com#"],
  ["batch syntax", "HTTP_BATCH_LIMIT", "many"],
  ["batch zero", "HTTP_BATCH_LIMIT", "0"],
  ["batch maximum", "HTTP_BATCH_LIMIT", "101"],
  ["timeout syntax", "VERYFI_TIMEOUT", "soon"],
  ["timeout zero", "VERYFI_TIMEOUT", "0s"],
  ["timeout maximum", "VERYFI_TIMEOUT", "6m"],
  ["port syntax", "PORT", "http"],
  ["port zero", "PORT", "000"],
  ["port maximum", "PORT", "65536"],
] as const;

for (const [name, key, value] of invalid) {
  test(`config rejects ${name}`, () => {
    const env = environment();
    env[key] = value;
    assert.throws(() => configFromEnv(env));
  });
}

test("config accepts compound Go durations and boundaries", () => {
  assert.equal(parseGoDurationMs("1m30s"), 90_000);
  assert.equal(parseGoDurationMs("1.5s"), 1_500);
  assert.equal(parseGoDurationMs("500ms"), 500);
  const minimum = environment();
  minimum.VERYFI_TIMEOUT = "1s";
  minimum.HTTP_BATCH_LIMIT = "1";
  minimum.PORT = "1";
  assert.equal(configFromEnv(minimum).veryfiTimeoutMs, 1_000);
  const maximum = environment();
  maximum.VERYFI_TIMEOUT = "5m";
  maximum.HTTP_BATCH_LIMIT = "100";
  maximum.PORT = "65535";
  assert.equal(configFromEnv(maximum).veryfiTimeoutMs, 300_000);
});
