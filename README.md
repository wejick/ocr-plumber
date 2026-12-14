# OCR extraction on AWS

Deploys a Veryfi-backed HTTP and SQS extraction application for receipts, invoices, and delivery-proof documents. Callers select a fixed response template for each document.

Three implementations provide the same behavior:

- Go: use this guide with [`template.yaml`](template.yaml) in the repository root.
- TypeScript: follow the [TypeScript deployment guide](typescript/README.md) with [`typescript/template.yaml`](typescript/template.yaml).
- Python: follow the [Python deployment guide](python/README.md) with [`python/template.yaml`](python/template.yaml).

## Deployed resources

The AWS SAM template creates:

- An HTTP Lambda with a Function URL protected by AWS IAM authentication
- An SQS worker Lambda with partial-batch failure handling
- An input queue, output queue, and input dead-letter queue
- A DLQ redrive policy with `maxReceiveCount: 5`

## Prerequisites

Before deploying, prepare:

- AWS SAM CLI
- The toolchain listed in your selected implementation guide
- AWS credentials with permission to deploy Lambda, SQS, IAM, and CloudFormation resources
- A Veryfi Client ID and Bearer API key
- A Veryfi AnyDocs Blueprint if `delivery_proof_v1` will be used

Configure the AWS CLI for the target account and region:

```sh
export AWS_PROFILE="your-profile"
export AWS_REGION="your-region"
```

## Configuration

These deployment parameters map to Lambda environment variables:

| Deployment parameter | Environment variable | Required | Purpose |
|---|---|---|---|
| `VeryfiClientId` | `VERYFI_CLIENT_ID` | Yes | Veryfi Client ID |
| `VeryfiApiKey` | `VERYFI_API_KEY` | Yes | Veryfi Bearer API key |
| `DeliveryProofBlueprint` | `VERYFI_DELIVERY_PROOF_BLUEPRINT` | For delivery proof | Existing AnyDocs Blueprint name |

Optional runtime settings:

| Environment variable | Default | Purpose |
|---|---|---|
| `HTTP_BATCH_LIMIT` | `10` | Maximum documents in one HTTP request |
| `VERYFI_TIMEOUT` | `60s` | Timeout for each Veryfi request |
| `VERYFI_BASE_URL` | `https://api.veryfi.com` | Veryfi environment origin; do not append `/api/v8` |
| `OUTPUT_QUEUE_URL` | Set by SAM | Result queue used by the SQS worker |

To change optional settings, edit the Lambda `Environment.Variables` sections in `template.yaml` before deploying. Do not put credentials directly in source control.

## Deploy the Go implementation

Requires Go 1.26 or newer.

Set the Veryfi deployment values:

```sh
export VERYFI_CLIENT_ID="your-client-id"
export VERYFI_API_KEY="your-bearer-api-key"
export VERYFI_DELIVERY_PROOF_BLUEPRINT="your-blueprint-name"
```

If delivery proof is not needed, set the Blueprint value to an empty string.

Build and deploy:

```sh
sam build

sam deploy --guided \
  --parameter-overrides \
  VeryfiClientId="$VERYFI_CLIENT_ID" \
  VeryfiApiKey="$VERYFI_API_KEY" \
  DeliveryProofBlueprint="$VERYFI_DELIVERY_PROOF_BLUEPRINT"
```

After the first guided deployment, subsequent deployments can use:

```sh
sam build
sam deploy
```

SAM may save deployment parameters in `samconfig.toml`. Do not commit that file or any file containing the Veryfi API key.

The stack outputs contain:

| Output | Use |
|---|---|
| `HttpUrl` | Base URL for HTTP extraction |
| `InputQueueUrl` | Queue to which extraction requests are sent |
| `OutputQueueUrl` | Queue from which extraction results are consumed |
| `InputDLQUrl` | Queue holding messages that exhausted retries |

## HTTP extraction

Send an IAM-signed `POST` request to `/v1/extractions` on `HttpUrl`. Callers need `lambda:InvokeFunctionUrl` permission. The request content type must be `application/json`.

Example body:

```json
[
  {
    "request_id": "receipt-001",
    "file_url": "https://example.com/receipt.jpg",
    "template": "receipt_v1"
  },
  {
    "request_id": "invoice-001",
    "file_url": "https://example.com/invoice.pdf",
    "template": "invoice_v1"
  }
]
```

For direct image data, replace `file_url` with:

```json
{
  "file_data": "<base64>",
  "file_name": "receipt.jpg"
}
```

Each item requires:

- A `request_id` of at most 255 header-safe bytes
- Exactly one of `file_url` or `file_data`
- `file_name` when using `file_data`
- A supported `template`

Request IDs must be unique within a batch. Reuse an ID only when retrying the identical document and options. Use a new ID after changing either.

A valid batch returns HTTP 200 with one result per item in input order. Individual failures do not cancel other items.

```json
[
  {
    "request_id": "receipt-001",
    "status": "succeeded",
    "template": "receipt_v1",
    "data": {
      "merchant": "Example Store",
      "date": "2026-12-10",
      "currency": "USD",
      "subtotal": "20.00",
      "tax": "1.65",
      "tip": null,
      "discount": "0",
      "total": "21.65",
      "lineItems": []
    }
  }
]
```

## SQS extraction

Send one JSON object per message to `InputQueueUrl`:

```sh
aws sqs send-message \
  --queue-url "<InputQueueUrl>" \
  --message-body '{
    "request_id": "receipt-001",
    "file_url": "https://example.com/receipt.jpg",
    "template": "receipt_v1"
  }'
```

SQS input restrictions:

- Use `file_url`; base64 data is not accepted.
- Use `receipt_v1` or `invoice_v1`.
- Use HTTP for `delivery_proof_v1`.

Consume results from `OutputQueueUrl`. Each result uses the same schema as an individual HTTP result. Delivery is at-least-once, so consumers must deduplicate using `request_id`.

## Response templates

| Template | Output fields |
|---|---|
| `receipt_v1` | `merchant`, `date`, `currency`, `subtotal`, `tax`, `tip`, `discount`, `total`, `lineItems` |
| `invoice_v1` | `invoiceNumber`, `purchaseOrderNumber`, `vendor`, `date`, `dueDate`, `currency`, `subtotal`, `tax`, `total`, `lineItems` |
| `delivery_proof_v1` | `deliveryDate`, `recipientName`, `signatureName`, `trackingNumber`, `deliveryStatus`, `lineItems` |

Line items contain `description`, `quantity`, `unitPrice`, `total`, and `sku`.

Missing scalar values are `null`. `lineItems` is always an array. Monetary values are decimal strings, quantities are JSON numbers, and date/time values do not acquire an assumed UTC offset.

The delivery-proof Blueprint must expose:

- `delivery_date`
- `recipient_name`
- `signature_name`
- `tracking_number`
- `delivery_status`
- Optional `line_items`

## Failures and retries

Failed results contain:

```json
{
  "request_id": "receipt-001",
  "status": "failed",
  "template": "receipt_v1",
  "error": {
    "code": "veryfi_timeout",
    "message": "Document extraction timed out",
    "retryable": true
  }
}
```

Error codes:

| Code | Operational meaning |
|---|---|
| `invalid_request` | Input or transport is invalid; correct before resubmitting |
| `unknown_template` | Requested template is not supported |
| `provider_rejected` | Veryfi rejected the document or request |
| `configuration_failure` | Credentials or deployment configuration require correction |
| `veryfi_rate_limited` | Veryfi rate limit was reached |
| `veryfi_unavailable` | Veryfi failed or returned an unusable success response |
| `veryfi_timeout` | Veryfi request exceeded the configured timeout |
| `veryfi_network` | Network or interrupted-request failure |
| `provider_outcome_unknown` | AnyDocs outcome requires reconciliation before another upload |
| `response_mapping_failed` | Provider response does not match the selected template |

SQS behavior:

| Outcome | Action |
|---|---|
| Result published successfully | Input message is acknowledged |
| Permanent extraction failure | Failure is published and acknowledged |
| Retryable extraction failure | Message is retried through SQS |
| Result publication fails | Original message is retried |
| Retry count reaches 5 | Message moves to the input DLQ |

Retry an identical HTTP failure only when `retryable` is true. Configuration failures require an operator correction first.

Published permanent failures do not enter the input DLQ. Rework them from their output results, using a new `request_id` if the document or options change.

### Redrive a DLQ message

1. Locate the message using its request ID or SQS message ID in the application logs.
2. Correct the credential, configuration, provider, or queue problem.
3. In the SQS console, open the input DLQ and start a redrive to `InputQueueUrl`.
4. Redrive only unchanged messages. Submit a new message with a new `request_id` when changing the document or template.

## Logs and metrics

All implementations emit structured JSON logs. Extraction entries include `request_id`, `template`, `status`, `transport`, `duration_ms`, and `error_code` when applicable. SQS entries also include `message_id`. Document URLs, file contents, provider responses, and credentials are not logged.

CloudWatch Embedded Metric Format is emitted to stdout in the `OCRPlumber` namespace:

| Metric | Unit | Meaning |
|---|---|---|
| `Extractions` | Count | Completed extraction and validation results |
| `ExtractionSuccesses` | Count | Successful extractions |
| `ExtractionFailures` | Count | Failed extraction or validation results |
| `ExtractionLatency` | Milliseconds | Extraction duration |
| `SQSRetries` | Count | Messages returned for another SQS attempt |
| `SQSResultPublishFailures` | Count | Results that could not be published |

`Template` is the only variable metric dimension. Request and message IDs remain in logs, avoiding high-cardinality CloudWatch metrics. The TypeScript implementation also emits a constant `service` dimension.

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

## Operational limits

- Lambda Function URLs have a 6 MiB total request-payload limit.
- A single base64 document on Lambda is practically limited to roughly 4.5 MiB; batch overhead reduces this further.
- Use `file_url` for larger documents.
- Veryfi accepts documents up to 20 MiB, subject to its format and account limits.
- The default HTTP batch limit is 10.
- SQS accepts one document URL per message.

## Before production use

Using the target Veryfi tenant:

1. Process representative receipts and invoices and confirm the enabled fields match the response templates.
2. Validate the delivery-proof Blueprint and its returned fields.
3. Confirm callers have the required Function URL IAM permission.
4. Confirm the consumer deduplicates results using `request_id`.
5. Exercise a retryable failure and verify the message reaches the DLQ after five attempts.
6. Rehearse DLQ redrive and verify the result reaches `OutputQueueUrl`.
