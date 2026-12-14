# Python deployment

This directory contains the Python 3.13 implementation of the OCR extraction application. It provides the same HTTP/SQS behavior, response templates, failure handling, observability, and AWS resources as the Go and TypeScript implementations.

See the [shared operational guide](../README.md) for request examples, output fields, retry behavior, DLQ rework, logs and metrics, IAM permissions, and the production checklist.

## Prerequisites

- Python 3.13
- uv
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

The template uses `python3.13` on ARM64 and creates the same resources and outputs as the other implementations: `HttpUrl`, `InputQueueUrl`, `OutputQueueUrl`, and `InputDLQUrl`.

Optional environment settings are in `template.yaml`:

| Variable | Default | Where to change |
|---|---|---|
| `HTTP_BATCH_LIMIT` | `10` | `HttpFunction.Environment.Variables` |
| `VERYFI_TIMEOUT` | `60s` | Both functions' `Environment.Variables` |
| `VERYFI_BASE_URL` | `https://api.veryfi.com` | Both functions' `Environment.Variables` |
| `OUTPUT_QUEUE_URL` | Set automatically by SAM | Managed by SAM; do not override |

Redeploy after changing these values. Keep `OUTPUT_QUEUE_URL` managed by SAM.

SAM may save deployment parameters in `samconfig.toml`. Do not commit that file or any file containing the Veryfi API key.
