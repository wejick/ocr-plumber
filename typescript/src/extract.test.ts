import assert from "node:assert/strict";
import { test } from "node:test";
import { Extractor } from "./extract.js";
import { stringifyJson } from "./json.js";
import {
  CODE_CONFIGURATION,
  TEMPLATE_DELIVERY_PROOF_V1,
  TEMPLATE_INVOICE_V1,
  TEMPLATE_RECEIPT_V1,
  type DeliveryProofV1,
  type InvoiceV1,
  type ReceiptV1,
} from "./types.js";
import { assertFailure, clientFor, extractFixture, jsonResponse, validRequest } from "./test_helpers.js";

function assertOutputKeys(data: unknown, count: number): void {
  const output = JSON.parse(stringifyJson(data)) as Record<string, unknown>;
  assert.equal(Object.keys(output).length, count);
  for (const key of Object.keys(output)) {
    assert.equal(key.toLowerCase().includes("future"), false);
    assert.equal(key.toLowerCase().includes("unknown"), false);
  }
}

test("receipt fixture maps exactly", async () => {
  const result = await extractFixture(TEMPLATE_RECEIPT_V1, "receipt_response.json");
  assert.equal(result.status, "succeeded");
  assert.equal(result.error, undefined);
  const receipt = result.data as ReceiptV1;
  assert.equal(receipt.merchant, "Example Cafe");
  assert.equal(receipt.date, "2026-12-10");
  assert.equal(receipt.currency, "USD");
  assert.equal(receipt.subtotal, "20.00");
  assert.equal(receipt.tax, "1.65");
  assert.equal(receipt.discount, "0");
  assert.equal(receipt.total, "21.65");
  assert.equal(receipt.tip, null);
  assert.equal(receipt.lineItems.length, 1);
  const item = receipt.lineItems[0];
  assert.ok(item);
  assert.equal(item.description, "Coffee");
  assert.equal(item.unitPrice, "3.50");
  assert.equal(item.total, "7.00");
  assert.equal(item.sku, "CF-1");
  assert.equal(item.quantity?.toString(), "2");
  assertOutputKeys(receipt, 9);
  assert.equal(Object.keys(item).length, 5);
});

test("invoice fixture maps exactly", async () => {
  const result = await extractFixture(TEMPLATE_INVOICE_V1, "invoice_response.json");
  const invoice = result.data as InvoiceV1;
  assert.equal(invoice.invoiceNumber, "INV-42");
  assert.equal(invoice.purchaseOrderNumber, "PO-7");
  assert.equal(invoice.vendor, "Example Supplier");
  assert.equal(invoice.date, "2026-12-01");
  assert.equal(invoice.dueDate, "2026-12-31");
  assert.equal(invoice.currency, "EUR");
  assert.equal(invoice.subtotal, "100.25");
  assert.equal(invoice.tax, "19.05");
  assert.equal(invoice.total, "119.30");
  assert.equal(invoice.lineItems.length, 1);
  const item = invoice.lineItems[0];
  assert.ok(item);
  assert.equal(item.quantity?.toString(), "1.5");
  assert.equal(item.unitPrice, "66.83");
  assert.equal(item.total, "100.25");
  assert.equal(item.sku, null);
  assertOutputKeys(invoice, 10);
});

test("delivery proof fixture maps exactly", async () => {
  const result = await extractFixture(TEMPLATE_DELIVERY_PROOF_V1, "delivery_proof_response.json");
  const delivery = result.data as DeliveryProofV1;
  assert.equal(delivery.deliveryDate, "2026-12-11");
  assert.equal(delivery.recipientName, "Ada Receiver");
  assert.equal(delivery.signatureName, "Ada Receiver");
  assert.equal(delivery.trackingNumber, "TRACK-9");
  assert.equal(delivery.deliveryStatus, "delivered");
  assert.equal(delivery.lineItems.length, 1);
  const item = delivery.lineItems[0];
  assert.ok(item);
  assert.equal(item.description, "Parcel");
  assert.equal(item.quantity?.toString(), "1");
  assert.equal(item.unitPrice, null);
  assert.equal(item.total, null);
  assertOutputKeys(delivery, 6);
});

for (const template of [TEMPLATE_RECEIPT_V1, TEMPLATE_INVOICE_V1, TEMPLATE_DELIVERY_PROOF_V1]) {
  test(`missing and null provider fields stay null with an empty item array: ${template}`, async () => {
    const { client } = clientFor(jsonResponse('{"id":1,"vendor":null,"total":null,"line_items":null}'));
    const request = validRequest();
    request.template = template;
    const result = await new Extractor(client).extract(request);
    assert.equal(result.status, "succeeded");
    const output = JSON.parse(stringifyJson(result.data)) as Record<string, unknown>;
    assert.deepEqual(output.lineItems, []);
    for (const [key, value] of Object.entries(output)) {
      if (key !== "lineItems") {
        assert.equal(value, null, key);
      }
    }
  });
}

test("validation failures never call the provider", async () => {
  const { client, calls } = clientFor(jsonResponse("{}"));
  const requests = [
    {
      request_id: "unknown",
      file_url: "https://example.com/document.pdf",
      template: "caller_blueprint",
    },
    { request_id: "missing-source", template: TEMPLATE_RECEIPT_V1 },
    {
      request_id: "bad-data",
      file_data: "invalid",
      file_name: "receipt.jpg",
      template: TEMPLATE_RECEIPT_V1,
    },
  ];
  for (const request of requests) {
    const result = await new Extractor(client).extract(request);
    assert.equal(result.status, "failed");
    assert.equal(result.error?.retryable, false);
  }
  assert.equal(calls.length, 0);
});

test("missing delivery blueprint is operational and never calls the provider", async () => {
  const { client, calls } = clientFor(jsonResponse("{}"), { deliveryProofBlueprint: "" });
  const request = validRequest();
  request.template = TEMPLATE_DELIVERY_PROOF_V1;
  const result = await new Extractor(client).extract(request);
  assertFailure(result, CODE_CONFIGURATION, true);
  assert.equal(calls.length, 0);
});

test("result error JSON contains only the public error contract", () => {
  const result = new Extractor(null).extract(validRequest());
  return Promise.resolve(result).then((resolved) => {
    const text = stringifyJson(resolved);
    assert.match(text, /"status":"failed"/u);
    assert.match(text, /"code":"configuration_failure"/u);
    assert.match(text, /"message":/u);
    assert.match(text, /"retryable":true/u);
    assert.equal(text.includes("cause"), false);
    assert.equal(text.includes("data"), false);
  });
});

test("numeric quantities preserve exact JSON number text", async () => {
  const body = '{"id":1,"line_items":[{"quantity":9007199254740993,"price":3.50,"total":1.2300e+2}]}';
  const { client } = clientFor(jsonResponse(body));
  const result = await new Extractor(client).extract(validRequest());
  const receipt = result.data as ReceiptV1;
  const item = receipt.lineItems[0];
  assert.ok(item);
  assert.equal(item.quantity?.toString(), "9007199254740993");
  assert.equal(item.unitPrice, "3.50");
  assert.equal(item.total, "1.2300e+2");
  const encoded = stringifyJson(result);
  assert.match(encoded, /"quantity":9007199254740993/u);
  assert.match(encoded, /"unitPrice":"3.50"/u);
  assert.match(encoded, /"total":"1.2300e\+2"/u);
});
