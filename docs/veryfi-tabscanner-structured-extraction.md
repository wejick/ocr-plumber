# Veryfi and Tabscanner structured extraction

**Research date:** 2026-12-12
**Scope:** official API documentation, official help-center documentation, official SDK source, and official examples only. No third-party comparisons or blogs are used. No live paid API calls were made.

## 1. Executive findings

1. **Veryfi has two materially different extraction surfaces.** The Receipts/Invoices endpoint, `POST /api/v8/partner/documents`, returns a broad but defined `Document` (or detailed `DetailedDocument`) schema. AnyDocs, `POST /api/v8/partner/any-documents`, accepts a server-side `blueprint_name`; the selected Blueprint determines field names, types, grouping, and therefore much of the JSON output shape. These are not interchangeable behaviors. ([Veryfi document API](https://docs.veryfi.com/api/receipts-invoices/process-a-document/), [Veryfi AnyDocs API](https://docs.veryfi.com/api/anydocs/process-a-A-doc/), [Veryfi AnyDocs Blueprint semantics](https://faq.veryfi.com/en/articles/14038040-adocs-universal-document-processing-api))

2. **Tabscanner has a fixed receipt-oriented result, plus account-configured `customFields`.** Its current API has no request parameter for a response template, template ID, template name, or caller-supplied schema. Custom fields are configured by Tabscanner for an account and appear below `result.customFields`; they do not replace the standard result envelope. ([Tabscanner process schema](https://docs.tabscanner.com/openapi.yaml), [Tabscanner custom fields](https://docs.tabscanner.com/#custom-fields), [Tabscanner result schema](https://docs.tabscanner.com/schemas/result.schema.json))

3. **The execution models differ.** Veryfi document processing is synchronous by default and can be asynchronous with webhooks. AnyDocs has synchronous and dedicated `/async` endpoints. Tabscanner upload is always the first step of an asynchronous token/polling flow: `POST /api/2/process`, then `GET /api/result/{token}` until body code `202`. A service can hide Tabscanner's polling behind one synchronous application request. ([Veryfi sync/async](https://docs.veryfi.com/api/getting-started/sync-vs-async-processing/), [Veryfi AnyDocs async](https://docs.veryfi.com/api/anydocs/process-a-A-doc-asynchronously/), [Tabscanner polling](https://docs.tabscanner.com/#polling))

4. **Receipts and invoices are common ground; proof of delivery is not.** Veryfi directly supports receipts/invoices and also exposes delivery-related fields and prebuilt AnyDocs Blueprints such as `goods_received_note`, `bill_of_lading`, and `shipping_label`. The inspected sources do **not** establish a prebuilt Blueprint literally named `proof_of_delivery`; a custom AnyDocs Blueprint is the documented general-purpose route. Current Tabscanner `documentType` accepts only `receipt`, `invoice`, or `auto`, and no proof-of-delivery type is documented. ([Veryfi document fields](https://docs.veryfi.com/api/receipts-invoices/process-a-document/), [Veryfi AnyDocs request](https://docs.veryfi.com/api/anydocs/process-a-A-doc/), [Veryfi supported Blueprints](https://faq.veryfi.com/en/articles/12872117-supported-blueprints), [Tabscanner OpenAPI `ProcessRequest`](https://docs.tabscanner.com/openapi.yaml))

5. **Neither provider should be allowed to dictate our public response schema.** Veryfi's normal and confidence-detail responses have different shapes; AnyDocs responses vary by Blueprint; Tabscanner permits additive fields and account-specific custom keys. An explicit provider-to-canonical mapping is required. (**Inference/design recommendation**, based on [Veryfi confidence behavior](https://faq.veryfi.com/en/articles/5571597-confidence-score-explained), [Veryfi Blueprint output](https://faq.veryfi.com/en/articles/14038040-adocs-universal-document-processing-api), and [Tabscanner versioning/additive fields](https://docs.tabscanner.com/#versioning).)

6. **No official source inspected defines `template_response_1`.** It is absent from the current Veryfi and Tabscanner API references and from the SDK source listed below. Veryfi's similarly named concept is `blueprint_name`, with deprecated AnyDocs alias `template_name`; Tabscanner's concept is account-configured `customFields`. Existing code containing `template_response_1` should therefore be treated as application-specific or unverified legacy/private behavior, not as an established public API parameter. ([Veryfi AnyDocs API](https://docs.veryfi.com/api/anydocs/process-a-A-doc/), [Veryfi Python AnyDocs source](https://github.com/veryfi/veryfi-python/blob/0c68e92fafad854230ba460db7066fef12a86641/veryfi/a_docs.py), [Tabscanner OpenAPI](https://docs.tabscanner.com/openapi.yaml))

## 2. Sources and versions inspected

| Vendor | Primary source inspected | Version/commit and selection rationale |
|---|---|---|
| Veryfi | [Data Extraction API reference](https://docs.veryfi.com/api/getting-started/document-processing/) and endpoint pages linked below | Current online **API v8** reference. Endpoint reference is treated as normative where help-center summaries differ. |
| Veryfi | [`veryfi/veryfi-python`](https://github.com/veryfi/veryfi-python/tree/0c68e92fafad854230ba460db7066fef12a86641) | **Python SDK tag 5.2.0**, commit **`0c68e92fafad854230ba460db7066fef12a86641`**, dated 2026-11-17. This is the current, broad official SDK inspected; the README requires Python 3.9+. ([README](https://github.com/veryfi/veryfi-python/blob/0c68e92fafad854230ba460db7066fef12a86641/README.md#installation)) |
| Tabscanner | [Current API reference](https://docs.tabscanner.com/), [OpenAPI 3.1 spec](https://docs.tabscanner.com/openapi.yaml), [result JSON Schema](https://docs.tabscanner.com/schemas/result.schema.json), and [changelog](https://docs.tabscanner.com/changelog.html) | **API version 2**; documentation changelog says the reference was rebuilt on 2026-09-16. The OpenAPI document has `info.version: "2"`; the result schema is JSON Schema 2020-12. |
| Tabscanner | Official [Python `scan.py`](https://docs.tabscanner.com/examples/python/scan.py) and [Go `scan/main.go`](https://docs.tabscanner.com/examples/go/cmd/scan/main.go) examples | Current examples, not packaged SDKs: Python 3.9+ with `requests`; Go 1.21+ using only the standard library. These are preferable to the stale SDKs for the current `/api/2/process` contract. |
| Tabscanner | Official [`2019_php_sdk`](https://github.com/Tabscanner-ReceiptOCR/2019_php_sdk/tree/6b8830d022b2667130a2dc802d6ae96599d28b50) | PHP HEAD **`6b8830d022b2667130a2dc802d6ae96599d28b50`**, 2019-05-29, one commit after tag `v1.0.4`. Inspected to establish legacy method names and why it should not define current behavior. |
| Tabscanner | Official [`2019-Tabscanner-ReceiptOCR`](https://github.com/Tabscanner-ReceiptOCR/2019-Tabscanner-ReceiptOCR/tree/6e574c8505df77aa145e78d58d6770acff6477a5) | Go module HEAD **`6e574c8505df77aa145e78d58d6770acff6477a5`**, 2019-04-23, `go 1.12`. This is a legacy client, not the current Go example. ([`go.mod`](https://github.com/Tabscanner-ReceiptOCR/2019-Tabscanner-ReceiptOCR/blob/6e574c8505df77aa145e78d58d6770acff6477a5/go.mod)) |

**Source-access caveat.** At research time, `https://docs.tabscanner.com` presented an expired TLS certificate (`notAfter` 2026-12-05), although Tabscanner's official GitHub profile links to that exact documentation host. The content was retrieved read-only despite the local certificate-validation failure; its dates and conflicts are disclosed below. This should be raised with Tabscanner before relying on the integration in production. ([Official Tabscanner profile source](https://github.com/Tabscanner-ReceiptOCR/github/blob/7237f74d395ec5a0e24a5dfc38f18abfd78990d7/README.md#official-resources), [alternate official GitBook page](https://tabscanner.gitbook.io/api/tabscanner-new-ai-powered-ocr-capabilities))

## 3. Inputs and file constraints

### 3.1 Veryfi Receipts/Invoices

**Documented facts**

- Endpoint: `POST https://api.veryfi.com/api/v8/partner/documents`; JSON and multipart/form-data are documented. Input can be multipart `file`, base64 `file_data` (raw or data URI), public `file_url`, public `file_urls`, or S3 `package_path` plus `bucket`. `file_name` helps determine file type. The API itself calls base64 the least effective upload method. ([Process a Document, request body](https://docs.veryfi.com/api/receipts-invoices/process-a-document/#request), [Document Processing](https://docs.veryfi.com/api/getting-started/document-processing/))
- Maximum size **20 MB**, minimum **250 bytes**. The normal page limit is **15**, with an increase available through support; `max_pages_to_process` controls pages read from the start. ([Process a Document](https://docs.veryfi.com/api/receipts-invoices/process-a-document/))
- Current default-enabled formats are `.avif`, `.bmp`, `.csv`, `.eml`, `.gif`, `.heic`, `.heif`, `.htm`, `.html`, `.jpeg`, `.jpg`, `.ofd`, `.pdf`, `.png`, `.webp`, `.xls`, and `.xlsx`; `.zip` is default-enabled for new accounts but client-toggleable. `.doc`, `.docx`, `.odt`, `.rtf`, and `.txt` require enablement. The same page distinguishes a format unsupported by the endpoint from one not enabled for the client. ([Process a Document, opening constraints](https://docs.veryfi.com/api/receipts-invoices/process-a-document/))
- `external_id` is a caller correlation value, not an extraction template. Other relevant options include `categories`, `tags`, `boost_mode`, `async`, `bounding_boxes`, `confidence_details`, `parse_address`, `country`, `compute`, `crop_document`, and `allowed_async_enrichments`. ([Process a Document, request body](https://docs.veryfi.com/api/receipts-invoices/process-a-document/#request))

### 3.2 Veryfi AnyDocs

AnyDocs supports the same principal input mechanisms—multipart upload, `file_data`, `file_url`/`file_urls`, and S3 path/bucket—plus `blueprint_name`. The endpoint reference documents **20 MB maximum**, **0.25 KB minimum**, and `max_pages_to_process` from **1 to 50**, default **20**. Its listed formats are `.jpeg`, `.jpg`, `.webp`, `.png`, `.bmp`, `.heic`, `.heif`, `.pdf`, `.ofd`, `.gif`, `.html`, `.htm`, `.txt`, `.xls`, `.xlsx`, `.csv`, `.docx`, `.doc`, `.odt`, `.rtf`, and `.zip`. ([AnyDocs Process a ∀Doc](https://docs.veryfi.com/api/anydocs/process-a-A-doc/))

The AnyDocs help-center article has inconsistent format/page statements (including TIFF/AVIF and a 15-page default), so this report uses the endpoint reference above for exact constraints and records the conflict in §12. ([AnyDocs help-center article](https://faq.veryfi.com/en/articles/14038040-adocs-universal-document-processing-api))

### 3.3 Tabscanner

**Documented current contract**

- Only **one JPEG or PNG file** per request, in multipart part **`file`**, sent to `POST https://api.tabscanner.com/api/2/process`. Recommended dimensions are at least **720×1280 (W×H)**; a smaller image is accepted with warning code `300`, not rejected. Exactly one file is required: body codes `403` and `404` mean no file and multiple files respectively; `405`/`407` cover unsupported MIME type/extension. ([Tabscanner OpenAPI, `/api/2/process` and `ProcessRequest`](https://docs.tabscanner.com/openapi.yaml), [upload reference](https://docs.tabscanner.com/#process))
- Optional form fields are **`region`**, **`documentType`**, **`decimalPlaces`**, **`cents`**, and **`defaultDateParsing`**. `region` is a lower-case two-letter country hint from the documented enum. `documentType` is `receipt`, `invoice`, or `auto`, default `receipt`. `decimalPlaces` ranges 0–3 and is a parsing hint, not an output formatter. `cents=true` applies with `decimalPlaces=3`; `defaultDateParsing` is `d/m` or `m/d`. ([Tabscanner process fields](https://docs.tabscanner.com/#process))
- The current changelog explicitly says **PDF upload was removed**, along with the old multiple-image section and `testMode`. This supersedes the alternate official GitBook page that still lists PDF. ([Tabscanner changelog](https://docs.tabscanner.com/changelog.html), [older GitBook summary](https://tabscanner.gitbook.io/api/tabscanner-new-ai-powered-ocr-capabilities))
- No maximum byte size, remote URL input, base64 input, PDF page limit, or multi-document archive input is established by the current OpenAPI/reference. Do not infer a limit from the legacy PHP SDK. ([Tabscanner OpenAPI](https://docs.tabscanner.com/openapi.yaml))

### 3.4 Practical input intersection

**Inference:** For one simple provider-agnostic service, JPEG/PNG bytes are the only no-conversion common denominator. Veryfi can accept PDFs and many other formats, but a Tabscanner fallback cannot accept those same inputs directly. Supporting PDF-to-image conversion would add a separate dependency and security/resource considerations; it should be an explicit feature, not hidden inside the provider adapter.

## 4. Synchronous, asynchronous, polling, and webhooks

| Provider/API | Documented behavior | Completion and retrieval |
|---|---|---|
| Veryfi `/documents` | `async` defaults to `false`; the POST response contains extracted data. With `async=true`, the immediate response is only `{"id": ...}`. ([Sync vs Async](https://docs.veryfi.com/api/getting-started/sync-vs-async-processing/)) | Documented async flow is webhook `document.created` or `document.failed`, followed by `GET /api/v8/partner/documents/{id}` to retrieve full data. The webhook examples carry ID and creation time, not the full extraction. ([Sync vs Async, steps 2–5](https://docs.veryfi.com/api/getting-started/sync-vs-async-processing/)) |
| Veryfi AnyDocs | Normal `/any-documents` is synchronous; dedicated `POST /any-documents/async` returns a document ID. ([AnyDocs sync](https://docs.veryfi.com/api/anydocs/process-a-A-doc/), [AnyDocs async](https://docs.veryfi.com/api/anydocs/process-a-A-doc-asynchronously/)) | Retrieve through AnyDocs GET/webhook flow. The dedicated async endpoint is distinct; do not assume the `/documents` `async` body flag is its API. ([AnyDocs async](https://docs.veryfi.com/api/anydocs/process-a-A-doc-asynchronously/), [Get a ∀Doc](https://docs.veryfi.com/api/anydocs/get-a-A-doc/)) |
| Tabscanner | Processing is asynchronous. Upload returns a token immediately; there is no synchronous extraction endpoint in the current spec. ([Tabscanner OpenAPI](https://docs.tabscanner.com/openapi.yaml)) | Wait 1–2 seconds, poll `GET /api/result/{token}` about once per second while body code is `301`, stop on `202` or an error, and use a roughly 60-second client timeout. A timeout does not invalidate the token; later retrieval is allowed. Results are immutable once available and retained for 90 days. ([Polling and timeouts](https://docs.tabscanner.com/#polling)) |

Veryfi webhook endpoints must respond successfully and promptly; the documentation asks for HTTP 200 in under 10 seconds. Delivery is successful below HTTP 400, and failed delivery is retried **3 more times** with geometric waits starting at 5 minutes. Duplicate delivery is possible, so handlers must be idempotent. Veryfi documents an `x-veryfi-signature` HMAC validation scheme. ([Veryfi webhook delivery/validation](https://docs.veryfi.com/api/getting-started/sync-vs-async-processing/#duplicate-delivery))

The current Tabscanner OpenAPI lists only process, result, and credit paths; it establishes no webhook callback parameter or webhook endpoint. That is a documentation finding, not proof that no private/enterprise callback facility exists. ([Tabscanner OpenAPI paths](https://docs.tabscanner.com/openapi.yaml))

**Design inference:** Start with Veryfi synchronous processing. For Tabscanner, encapsulate upload + bounded polling in one provider function so our caller need not manage provider tokens. Introduce our own asynchronous job API or Veryfi webhook handling only when request duration or throughput actually requires it.

## 5. Document types, especially proof of delivery

### Veryfi

- Receipts and invoices share the defined Document model. Its `document_type` values include `receipt`, `invoice`, `purchase_order`, `packing_slip`, `remittance_advice`, `check`, `statement`, `contract`, tax forms, and `other`. Relevant header fields include `invoice_number`, `document_reference_number`, `purchase_order_number`, `document_title`, and multiple dates. ([Veryfi Document response schema](https://docs.veryfi.com/api/receipts-invoices/process-a-document/#responses))
- Delivery/logistics fields already present in that model include `delivery_date`, `delivery_note_number`, `ship_date`, `ship_to`, `shipping`, `tracking_number`, and `tracking_numbers`. These fields do not, by themselves, prove a dedicated proof-of-delivery extraction profile. ([Veryfi Document response schema](https://docs.veryfi.com/api/receipts-invoices/process-a-document/#responses))
- AnyDocs' endpoint lists prebuilt `goods_received_note`, `bill_of_lading`, and `shipping_label` Blueprints. The official supported-Blueprint article documents goods-received quantities/values/line items and bill-of-lading receiver/cargo data. ([AnyDocs request](https://docs.veryfi.com/api/anydocs/process-a-A-doc/#request), [Supported Blueprints](https://faq.veryfi.com/en/articles/12872117-supported-blueprints))
- AnyDocs also documents custom Blueprints for arbitrary document types. **Inference:** use a custom proof-of-delivery Blueprint when recipient/signature/delivery outcome fields are required; do not silently relabel `goods_received_note` as equivalent without validating samples. ([AnyDocs custom Blueprint documentation](https://faq.veryfi.com/en/articles/14038040-adocs-universal-document-processing-api))

### Tabscanner

Current `documentType` accepts only `receipt`, `invoice`, and `auto`; auto detection reports `Receipt` or `Invoice`. The reference describes a point-of-sale receipt result. There is no documented proof-of-delivery, delivery-note, bill-of-lading, or goods-received-note document type. ([Tabscanner `ProcessRequest` and `Result.documentType`](https://docs.tabscanner.com/openapi.yaml))

**Design inference:** `template="proof_of_delivery"` can have a Veryfi AnyDocs route but should have **no Tabscanner fallback route** unless Tabscanner supplies separate official support and sample evidence. Sending it as a receipt would be a semantic mismatch, not a valid fallback.

## 6. Response schemas and extraction semantics

### 6.1 Veryfi Receipts/Invoices: defined schema, account-dependent availability

The API returns either `Document` or `DetailedDocument`; the endpoint warns that only enabled fields are returned and additional fields may require support enablement. A mapper should therefore tolerate absent optional keys even where the reference lists them. ([Veryfi Process a Document responses](https://docs.veryfi.com/api/receipts-invoices/process-a-document/#responses))

| Area | Important normal-response fields and semantics |
|---|---|
| Envelope/provenance | `id`, `external_id`, `created_date`, `updated_date`, `status`, `model`, signed `img_url`/`pdf_url`/thumbnail URL, `meta`, `warnings`, `is_duplicate`, and `duplicate_of`. Signed image/PDF URLs expire after 15 minutes and are re-signed on GET. ([Veryfi response schema](https://docs.veryfi.com/api/receipts-invoices/process-a-document/#responses)) |
| Header/party | `document_type`, `document_title`, `invoice_number`, `document_reference_number`, `purchase_order_number`, `bill_to`, `ship_to`, and vendor data. `vendor` includes normalized `name`, `raw_name`, `address`, `raw_address`, contact/tax/registration fields, and enriched conveniences such as logo/location. ([Veryfi response schema](https://docs.veryfi.com/api/receipts-invoices/process-a-document/#responses)) |
| Dates | `date`, `due_date`, `order_date`, `delivery_date`, `ship_date`, service start/end, and line-item dates. Values are normalized to ISO-style dates/date-times. Veryfi says extracted `date` is not converted to a particular timezone and no separate timezone is returned. ([Veryfi response schema](https://docs.veryfi.com/api/receipts-invoices/process-a-document/#responses), [Veryfi date semantics](https://faq.veryfi.com/en/articles/5783400-json-date-format-explained)) |
| Money/currency | `subtotal` is charges/credits before tip and tax where applicable; `total` is gross including subtotal, tax, fees, etc.; `tax`, `tip`, `discount`, `shipping`, `insurance`, `rounding`, `balance`, `previous_balance`, and `final_balance` are separate fields. `currency_code` is ISO 4217; `exch_rate` concerns the account default currency. ([Veryfi response schema](https://docs.veryfi.com/api/receipts-invoices/process-a-document/#responses)) |
| Structured taxes | `tax_lines[]` contains `name`, `rate`, `total`, `base`, optional `code`, and `total_inclusive`, plus `order`. This is richer than a single total tax value. ([Veryfi response schema](https://docs.veryfi.com/api/receipts-invoices/process-a-document/#responses)) |
| Payment | `payment` contains `type`, `card_number` (the last found card digits), `display_name`, and `terms`. `payment_links` is separate. ([Veryfi response schema](https://docs.veryfi.com/api/receipts-invoices/process-a-document/#responses)) |
| Line items | `line_items[]` includes `order`, raw `text`, `description`, `full_description`, `normalized_description`, `quantity`, unit `price`, `total`, `subtotal`, `tax`, `tax_rate`, discounts, `sku`, `upc`, `unit_of_measure`, `weight`, `type`, and optional enrichment/custom fields. ([Veryfi response schema](https://docs.veryfi.com/api/receipts-invoices/process-a-document/#responses)) |
| Custom/raw | Document and line-item `custom_fields` are dictionaries produced by configured rules/regexes. `ocr_text` is full machine-readable document text. ([Veryfi response schema](https://docs.veryfi.com/api/receipts-invoices/process-a-document/#responses), [Veryfi custom fields](https://faq.veryfi.com/en/articles/7893954-custom-fields-for-regex)) |

Trimmed official SDK example (the comments/ellipsis here are intentional, not a complete schema):

```python
response = client.process_document_url(
    file_url="https://cdn.example.com/invoice.pdf",
    external_id="my-ref-001",
    max_pages_to_process=5,
)
# Normal response shape:
# {
#   "id": 933760836,
#   "date": "2022-05-24 13:10:00",
#   "vendor": {"name": "Walgreens", "address": "..."},
#   "total": 29.53, "subtotal": 27.60, "tax": 1.93,
#   "currency_code": "USD",
#   "payment": {"type": "visa", "card_number": "1850", ...},
#   "line_items": [{"description": "...", "total": 8.79, "quantity": 1.0}, ...]
# }
```

Source: [Veryfi Python SDK document example and typical result](https://github.com/veryfi/veryfi-python/blob/0c68e92fafad854230ba460db7066fef12a86641/README.md#documents-receipts--invoices).

### 6.2 Veryfi confidence details change the shape

`confidence_details` defaults to false. When enabled, supported scalar fields become objects containing `value` and optional `score`, `ocr_score`, and `enriched`; optional bounding data can also be requested. `score` concerns assigning a value to the correct JSON field, whereas `ocr_score` concerns recognition of the text/characters. Values inferred or overwritten by post-processing may have different available scores. ([Veryfi confidence documentation](https://faq.veryfi.com/en/articles/5571597-confidence-score-explained))

Crucially, `line_items` and `tax_lines` remain score-free; detailed scores are returned separately as **`line_items_with_scores`** and **`tax_lines_with_scores`**. Thus enabling confidence is not merely “the same JSON with two extra keys.” ([Veryfi confidence documentation, line/tax score arrays](https://faq.veryfi.com/en/articles/5571597-confidence-score-explained))

Example detailed value from the official documentation:

```json
"price": {"ocr_score": 0.96, "score": 0.99, "value": 4.97}
```

### 6.3 Veryfi AnyDocs: Blueprint-driven dynamic fields

AnyDocs has common metadata such as `id`, timestamps, `text`, `blueprint_name`, deprecated `template_name`, and URLs, but its response permits additional arbitrary properties. The official Blueprint documentation says field names become JSON keys, field types include string/number/date/boolean/array/object, and groups determine nesting; the response mirrors the Blueprint. ([AnyDocs API response](https://docs.veryfi.com/api/anydocs/process-a-A-doc/#responses), [AnyDocs Blueprint semantics](https://faq.veryfi.com/en/articles/14038040-adocs-universal-document-processing-api), [Blueprint builder/group behavior](https://faq.veryfi.com/en/articles/11359041-managing-blueprints))

The official passport example has top-level `passport_number`, `expiration_date`, a grouped/repeated `person`, and overall `confidence`. That example is not a universal AnyDocs schema for receipts or proof of delivery. ([AnyDocs response example](https://faq.veryfi.com/en/articles/14038040-adocs-universal-document-processing-api))

**Mapping consequence (inference):** A custom Blueprint can be designed with keys/groups close to our canonical model, reducing mapping work, but it does not eliminate validation. Each local `template` still needs an explicit mapper and fixtures for its Blueprint version.

### 6.4 Tabscanner: fixed envelope, evolving result, custom dictionary

Every documented response contains `success`, `status`, `status_code`, `code`, and `message`. Process success adds `token`, `duplicate`, and `duplicateToken`; result success adds `result`. **HTTP status is always 200**, including errors and pending results; callers must branch on the body `code`. `Result` and `LineItem` allow unknown additional properties, and versioning policy permits additive fields within v2. ([Tabscanner OpenAPI envelope/result](https://docs.tabscanner.com/openapi.yaml), [response conventions](https://docs.tabscanner.com/#conventions), [versioning](https://docs.tabscanner.com/#versioning))

| Area | Current `result` semantics |
|---|---|
| Merchant | `establishment`, `establishmentConfidence`, `validatedEstablishment`, raw `address`, normalized `addressNorm`, `phoneNumber`, and `url`. `validatedEstablishment` means phone/address cross-referencing confirmed a known business. ([Tabscanner result object](https://docs.tabscanner.com/#result-object)) |
| Date | `date` (`YYYY-MM-DD hh:mm:ss`), `dateISO` (`YYYY-MM-DDThh:mm:ss`), and `dateConfidence`. Midnight means no time was printed. Neither representation includes a timezone; it is local printed time. ([Tabscanner dates](https://docs.tabscanner.com/#dates-numbers)) |
| Money/currency | Nullable decimal-number `total`, `subTotal`, `tax`, `tip`, `discount`, `rounding`, `cash`, and `change`; arrays `taxes`, `serviceCharges`, and `discounts`; ISO 4217 `currency`. Amounts are major-unit decimal numbers, not minor units. ([Tabscanner result amounts](https://docs.tabscanner.com/#result-object)) |
| Payment/classification | `paymentMethod`, `barcodes`, beta `expenseType`, and detected `documentType`. Standard payment data is much narrower than Veryfi's payment object; configured `customFields` may contain values such as `CardLast4Digits`. ([Tabscanner result object](https://docs.tabscanner.com/#result-object), [custom fields](https://docs.tabscanner.com/#custom-fields)) |
| Product lines | `lineItems[]` contains `desc`, `descClean`, `lineTotal`, `price`, `qty`, numeric `unit` (weight/volume), `productCode`, tax/class `symbols`, unresolved `supplementaryLineItems`, and `lineType`. `descClean` merges adjacent description text and strips prices/discounts. ([Tabscanner LineItem](https://docs.tabscanner.com/#line-item)) |
| Summary lines | `summaryItems[]` uses the same line shape with `lineType` such as `SubTotal`, `Tax`, `Total`, `Cash`, `Change`, `Tip`, or `ServiceCharge`. Top-level amounts are the values to map; summary lines preserve printed labels/order. ([Tabscanner summary items](https://docs.tabscanner.com/#line-items-guide)) |
| Custom/raw | `customFields` is an account-specific object. There is no documented whole-document raw OCR string. `desc` is raw text on the amount line and `supplementaryLineItems` is unresolved nearby context; neither is a substitute for full OCR. ([Tabscanner result schema](https://docs.tabscanner.com/schemas/result.schema.json), [line-item guide](https://docs.tabscanner.com/#line-items-guide)) |

Tabscanner defines sibling confidence fields such as `totalConfidence`, `subTotalConfidence`, `dateConfidence`, and parallel `taxesConfidence`; values range 0–1. `validatedTotal`/`validatedSubTotal` mean confidence at least 0.99. The current `LineItem` schema does **not** define per-line-item confidence properties, so a mapper must not invent them. ([Tabscanner result schema](https://docs.tabscanner.com/schemas/result.schema.json))

Two non-obvious semantics matter for typed mapping:

- Scalar fields are `null` when not found, but missing line-item quantity is documented as **`qty: 0`**, not assumed to be 1. Preserve that distinction rather than converting it to one. ([Tabscanner line-item guide](https://docs.tabscanner.com/#line-items-guide))
- `taxes` is an ordered amount array, not Veryfi-style named/rated tax objects. Tax names/rates/bases are not established as structured standard fields; printed summary labels may remain in `summaryItems`. ([Tabscanner result/LineItem schema](https://docs.tabscanner.com/openapi.yaml))

Trimmed official flow/response:

```http
POST /api/2/process
apikey: ...
Content-Type: multipart/form-data

file=@receipt.jpg; region=us; documentType=auto
```

```json
{"code": 200, "success": true, "status": "success",
 "token": "8f3c1e2ab7d94d1c9f0e5b6a2c4d7e81",
 "duplicate": false, "duplicateToken": null}
```

After `GET /api/result/{token}` returns body code `202`:

```json
{"code": 202, "success": true,
 "result": {
   "establishment": "Corner Deli & Grocery",
   "dateISO": "2026-03-14T12:41:00",
   "total": 19.93, "totalConfidence": 0.995, "validatedTotal": true,
   "subTotal": 18.45, "tax": 1.48, "taxes": [1.48],
   "currency": "USD", "paymentMethod": "CASH",
   "customFields": {},
   "lineItems": [{"descClean": "SPARKLING WATER 500ML",
                  "qty": 2, "price": 3.50, "lineTotal": 7.00}]
 }}
```

Source: [Tabscanner OpenAPI examples](https://docs.tabscanner.com/openapi.yaml) and [worked example](https://docs.tabscanner.com/#worked-example).

## 7. Templates, custom fields, and who controls output shape

| Mechanism | Extraction behavior | Output-shape behavior |
|---|---|---|
| Veryfi `/documents` standard fields | Purpose-built receipt/invoice model extracts its supported field set. Request `categories`, `country`, `compute`, etc. influence extraction/enrichment but are not response templates. ([Veryfi process request](https://docs.veryfi.com/api/receipts-invoices/process-a-document/#request)) | Fixed `Document`/`DetailedDocument` family, subject to enabled fields and confidence options. No caller-defined arbitrary top-level schema is documented. |
| Veryfi document/line `custom_fields` | Account Rules/regex add business-specific extraction at document or line-item level; add-on enablement may be required. ([Veryfi custom fields](https://faq.veryfi.com/en/articles/7893954-custom-fields-for-regex)) | Adds dictionary entries under `custom_fields`; it does not turn the whole Document into an arbitrary caller schema. |
| Veryfi AnyDocs **`blueprint_name`** | Selects a prebuilt or custom server-side Blueprint controlling fields, data types, extraction regions/descriptions, and groups. ([AnyDocs Blueprint docs](https://faq.veryfi.com/en/articles/14038040-adocs-universal-document-processing-api)) | **Directly influences output keys and nesting.** The caller selects a preconfigured template by name; the caller does not submit an arbitrary JSON schema inline with each request. |
| Veryfi **`template_name`** | Deprecated AnyDocs alias for `blueprint_name`. ([AnyDocs API](https://docs.veryfi.com/api/anydocs/process-a-A-doc/)) | Same legacy concept; do not build a new integration around it. |
| Tabscanner **`customFields`** | Tabscanner team configures account/merchant-specific fields and custom training for Enterprise/Pro Service accounts. ([Tabscanner custom fields](https://docs.tabscanner.com/#custom-fields)) | Adds configured keys below `result.customFields`; the standard result/envelope remains. No per-request template selector is documented. |
| **`template_response_1`** | Not established by any inspected official source. | Not established. Treat as local/unknown, not a provider feature. |

**Answer to the central template question:** a Veryfi AnyDocs caller-selected Blueprint determines both what is extracted and much of the output shape. Veryfi custom fields and Tabscanner custom fields primarily extend extraction within a fixed surrounding result. Neither vendor's inspected API accepts our local string `template` as a universal instruction to emit our fixed typed response.

## 8. Official SDK methods and options

### 8.1 Veryfi Python 5.2.0

Relevant exact public methods are:

- `Client(client_id, client_secret, username, api_key, base_url=..., api_version="v8", timeout=30)`.
- `process_document(file_path, categories=None, delete_after_processing=False, thinking=None, **kwargs)`.
- `process_document_url(file_url=None, categories=None, delete_after_processing=False, boost_mode=False, external_id=None, max_pages_to_process=None, file_urls=None, thinking=None, **kwargs)`.
- `get_document(document_id, **kwargs)`, `get_documents(...)`, `update_document(...)`, `delete_document(...)`, and `process_documents_bulk(file_urls)`.
- `process_any_document(blueprint_name, file_path, file_name=None, **kwargs)` and `process_any_document_url(blueprint_name, file_url, file_name=None, **kwargs)`, plus `get_any_document`, `get_any_documents`, and `delete_any_document`.
- `classify_document(...)` and `classify_document_url(...)` for routing.

Sources: [`documents.py`](https://github.com/veryfi/veryfi-python/blob/0c68e92fafad854230ba460db7066fef12a86641/veryfi/documents.py), [`a_docs.py`](https://github.com/veryfi/veryfi-python/blob/0c68e92fafad854230ba460db7066fef12a86641/veryfi/a_docs.py), [`classify.py`](https://github.com/veryfi/veryfi-python/blob/0c68e92fafad854230ba460db7066fef12a86641/veryfi/classify.py), and [SDK README](https://github.com/veryfi/veryfi-python/blob/0c68e92fafad854230ba460db7066fef12a86641/README.md).

Important implementation facts:

- Methods return ordinary dictionaries, not typed response models. Local-file methods read the whole file and base64-encode it; `delete_after_processing` becomes request field `auto_delete`. `**kwargs` is merged into the JSON body. ([`documents.py` lines 94–168](https://github.com/veryfi/veryfi-python/blob/0c68e92fafad854230ba460db7066fef12a86641/veryfi/documents.py#L94-L168), [`a_docs.py`](https://github.com/veryfi/veryfi-python/blob/0c68e92fafad854230ba460db7066fef12a86641/veryfi/a_docs.py#L12-L61))
- `_request` constructs JSON requests and fixed authentication headers; there is no public per-request headers parameter and no explicit `idempotency_key` argument. Passing `Idempotency-Key` through `**kwargs` would put it in the body, not the HTTP header. ([`client_base.py` lines 73–113](https://github.com/veryfi/veryfi-python/blob/0c68e92fafad854230ba460db7066fef12a86641/veryfi/client_base.py#L73-L113))
- The inspected transport makes one `Session.request` and contains no automatic retry loop. ([`client_base.py`](https://github.com/veryfi/veryfi-python/blob/0c68e92fafad854230ba460db7066fef12a86641/veryfi/client_base.py#L101-L113))
- SDK exceptions include `BadRequest` (400), `UnauthorizedAccessToken` (401), `ResourceNotFound` (404), `UnexpectedHTTPMethod` (405), `AccessLimitReached` (409), `InternalError` (500), and `ServiceUnavailable` (503). Current API rate-limit documentation says 429; SDK 5.2.0 has no 429-specific subclass, so that becomes generic `VeryfiClientError`. ([`errors.py`](https://github.com/veryfi/veryfi-python/blob/0c68e92fafad854230ba460db7066fef12a86641/veryfi/errors.py), [Veryfi rate limits](https://docs.veryfi.com/api/getting-started/rate-limits/))

### 8.2 Tabscanner: current examples versus legacy SDKs

The current official Python and Go examples implement the flow directly; they are not packages exposing a supported `TabscannerClient` API. The OpenAPI operation IDs are exactly **`processReceipt`**, **`getResult`**, and **`getCredit`**. ([Current examples](https://docs.tabscanner.com/#quickstart), [OpenAPI operations](https://docs.tabscanner.com/openapi.yaml))

The legacy PHP SDK exposes `new Api($api_key, $api_url=...)`, **`upload(...)`**, **`result($token)`**, and **`validate($file)`**. Its `upload` signature includes `user_id`, `decimalPlaces`, `language`, `cents`, `lineExtract`, `documentType`, and `testMode`; it constructs key-in-the-path URLs rather than the current `apikey` header + `/api/2/process` contract. ([Legacy PHP `Api.php`](https://github.com/Tabscanner-ReceiptOCR/2019_php_sdk/blob/6b8830d022b2667130a2dc802d6ae96599d28b50/Tabscanner/Api.php))

The legacy Go client exposes `NewClient`, `Client.Process`, `Client.Result`, `NewProcessor`, blocking `Processor.Process`, and `PollingStrategyProcessorOption`. Its models use old string-typed totals and old options such as `testMode`; the current changelog says `testMode` is no longer accepted. ([Legacy Go `client.go`](https://github.com/Tabscanner-ReceiptOCR/2019-Tabscanner-ReceiptOCR/blob/6e574c8505df77aa145e78d58d6770acff6477a5/client.go), [`models.go`](https://github.com/Tabscanner-ReceiptOCR/2019-Tabscanner-ReceiptOCR/blob/6e574c8505df77aa145e78d58d6770acff6477a5/models.go), [current changelog](https://docs.tabscanner.com/changelog.html))

**Recommendation:** do not add either 2019 Tabscanner SDK as a dependency for a new v2 integration. Follow the current raw HTTP examples and OpenAPI schema instead.

## 9. Errors, retries, limits, and idempotency

### 9.1 Veryfi

- Errors use real HTTP statuses and JSON details. Documented cases include malformed/missing input and unsupported/corrupt files (400), authentication (401), permission/action errors (403), rate limiting (429), processing failure (500), and temporary unavailability (503). ([Veryfi error reference](https://docs.veryfi.com/api/getting-started/errors/))
- POST Documents is limited to **60 RPS**, document list GET to **5 RPS**, remaining verbs/endpoints generally to **60 RPS**, and repeated same-payload/same-endpoint/same-error requests to **10 RPM**. A 429 includes `retry-after` in seconds, and 429 responses themselves count toward the limit. ([Veryfi rate limits](https://docs.veryfi.com/api/getting-started/rate-limits/))
- `/documents` accepts optional HTTP header **`Idempotency-Key`** (maximum 255 characters), scoped to the client. Reusing the same key for a retry returns the original document; use a fresh key for each distinct upload. ([Veryfi Process a Document, header](https://docs.veryfi.com/api/receipts-invoices/process-a-document/#request))
- The documented motivating case is a load-balancer **504 after 120 seconds with no body**, while the upload behind it usually completes and is billed. Blind retry without the key creates a duplicate document/charge/webhook. ([Veryfi Process a Document](https://docs.veryfi.com/api/receipts-invoices/process-a-document/))
- The AnyDocs process page does not document the same idempotency header or an upload retry policy. **Do not extrapolate `/documents` idempotency to AnyDocs.** ([AnyDocs process endpoint](https://docs.veryfi.com/api/anydocs/process-a-A-doc/))

**SDK caveat/inference:** SDK 5.2.0's public methods cannot add the required header, and its error conversion calls `response.json()` for every non-success status. An actually empty 504 body is therefore not reliably normalized into `VeryfiClientError` by that code path. A thin raw HTTP transport is safer if implementing the documented idempotent retry behavior. ([SDK `client_base.py`](https://github.com/veryfi/veryfi-python/blob/0c68e92fafad854230ba460db7066fef12a86641/veryfi/client_base.py#L101-L113), [SDK `errors.py`](https://github.com/veryfi/veryfi-python/blob/0c68e92fafad854230ba460db7066fef12a86641/veryfi/errors.py#L14-L24), [Veryfi 504 documentation](https://docs.veryfi.com/api/receipts-invoices/process-a-document/))

**Retry recommendation (inference):** retry network failures, 429, and 503 with bounded exponential backoff/jitter, honoring `retry-after`; retry an ambiguous `/documents` timeout/504 only with the exact same `Idempotency-Key` and payload. Do not retry unchanged 400/401/403 input/auth failures. Preserve the key until the document ID is durably recorded.

### 9.2 Tabscanner

- Always inspect body `code`, not HTTP status. `200`/`300` mean accepted upload, `202` result ready, `301` pending, `400` API key not found, `401` insufficient credit, `402` unknown/expired token, `403`–`408` upload/form/filesystem cases, `500` OCR failure, and `510`/`520`/`521` server/database failures. ([Tabscanner codes](https://docs.tabscanner.com/#conventions))
- Documented retry policy: network errors and 5xx body codes use exponential backoff; unchanged 4xx calls are not retried; `301` is normal polling; `408` gets one retry; `500` should prompt for a clearer image because identical bytes are expected to fail again. ([Tabscanner duplicates/retries](https://docs.tabscanner.com/#duplicates))
- Tabscanner fingerprints image bytes per account. Reuploading identical bytes returns `duplicate: true`, original `duplicateToken`, and a new valid token that yields the same result. This supports recovery after a crash between upload and saving the token. There is no caller-supplied idempotency-key header in the current spec. ([Tabscanner duplicates](https://docs.tabscanner.com/#duplicates), [OpenAPI process schema](https://docs.tabscanner.com/openapi.yaml))
- Rate limits are **plan-dependent**; the docs ask customers to contact support before sustained bursts of more than a few requests/second. No universal numeric RPS or `retry-after` contract is documented. Accepted uploads consume one credit; result/credit calls are free; images/results are retained 90 days. ([Tabscanner limits](https://docs.tabscanner.com/#limits))

**Retry recommendation (inference):** durably save the upload token before polling. On a lost token, identical-byte reupload is the documented recovery mechanism, but persist `duplicateToken` and both returned tokens. Apply a maximum 60-second polling deadline to our synchronous operation while allowing a background/later retrieval by token.

## 10. Mapping to our own fixed typed response

### 10.1 Recommended canonical principles

These are **design recommendations**, not vendor claims:

1. Keep our public model fixed and explicitly versioned. Do not return a union of raw Veryfi and Tabscanner shapes as the normal API.
2. Represent monetary values internally as decimal values (or exact decimal strings at the JSON boundary), not binary floats. Both vendors document JSON decimal numbers; parsing with a decimal parser avoids avoidable rounding before validation/arithmetic. ([Veryfi money fields](https://docs.veryfi.com/api/receipts-invoices/process-a-document/#responses), [Tabscanner amount semantics](https://docs.tabscanner.com/#result-object))
3. Preserve unknown versus zero. Nullable canonical amounts remain null when absent. Never turn missing Tabscanner `qty` into 1; either preserve `0` with explicit “not printed” semantics or map it to canonical unknown under a documented rule. ([Tabscanner line-item semantics](https://docs.tabscanner.com/#line-items-guide))
4. Treat extracted document date/time as local/offset-unknown unless our model explicitly stores an offset. Do not attach UTC merely to make a timestamp look normalized. ([Veryfi dates](https://faq.veryfi.com/en/articles/5783400-json-date-format-explained), [Tabscanner dates](https://docs.tabscanner.com/#dates-numbers))
5. Keep dynamic provider data in typed containers such as `custom_fields: object` and optional provider metadata, not as arbitrary new canonical top-level properties. Ignore unknown additive fields for forward compatibility. ([Tabscanner versioning](https://docs.tabscanner.com/#versioning))
6. Use one explicit mapping function per Veryfi AnyDocs local template. A Blueprint can mirror our desired keys, but typed validation and fixtures remain necessary. ([Veryfi Blueprint output semantics](https://faq.veryfi.com/en/articles/14038040-adocs-universal-document-processing-api))

### 10.2 Field mapping and information loss

Provider field names below come from the [Veryfi Document schema](https://docs.veryfi.com/api/receipts-invoices/process-a-document/#responses), [Veryfi AnyDocs schema](https://docs.veryfi.com/api/anydocs/process-a-A-doc/#responses), and [Tabscanner result/LineItem schemas](https://docs.tabscanner.com/openapi.yaml); the canonical mapping decisions and caveats are recommendations.

| Canonical concept | Veryfi `/documents` | Tabscanner | Mapping complexity/caveat |
|---|---|---|---|
| Provider object ID | `id`, `external_id` | process `token`; no separate business external ID in current process schema | Store token for recovery; do not confuse it with `external_id`. |
| Document kind/number | `document_type`, `invoice_number`, `document_reference_number`, `delivery_note_number` | `documentType`; identifiers only if standard/custom fields supply them | Choose number field by local template; do not assume Tabscanner always has an invoice/receipt number. |
| Vendor | `vendor.name`, `raw_name`, addresses/contact | `establishment`, `address`, `addressNorm`, phone/url | Easy core mapping; Veryfi has more enrichment/raw fields. |
| Totals | `total`, `subtotal`, `tax`, `tip`, `discount`, `shipping`, `rounding` | camelCase equivalents plus arrays | Mostly direct rename; preserve fields Tabscanner does not define as null, not zero. |
| Tax details | `tax_lines`: name/rate/amount/base/code | `tax` and parallel `taxes` amounts/confidences; summary labels | Canonical tax line must allow null name/rate/base. Do not fabricate rates from amount arithmetic. |
| Payment | `payment.type`, suffix/display name/terms | `paymentMethod`, `cash`, `change`; optional custom card suffix | Normalize method vocabulary separately; Veryfi card suffix semantics are not identical to a guaranteed last-four field. |
| Line items | `description`, `quantity`, `price`, `total`, SKU/UPC, UOM, tax/discount | `descClean`, `qty`, `price`, `lineTotal`, productCode, numeric unit/symbols | Direct core mapping, but unit representation and missing-quantity semantics differ. Keep raw descriptions optionally. |
| Confidence | Optional detailed `value` wrappers and separate line/tax score arrays | Sibling scalar confidence fields; no standard per-line scores | Best mapped into optional canonical per-field confidence; absence must be allowed. Do not run the same mapper for normal and detailed Veryfi JSON. |
| Raw OCR | `ocr_text` (AnyDocs uses `text`) | No full-document raw OCR field documented | Canonical `raw_ocr` must be nullable; do not reconstruct “raw OCR” from Tabscanner line items. |
| Custom fields | Document/line `custom_fields`; AnyDocs dynamic fields | `customFields` | Copy known keys explicitly where required; otherwise retain a dictionary without weakening fixed core types. |
| Proof of delivery | Custom Blueprint fields, or delivery-related standard fields where suitable | No established equivalent | Requires a dedicated Veryfi template mapper and no automatic Tabscanner mapping. |

### 10.3 Confidence is optional data, not schema stability

**Recommendation:** For the smallest first version, request normal Veryfi responses (`confidence_details=false`) and map Tabscanner's native confidence siblings into optional canonical fields. Add a separate Veryfi detailed-response parser only if field-level review requirements justify it. This avoids accidentally doubling the number of Veryfi shapes handled on day one while preserving a path to richer review later. The need for separate handling follows from Veryfi's documented shape change. ([Veryfi confidence documentation](https://faq.veryfi.com/en/articles/5571597-confidence-score-explained))

## 11. Design for one `template` input, minimal layers, Veryfi first

The following is **architecture guidance/inference**, not vendor documentation.

### 11.1 Make `template` a local allowlisted routing key

A small static configuration is sufficient; no plugin framework or template engine is needed:

| Local `template` | Veryfi route | Tabscanner route |
|---|---|---|
| `receipt` | `/documents`; fixed Document mapper | `documentType=receipt`; standard result mapper |
| `invoice` | `/documents`; fixed Document mapper | `documentType=invoice`; standard result mapper, then validate invoice coverage with samples |
| `proof_of_delivery` | `/any-documents`; configured `blueprint_name`; dedicated mapper | Unsupported; reject fallback rather than silently treating it as a receipt |

For a custom Veryfi template, configuration should map the local name to an exact existing `blueprint_name`; do not accept arbitrary caller-supplied Blueprint names or arbitrary schemas by default. `template_response_1` may remain a local configuration/fixture name if already present, but should not be sent to either provider as though it were official.

### 11.2 Keep only four small code units

1. **Input validation:** template allowlist, size/MIME checks, and provider capability checks.
2. **Veryfi provider function:** one synchronous POST, with `Idempotency-Key` for `/documents`, returning JSON.
3. **Tabscanner provider function:** upload, token persistence, bounded polling, duplicate handling, returning `result` JSON.
4. **Typed mappers:** one normal Veryfi Document mapper, one Tabscanner mapper, and explicit AnyDocs template mappers.

There is no need for an inheritance hierarchy, general workflow engine, dynamic response-schema builder, or vendor-specific response classes that leak into our API.

### 11.3 SDK/dependency choice

For the fastest disposable Veryfi prototype, official Python SDK 5.2.0 provides concise methods. For the proposed production service, a thin direct `requests` implementation for both providers is likely simpler and safer: the SDK already returns untyped dictionaries, base64-encodes whole local files, does not implement retries, and cannot attach the documented `Idempotency-Key` header through its public methods. Tabscanner already requires direct current HTTP rather than its legacy SDK. This minimizes provider-specific abstraction and avoids the Veryfi SDK's extra CLI dependency surface. ([Veryfi SDK transport](https://github.com/veryfi/veryfi-python/blob/0c68e92fafad854230ba460db7066fef12a86641/veryfi/client_base.py), [Veryfi SDK dependencies](https://github.com/veryfi/veryfi-python/blob/0c68e92fafad854230ba460db7066fef12a86641/setup.cfg), [Tabscanner current Python example](https://docs.tabscanner.com/examples/python/scan.py))

### 11.4 Veryfi-first fallback rules

If “Veryfi first then Tabscanner” also means runtime fallback:

- Use fallback only for templates both providers support and only for JPEG/PNG unless a separate conversion stage exists.
- Reconcile a Veryfi ambiguous timeout/504 using the same idempotency key **before** sending the same job to Tabscanner; otherwise one logical request may be processed and billed twice. This recommendation follows Veryfi's warning that the upload usually completes behind an empty 504. ([Veryfi retry warning](https://docs.veryfi.com/api/receipts-invoices/process-a-document/))
- Do not fall back on unchanged invalid input/authentication failures. Define separately whether low confidence should trigger a second provider; that is a cost/quality policy, not an API requirement.
- Persist provider, template, idempotency key/token, and attempt state so retries and recovery do not depend on process memory.
- Never claim proof-of-delivery parity with Tabscanner based on its custom-field feature alone.

## 12. Explicit uncertainties and documentation conflicts

1. **`template_response_1`:** no public definition was found in the inspected current docs/OpenAPI or official SDK commits. A private, tenant-specific, or older feature cannot be ruled out without the exact provider document that introduced it.
2. **Tabscanner documentation conflict:** the alternate official GitBook page lists PDF, while the newer current reference/OpenAPI allows JPEG/PNG and the 2026-09 changelog explicitly says PDF was removed. Use current OpenAPI behavior, but confirm with support because the documentation host also presented an expired certificate at research time. ([GitBook](https://tabscanner.gitbook.io/api/tabscanner-new-ai-powered-ocr-capabilities), [current changelog](https://docs.tabscanner.com/changelog.html))
3. **Tabscanner undocumented limits/features:** current sources do not establish a maximum upload byte size, remote URL input, webhooks, a universal numeric rate limit, full raw OCR output, per-line-item confidence, or proof-of-delivery extraction. Account-specific fields/rates must be confirmed for the actual plan.
4. **Current Tabscanner SDK availability:** the official documentation provides current Python/Go examples, but the public packaged PHP/Go repositories inspected are legacy 2019 code. This report does not claim that no private/current SDK exists; it claims only that the legacy public SDKs do not match the current contract.
5. **Veryfi account configuration:** the Document reference says some fields require enablement; custom fields, AnyDocs access, Thinking mode, enrichments, and custom Blueprints can be account/plan dependent. Actual response coverage must be captured from our tenant rather than inferred from the union of all reference fields. ([Veryfi process reference](https://docs.veryfi.com/api/receipts-invoices/process-a-document/))
6. **Veryfi AnyDocs docs disagree:** the endpoint reference currently lists default 20/max 50 pages and one format set, while the help-center article mentions 15 pages and additional TIFF/AVIF support. Confirm tenant behavior before promising those edge formats/page counts. ([AnyDocs endpoint](https://docs.veryfi.com/api/anydocs/process-a-A-doc/), [AnyDocs help center](https://faq.veryfi.com/en/articles/14038040-adocs-universal-document-processing-api))
7. **Veryfi AnyDocs retry/idempotency:** the explicit `Idempotency-Key` guarantee was found on `/documents`, not on AnyDocs. No AnyDocs upload-idempotency guarantee is asserted here.
8. **No live validation:** examples above are trimmed official examples, not observed tenant responses. Before implementation freezes canonical types, collect anonymized fixtures for each template, normal/detailed modes as needed, null/missing fields, multi-tax documents, no-quantity lines, duplicates, timeouts, and malformed uploads.
