# TypeScript deployment

This directory contains the Node.js 22 implementation of the OCR extraction application. It provides the same HTTP/SQS behavior, response templates, failure handling, and AWS resources as the Go implementation.

See the [shared operational guide](../README.md) for request examples, output fields, retry behavior, DLQ rework, IAM permissions, and the production checklist.

## Prerequisites

- Node.js 22 or newer
- pnpm
- AWS SAM CLI
- AWS credentials for the target account and region
- Veryfi Client ID and Bearer API key
- Veryfi AnyDocs Blueprint if `delivery_proof_v1` will be used

## Deploy

Run from this directory:

```sh
export AWS_PROFILE="your-profile"
export AWS_REGION="your-region"

export VERYFI_CLIENT_ID="your-client-id"
export VERYFI_API_KEY="your-bearer-api-key"
export VERYFI_DELIVERY_PROOF_BLUEPRINT="your-blueprint-name"

sam build

sam deploy --guided \
  --parameter-overrides \
  VeryfiClientId="$VERYFI_CLIENT_ID" \
  VeryfiApiKey="$VERYFI_API_KEY" \
  DeliveryProofBlueprint="$VERYFI_DELIVERY_PROOF_BLUEPRINT"
```

If delivery proof is not needed, set the Blueprint value to an empty string.

For later deployments:

```sh
sam build
sam deploy
```

The template uses `nodejs22.x` on ARM64 and creates the same resources and outputs as the Go deployment: `HttpUrl`, `InputQueueUrl`, `OutputQueueUrl`, and `InputDLQUrl`.

Optional environment settings are in `template.yaml`:

| Variable | Default | Where to change |
|---|---|---|
| `HTTP_BATCH_LIMIT` | `10` | `HttpFunction.Environment.Variables` |
| `VERYFI_TIMEOUT` | `60s` | Both functions' `Environment.Variables` |
| `VERYFI_BASE_URL` | `https://api.veryfi.com` | Both functions' `Environment.Variables` |
| `OUTPUT_QUEUE_URL` | Set automatically by SAM | Managed by SAM; do not override |

Redeploy after changing these values. Keep `OUTPUT_QUEUE_URL` managed by SAM.

SAM may save deployment parameters in `samconfig.toml`. Do not commit that file or any file containing the Veryfi API key.

## Logs and metrics

The Lambdas and standalone server emit structured JSON logs. Extraction entries include `request_id`, `template`, `status`, `transport`, `duration_ms`, and `error_code` when applicable. SQS entries also include `message_id`. Document URLs, file contents, provider responses, and credentials are not logged.

CloudWatch Embedded Metric Format is emitted to stdout in the `OCRPlumber` namespace:

| Metric | Unit | Meaning |
|---|---|---|
| `Extractions` | Count | Completed extraction and validation results |
| `ExtractionSuccesses` | Count | Successful extractions |
| `ExtractionFailures` | Count | Failed extraction or validation results |
| `ExtractionLatency` | Milliseconds | Extraction duration |
| `SQSRetries` | Count | Messages returned for another SQS attempt |
| `SQSResultPublishFailures` | Count | Results that could not be published |

`Template` is the only metric dimension. Request and message IDs remain in logs, avoiding high-cardinality CloudWatch metrics.

Recommended alerts:

- `SQSResultPublishFailures` greater than zero
- Sustained `ExtractionFailures` increases
- Sustained `SQSRetries` increases
- Increased `ExtractionLatency` average or maximum

Example Logs Insights query for failed extractions:

```text
fields @timestamp, request_id, template, error_code, transport, duration_ms
| filter message = "OCR extraction failed"
| sort @timestamp desc
| limit 100
```
