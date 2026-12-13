export const DEFAULT_VERYFI_BASE_URL = "https://api.veryfi.com";
export const DEFAULT_HTTP_BATCH_LIMIT = 10;
export const DEFAULT_VERYFI_TIMEOUT_MS = 60_000;

export interface Config {
  veryfiBaseURL: string;
  veryfiClientID: string;
  veryfiAPIKey: string;
  deliveryProofBlueprint: string;
  httpBatchLimit: number;
  veryfiTimeoutMs: number;
  outputQueueURL: string;
  port: string;
}

export type Environment = Record<string, string | undefined>;

export function configFromEnv(env: Environment = process.env): Config {
  const config: Config = {
    veryfiBaseURL: (env.VERYFI_BASE_URL ?? "").trim().replace(/\/+$/u, "") || DEFAULT_VERYFI_BASE_URL,
    veryfiClientID: (env.VERYFI_CLIENT_ID ?? "").trim(),
    veryfiAPIKey: (env.VERYFI_API_KEY ?? "").trim(),
    deliveryProofBlueprint: (env.VERYFI_DELIVERY_PROOF_BLUEPRINT ?? "").trim(),
    outputQueueURL: (env.OUTPUT_QUEUE_URL ?? "").trim(),
    port: (env.PORT ?? "").trim() || "8080",
    httpBatchLimit: DEFAULT_HTTP_BATCH_LIMIT,
    veryfiTimeoutMs: DEFAULT_VERYFI_TIMEOUT_MS,
  };

  if (config.veryfiClientID === "") {
    throw new Error("VERYFI_CLIENT_ID is required");
  }
  if (config.veryfiAPIKey === "") {
    throw new Error("VERYFI_API_KEY is required");
  }
  let baseURL: URL;
  try {
    baseURL = new URL(config.veryfiBaseURL);
  } catch {
    throw new Error("VERYFI_BASE_URL must be an HTTP(S) origin");
  }
  if (
    baseURL.host === "" ||
    (baseURL.protocol !== "http:" && baseURL.protocol !== "https:") ||
    baseURL.username !== "" ||
    baseURL.password !== "" ||
    config.veryfiBaseURL.includes("?") ||
    config.veryfiBaseURL.includes("#") ||
    baseURL.search !== "" ||
    baseURL.hash !== ""
  ) {
    throw new Error("VERYFI_BASE_URL must be an HTTP(S) origin");
  }
  if (baseURL.pathname !== "" && baseURL.pathname !== "/") {
    throw new Error("VERYFI_BASE_URL must not contain a path");
  }
  const schemeSeparator = config.veryfiBaseURL.indexOf("://");
  const remainder = schemeSeparator < 0 ? "" : config.veryfiBaseURL.slice(schemeSeparator + 3);
  const suffixStart = remainder.search(/[/?#]/u);
  const suffix = suffixStart < 0 ? "" : remainder.slice(suffixStart);
  const rawPath = suffix.startsWith("/") ? suffix.split(/[?#]/u, 1)[0] : "";
  if (
    (rawPath !== "" && rawPath !== "/") ||
    /\p{Cc}/u.test(config.veryfiBaseURL) ||
    config.veryfiBaseURL.includes(" ") ||
    /%(?![0-9A-Fa-f]{2})/u.test(config.veryfiBaseURL)
  ) {
    throw new Error("VERYFI_BASE_URL must not contain a path");
  }
  const batchLimit = (env.HTTP_BATCH_LIMIT ?? "").trim();
  if (batchLimit !== "") {
    if (!/^[+-]?[0-9]+$/u.test(batchLimit)) {
      throw new Error("HTTP_BATCH_LIMIT must be between 1 and 100");
    }
    const parsed = Number(batchLimit);
    if (!Number.isSafeInteger(parsed) || parsed < 1 || parsed > 100) {
      throw new Error("HTTP_BATCH_LIMIT must be between 1 and 100");
    }
    config.httpBatchLimit = parsed;
  }
  const timeout = (env.VERYFI_TIMEOUT ?? "").trim();
  if (timeout !== "") {
    const parsed = parseGoDurationMs(timeout);
    if (parsed === null || parsed < 1_000 || parsed > 300_000) {
      throw new Error("VERYFI_TIMEOUT must be between 1s and 5m");
    }
    config.veryfiTimeoutMs = parsed;
  }
  if (!/^\+?[0-9]+$/u.test(config.port)) {
    throw new Error("PORT must be a valid nonzero port");
  }
  const port = Number(config.port);
  if (!Number.isSafeInteger(port) || port < 1 || port > 65_535) {
    throw new Error("PORT must be a valid nonzero port");
  }
  return config;
}

export function parseGoDurationMs(value: string): number | null {
  if (value === "0" || value === "+0" || value === "-0") {
    return 0;
  }
  const sign = value.startsWith("-") ? -1 : 1;
  const input = value.startsWith("-") || value.startsWith("+") ? value.slice(1) : value;
  if (input === "") {
    return null;
  }
  const pattern = /([0-9]+(?:\.[0-9]*)?|\.[0-9]+)(ns|us|µs|μs|ms|s|m|h)/gu;
  let position = 0;
  let total = 0;
  for (const match of input.matchAll(pattern)) {
    if (match.index !== position) {
      return null;
    }
    const amount = Number(match[1]);
    const unit = match[2];
    const multiplier =
      unit === "h"
        ? 3_600_000
        : unit === "m"
          ? 60_000
          : unit === "s"
            ? 1_000
            : unit === "ms"
              ? 1
              : unit === "us" || unit === "µs" || unit === "μs"
                ? 0.001
                : 0.000001;
    total += amount * multiplier;
    position += match[0].length;
  }
  if (position !== input.length || position === 0 || !Number.isFinite(total)) {
    return null;
  }
  return sign * total;
}
