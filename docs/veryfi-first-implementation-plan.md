# Veryfi-first OCR implementation plan

## Purpose

Build a small OCR extraction application for receipts, invoices, and delivery-proof documents. Veryfi is the only provider in the first implementation. HTTP and SQS share the same extraction code, and every document can select a predefined response template.

The implementation must remain simple: no unnecessary layering, no generic provider framework, no database unless a demonstrated requirement appears, and minimal external dependencies.

Related research: [Veryfi and Tabscanner structured extraction](./veryfi-tabscanner-structured-extraction.md).

## 1. Implementation shape

One codebase with these code units:

```text
HTTP handler
SQS handler
Shared extraction function
Veryfi HTTP client
Template definitions and mappers
AWS configuration
```

Use direct Veryfi HTTP calls rather than adding a provider framework. Direct HTTP also allows the `/documents` `Idempotency-Key` header to be set correctly.

Initial dependencies:

- Existing or standard-library HTTP client
- AWS SDK for SQS
- Existing test tooling

Explicitly excluded from the first implementation:

- Database and job-status endpoints
- Canonical intermediate document model
- Provider registry or routing engine
- Dynamic response-schema registry
- General workflow or retry framework
- Tabscanner integration and automatic provider fallback
- Veryfi webhook processing
- LocalStack or other integration infrastructure unless testing demonstrates a need

## 2. Input contract

### HTTP endpoint

`POST /v1/extractions`

Accept an array so one request can contain a batch:

```json
[
  {
    "request_id": "receipt-001",
    "file_url": "https://example.com/receipt.jpg",
    "template": "receipt_v1"
  },
  {
    "request_id": "receipt-002",
    "file_data": "<base64>",
    "file_name": "receipt.jpg",
    "template": "receipt_v1"
  }
]
```

Each item contains:

| Field | Requirement |
|---|---|
| `request_id` | Required; unique per document and extraction request |
| `template` | Required; must be allowlisted |
| `file_url` | Required when `file_data` is absent |
| `file_data` | Base64 image/document; alternative to `file_url` |
| `file_name` | Required with `file_data` |

Validation rules:

- Require exactly one of `file_url` or `file_data`.
- Reject unknown templates before calling Veryfi.
- Reject an empty batch.
- Enforce a configurable batch-size limit.
- Enforce input-size limits appropriate to the deployment.
- Reuse `request_id` only when retrying identical document content and options.
- Use a new `request_id` when correcting or changing the input.

SQS messages support `file_url` only, avoiding oversized queue messages. Receipt and invoice templates use SQS. AnyDocs templates are HTTP-only in the first release: an AnyDocs upload has no documented idempotency guarantee, so requeueing after a successful extraction followed by a failed result publication could duplicate processing.

## 3. Template definitions

Start with these templates:

| Template | Veryfi route | Implementation |
|---|---|---|
| `receipt_v1` | `/api/v8/partner/documents` | Typed receipt mapper |
| `invoice_v1` | `/api/v8/partner/documents` | Typed invoice mapper |
| `delivery_proof_v1` | `/api/v8/partner/any-documents` | Configured Blueprint and typed mapper |

Implement `receipt_v1` first. Add `invoice_v1` after receipt processing works end to end. Add delivery-proof extraction after its required fields and Veryfi Blueprint are confirmed.

Each template definition contains only:

- Public template name
- Veryfi operation
- Optional `blueprint_name`
- Mapping function

A static map or switch is sufficient. `template_response_1` can be added as another allowlisted name when its fields are defined.

Do not accept arbitrary Blueprint names or response schemas from callers. Adding a template requires one output type, one mapper, one allowlist entry, and optional Veryfi Blueprint configuration.

## 4. Shared extraction function

The shared function handles one item:

```text
Validate item
→ Find template
→ Call the appropriate Veryfi endpoint
→ Decode the Veryfi response
→ Map directly into the template’s output type
→ Return success or classified failure
```

Both HTTP and SQS handlers call this function.

Keep provider responses inside the Veryfi client and mapper. Do not expose raw provider responses as the normal public response.

Start with Veryfi `confidence_details=false`. Add the alternate detailed-response parser only if confidence data becomes a requirement.

## 5. Veryfi client

Implement two concrete operations:

```text
ProcessDocument
ProcessAnyDocument
```

### ProcessDocument

Used for receipts and invoices:

- Submit `file_url` or validated base64 `file_data`.
- Send `request_id` as both `Idempotency-Key` and `external_id`.
- Apply a configured request timeout.
- Decode the normal document response into the internal provider model and discard the raw response after mapping.

### ProcessAnyDocument

Used for delivery-proof and custom templates:

- Submit the configured `blueprint_name`.
- Submit the document.
- Apply a configured timeout.
- Decode the AnyDocs response into the internal provider model and discard the raw response after mapping.

Do not automatically retry an ambiguous AnyDocs upload. Return a `provider_outcome_unknown` failure for manual reconciliation and rework.

### Error classification

| Condition | Classification |
|---|---|
| Invalid local input or unknown template | Permanent |
| Veryfi 400 or unsupported document | Permanent |
| Veryfi 401/403 | Configuration failure; alert |
| Network timeout before a known outcome | Retryable for `/documents` with the same key |
| Veryfi `/documents` 429 | Retryable through normal SQS redelivery |
| Veryfi `/documents` 499/500/503 | Retryable through normal SQS redelivery |
| `/documents` empty, malformed, or truncated success JSON | Retryable through normal SQS redelivery |
| AnyDocs transport failure, 499, 5xx, or unreadable success JSON | `provider_outcome_unknown`; manual reconciliation |
| Response field type or mapping failure | Permanent until code or template is fixed |

Do not add a general retry library or visibility-changing mechanism. Keep retry decisions in the SQS handler and use normal SQS redelivery. `retry-after` and exponential-backoff behavior are not claimed by this release.

## 6. HTTP batch behavior

Process each item independently. Start sequentially. Add bounded concurrency only if measurements show that it is needed.

Return results in input order:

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
      "total": "21.65",
      "lineItems": []
    }
  },
  {
    "request_id": "receipt-002",
    "status": "failed",
    "template": "receipt_v1",
    "error": {
      "code": "veryfi_timeout",
      "message": "Document extraction timed out",
      "retryable": true
    }
  }
]
```

HTTP behavior:

- Return HTTP 400 for malformed JSON, an empty batch, or a batch over the configured limit.
- Return HTTP 200 for a valid batch with individual failures.
- Do not fail the entire valid batch merely because one document fails.
- Include enough error information to decide whether rework is possible.
- Do not return stack traces, credentials, or raw provider errors.

HTTP rework consists of resubmitting only failed items.

## 7. SQS input and output

Use:

- Input queue
- Output queue
- Input dead-letter queue

Each SQS input message contains one extraction item, not an array. If asynchronous HTTP batch submission is added later, split its array into separate messages.

### Lambda batch processing

Enable `ReportBatchItemFailures`.

For every message:

1. Decode the item.
2. Process it without aborting the rest of the batch.
3. Publish either a success or permanent-failure result.
4. Add only retryable message IDs to `batchItemFailures`.

| Outcome | SQS acknowledgement |
|---|---|
| Success published | Acknowledge |
| Permanent failure published | Acknowledge |
| Retryable Veryfi or network failure | Return in `batchItemFailures` |
| `/documents` success/failure result cannot be published | Return in `batchItemFailures`; the same idempotency key prevents a duplicate document |
| AnyDocs template received through SQS | Publish an unsupported-transport failure and acknowledge before any upload |
| Malformed message | Publish failure if possible, then acknowledge |

Example partial-batch response:

```json
{
  "batchItemFailures": [
    {
      "itemIdentifier": "failed-sqs-message-id"
    }
  ]
}
```

Use the original `request_id` on every attempt so `/documents` retries retain the same Veryfi idempotency key.

Configure:

- A small initial SQS batch size
- `maxReceiveCount`
- DLQ redrive
- Visibility timeout sufficient for the full batch
- Reserved concurrency or provider rate limiting only if testing demonstrates a need

Output remains at-least-once. Downstream consumers must deduplicate using `request_id`.

## 8. Failure rework

### Caller rework

For a failed HTTP item:

1. Inspect `error.code` and `retryable`.
2. Retry an identical transient failure with the same `request_id`.
3. Correct invalid input and submit it with a new `request_id`.
4. Do not automatically retry `provider_outcome_unknown`.

### Operational rework

For messages in the DLQ:

1. Inspect logs by `request_id`.
2. Fix credentials, template mapping, provider availability, or queue configuration.
3. Redrive unchanged messages to the input queue.
4. Create a new message and `request_id` if the document or template must change.

Published permanent and mapping failures are acknowledged, so they do not appear in the input DLQ. Rework those from their published failure results. The DLQ contains messages that exhausted transient or operational retries, or whose result could not be published.

No separate rework database or administrative interface is required.

## 9. Test plan

### Template mapping tests

For each template, cover:

- Official or sanitized successful response fixture
- Missing optional fields
- Null totals and dates
- Empty and populated line items
- Unknown additive provider fields
- Invalid expected field types
- AnyDocs response for the exact Blueprint version

Assert that output contains only the selected template structure.

### HTTP batching tests

Test:

- Mixed URL and base64 inputs
- Empty and oversized batches
- Unknown template in one item
- Mixed success, permanent failure, and transient failure
- Results retain input order
- One failure does not prevent other items from processing

### SQS batching tests

Test:

- Successful messages are omitted from `batchItemFailures`.
- Permanent failures are published and acknowledged.
- Transient failures alone are returned for retry.
- Output-publish failure causes the original message to retry.
- One malformed message does not abort the batch.
- Repeated delivery preserves `request_id`.

These can be handler tests with fakes. LocalStack is not necessary initially.

### Veryfi smoke tests

Using the real tenant:

- Process representative receipts and invoices.
- Verify actual enabled fields against the mappers.
- Repeat the same `/documents` request ID and confirm idempotent behavior.
- Validate the delivery-proof Blueprint independently.
- Test unsupported files and provider timeouts where practical.

## 10. Deployment and observability

Use one application artifact with thin HTTP and SQS entry points. Lambda is a reasonable initial target because partial SQS batch responses are built in, but the extraction code remains ordinary application code.

A buffered Lambda Function URL has a 6 MiB request-payload limit. Use `file_url` for larger documents on Lambda; the standalone server's 20 MiB decoded-document limit does not override the AWS transport limit.

Configure through environment variables:

- Veryfi credentials
- Request timeouts
- HTTP batch limit
- Input/output queue URLs
- AnyDocs Blueprint names

Configure SQS batching and redrive through infrastructure configuration.

Log only:

- `request_id`
- Template
- Outcome or error category
- Veryfi document ID when available
- Latency
- SQS message ID

Do not log base64 documents, extracted contents, authorization headers, or signed URLs.

## 11. Delivery sequence

1. Define the exact `receipt_v1` output fields.
2. Implement input validation and the shared extraction function.
3. Implement Veryfi `/documents` calls and `receipt_v1` mapping.
4. Add synchronous HTTP array processing.
5. Add SQS input/output and partial batch failure handling.
6. Configure the DLQ and rehearse redrive.
7. Add unit tests and real Veryfi receipt smoke tests.
8. Add `invoice_v1` and its fixtures.
9. Define and configure the delivery-proof Blueprint.
10. Add `delivery_proof_v1` and manual-reconciliation handling for ambiguous AnyDocs outcomes.
11. Increase batch size or add bounded concurrency only after measuring latency and provider limits.

## 12. Completion criteria

The first release is complete when:

- HTTP arrays return independent results in input order.
- SQS batches retry only messages requiring another attempt.
- Permanent failures are published rather than endlessly retried.
- Result-publish failures cause the original SQS message to be retried.
- Failed messages reach the DLQ and can be redriven.
- `/documents` retries reuse the Veryfi idempotency key.
- Ambiguous AnyDocs uploads are not blindly retried.
- Each allowlisted template produces its own tested structure.
- Representative documents have been validated against the real Veryfi tenant.
- No database or unused multi-provider abstraction is present.
