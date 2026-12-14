# OCR runtime dependency options

Research date: 2026-12-14. Scope: current Go, TypeScript, and Python implementations in this repository. Primary sources only (official SDK source, AWS documentation, package documentation).

## Bottom line

No runtime dependency is a clear must-adopt across all three implementations. The current minimal stacks already use the correct core libraries:

- Go: standard library HTTP/JSON, `aws-lambda-go`, AWS SDK Go v2 SQS
- TypeScript: Node `fetch`, `@aws-sdk/client-sqs`, `lossless-json`
- Python: standard library HTTP/JSON, `boto3`

Two low-risk improvements are worth adopting. Everything else is either optional with a real tradeoff or should be avoided because it would lose required behavior: Bearer auth, `/documents` `Idempotency-Key`, exact numeric text, caller cancellation, endpoint-specific error classification, or publish-then-acknowledge SQS semantics.

## Recommended

### 1. Go: golangci-lint (development only)

Adopt behind the existing `make check` gate with a small explicit linter set (`govet`, `staticcheck`, `errcheck`, `errorlint`, `bodyclose`, `gosec`, `unused`). It catches classes the current `go vet` + Staticcheck gate does not: unchecked errors, unclosed HTTP response bodies, security patterns, and incorrect error wrapping/comparison. Runtime impact: none. Sources: [golangci-lint configuration](https://golangci-lint.run/docs/configuration/file/), [migration guide](https://golangci-lint.run/docs/product/migration-guide/).

### 2. Python: boto3-stubs[sqs] (development only)

Adopt to remove the `ignore_missing_imports` override for `boto3` and get a typed SQS client in strict mypy. Keep it in the `dev` dependency group under `TYPE_CHECKING` usage; pin it to the resolved `boto3` version. Runtime impact: none. Source: [boto3-stubs documentation](https://youtype.github.io/boto3_stubs_docs/).

## Optional, only if the runtime becomes primary

### TypeScript: AWS Lambda Powertools (Logger, Metrics, Batch)

- Logger adds Lambda context fields (function name/version, request ID, cold start) and correlation-path extraction that the custom JSON logger does not.
- Metrics aggregates values and flushes once per invocation instead of one EMF document per extraction, reducing log ingestion for 10-item SQS batches.
- Batch `processPartialResponse` moves partial-failure assembly into the library, but the record handler must still encode our publish-then-acknowledge semantics via exceptions, and `throwOnFullBatchFailure: false` must be set or a fully failed batch becomes a Lambda function error (with concurrency scale-down effects documented by AWS).
- Costs: additional bundle size and a second logging/metrics configuration surface (namespace, service dimension) that must be pinned to keep the current `OCRPlumber` metric names.
- Sources: [Powertools TypeScript batch docs](https://docs.aws.amazon.com/powertools/typescript/latest/features/batch/), [AWS Lambda partial batch guidance](https://docs.aws.amazon.com/lambda/latest/dg/invocation-events.html).

### Python: AWS Lambda Powertools (Logger, Metrics, Batch)

Same benefits and caveats as TypeScript: Lambda context enrichment, aggregated EMF flush via `log_metrics`, and `process_partial_response` for partial failures. Costs: a larger deployment artifact (Powertools plus its Pydantic dependency) and decorator/global-state conventions that differ from the current explicit `Observability` object. Sources: [Powertools Python metrics](https://docs.aws.amazon.com/powertools/python/2.28.1/api/metrics/metrics.html), [Powertools Python batch docs](https://docs.powertools.aws.dev/lambda/python/latest/utilities/batch/).

### Python: httpx

The strongest transport upgrade candidate. It offers per-phase timeouts (connect/read/write/pool), connection pooling/reuse across warm Lambda invocations, a thread-safe shared client, and `MockTransport` testing. It does not provide true cancellation of an in-flight blocking call; closing a client/response from another thread can race, so our current watcher-close approach would still be needed in some form. Migration is moderate (transport protocol, error taxonomy, packaging). Worth trialing only if Python becomes the primary runtime. Source: [HTTPX timeouts/pooling docs](https://www.python-httpx.org/advanced/timeouts/).

### Python: msgspec

Could replace the custom JSON encoder/decoder and parts of provider-response decoding. JSON decoding into `Decimal` is lossless (parsed from the serialized bytes), and `decimal_format="number"` encodes decimals as JSON numbers. Caveats: native extension wheel must be staged for the Lambda ARM64/Linux target, and struct decoding must be configured to ignore unknown provider fields and preserve our strict decimal/id rules. Trial only; performance is not a bottleneck here. Source: [msgspec supported types](https://msgspec.dev/supported-types#decimal).

## Avoid

### Official Veryfi SDKs (all three languages)

None of the inspected official SDKs can replace the current thin clients without losing required behavior:

- **Python** (`veryfi`): legacy `apikey username:key` authorization only, no per-request header support, so `Idempotency-Key` cannot be sent; returns untyped dicts; no caller cancellation. Source: [client_base.py](https://raw.githubusercontent.com/veryfi/veryfi-python/master/veryfi/client_base.py).
- **Node** (`@veryfi/veryfi-sdk` 1.5.0): `engines.node >=26.12.1` conflicts with the Node 22 Lambda target; legacy apikey auth only; internal timeout controller cannot compose with the caller signal; parses with `response.json()` (losing exact numeric text) and throws generic errors containing the response body. Sources: [package.json](https://raw.githubusercontent.com/veryfi/veryfi-nodejs/main/package.json), [request.js](https://raw.githubusercontent.com/veryfi/veryfi-nodejs/main/lib/client/request.js), [getHeaders.js](https://raw.githubusercontent.com/veryfi/veryfi-nodejs/main/lib/client/getHeaders.js).
- **Go** (`veryfi-go` v2): Bearer auto-detection exists, but methods take no `context.Context`, there is no `Idempotency-Key` option, money fields are `float64` (losing exact decimal text such as `3.50`), a Resty retry layer can silently re-upload (dangerous for non-idempotent AnyDocs), and every request is HMAC-signed with a seconds-based timestamp. Sources: [client.go](https://raw.githubusercontent.com/veryfi/veryfi-go/master/veryfi/client.go), [scheme/document.go](https://raw.githubusercontent.com/veryfi/veryfi-go/master/veryfi/scheme/document.go).

### Powertools for Go

There is no official AWS Powertools for Go distribution; inspected Go ports are community projects (for example requiring Go 1.27). Do not adopt for production based on the current custom `slog` + EMF implementation. Source: [Powertools Lambda Go (community)](https://pkg.go.dev/github.com/alessandrolattao/powertools-lambda-go@v0.1.0).

### Frameworks and validators

- **Go**: `chi`/`gin`, Resty, `go-playground/validator`, `shopspring/decimal` — one route on stdlib `ServeMux` (with context cancellation) is simpler; `json.Number` already preserves exact numeric text.
- **TypeScript**: Hono/Fastify and Zod/Valibot — one endpoint, and validation must remain case-insensitive for request keys, strict about unknown fields, and produce our exact error codes; a schema library would need transforms that recreate the current logic.
- **Python**: FastAPI/Uvicorn/Mangum and Pydantic as the validation layer — larger deployment and coercion surface; Pydantic `Decimal` handling normalizes forms such as `1.2300e+2`. `structlog` adds configuration without changing output.

### Tracing (all runtimes)

Powertools Tracer / OpenTelemetry X-Ray instrumentation is not recommended now: it adds sampling/configuration surface and per-invocation overhead, and response auto-capture must be disabled for batch handlers. Revisit only if distributed tracing becomes a stated requirement.

## Development-only notes

- Go: golangci-lint (recommended above); current Staticcheck gate remains useful for the checks golangci-lint does not enable by default.
- TypeScript: oxlint type-aware mode already covers the role of `@typescript-eslint`; Node 22's built-in test coverage (`--experimental-test-coverage`) is preferable to adding c8 if a coverage gate is wanted.
- Python: `boto3-stubs[sqs]` (recommended above); `coverage.py`/`pytest-cov` only if a coverage threshold is desired.
