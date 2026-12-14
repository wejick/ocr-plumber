from __future__ import annotations

import json

import pytest

from ocr_plumber.extract import Extractor
from ocr_plumber.json import stringify_json
from ocr_plumber.types import (
    CODE_CONFIGURATION,
    CODE_NETWORK,
    DeliveryProofV1,
    InvoiceV1,
    ReceiptV1,
    RequestContext,
)
from ocr_plumber.veryfi import VeryfiResponse
from tests.helpers import FakeResponse, client_for, fixture, valid_request


def extract_fixture(template: str, name: str):
    client, transport = client_for(FakeResponse(fixture(name)))
    request = valid_request()
    request.template = template
    result = Extractor(client).extract(request)
    assert len(transport.calls) == 1
    return result


def output(value: object) -> dict[str, object]:
    decoded = json.loads(stringify_json(value))
    assert isinstance(decoded, dict)
    return decoded


def assert_fixed_keys(value: object, count: int) -> None:
    encoded = output(value)
    assert len(encoded) == count
    assert all("future" not in key.lower() and "unknown" not in key.lower() for key in encoded)


def test_receipt_fixture_maps_exactly() -> None:
    result = extract_fixture("receipt_v1", "receipt_response.json")
    assert result.status == "succeeded"
    assert result.error is None
    assert isinstance(result.data, ReceiptV1)
    receipt = result.data
    assert receipt.merchant == "Example Cafe"
    assert receipt.date == "2026-12-10"
    assert receipt.currency == "USD"
    assert receipt.subtotal == "20.00"
    assert receipt.tax == "1.65"
    assert receipt.discount == "0"
    assert receipt.total == "21.65"
    assert receipt.tip is None
    assert len(receipt.line_items) == 1
    item = receipt.line_items[0]
    assert item.description == "Coffee"
    assert item.unit_price == "3.50"
    assert item.total == "7.00"
    assert item.sku == "CF-1"
    assert str(item.quantity) == "2"
    assert_fixed_keys(receipt, 9)
    assert_fixed_keys(item, 5)


def test_invoice_fixture_maps_exactly() -> None:
    result = extract_fixture("invoice_v1", "invoice_response.json")
    assert isinstance(result.data, InvoiceV1)
    invoice = result.data
    assert invoice.invoice_number == "INV-42"
    assert invoice.purchase_order_number == "PO-7"
    assert invoice.vendor == "Example Supplier"
    assert invoice.date == "2026-12-01"
    assert invoice.due_date == "2026-12-31"
    assert invoice.currency == "EUR"
    assert invoice.subtotal == "100.25"
    assert invoice.tax == "19.05"
    assert invoice.total == "119.30"
    assert len(invoice.line_items) == 1
    item = invoice.line_items[0]
    assert str(item.quantity) == "1.5"
    assert item.unit_price == "66.83"
    assert item.total == "100.25"
    assert item.sku is None
    assert_fixed_keys(invoice, 10)


def test_delivery_proof_fixture_maps_exactly() -> None:
    result = extract_fixture("delivery_proof_v1", "delivery_proof_response.json")
    assert isinstance(result.data, DeliveryProofV1)
    delivery = result.data
    assert delivery.delivery_date == "2026-12-11"
    assert delivery.recipient_name == "Ada Receiver"
    assert delivery.signature_name == "Ada Receiver"
    assert delivery.tracking_number == "TRACK-9"
    assert delivery.delivery_status == "delivered"
    assert len(delivery.line_items) == 1
    item = delivery.line_items[0]
    assert item.description == "Parcel"
    assert str(item.quantity) == "1"
    assert item.unit_price is None
    assert item.total is None
    assert_fixed_keys(delivery, 6)


@pytest.mark.parametrize("template", ["receipt_v1", "invoice_v1", "delivery_proof_v1"])
def test_missing_and_null_fields_stay_null_with_empty_items(template: str) -> None:
    client, _ = client_for(FakeResponse('{"id":1,"vendor":null,"total":null,"line_items":null}'))
    request = valid_request()
    request.template = template
    result = Extractor(client).extract(request)
    assert result.status == "succeeded"
    encoded = output(result.data)
    assert encoded["lineItems"] == []
    assert all(value is None for key, value in encoded.items() if key != "lineItems")


def test_null_line_item_uses_null_fields() -> None:
    client, _ = client_for(FakeResponse('{"id":1,"line_items":[null]}'))
    result = Extractor(client).extract(valid_request())
    assert isinstance(result.data, ReceiptV1)
    item = output(result.data.line_items[0])
    assert set(item) == {"description", "quantity", "unitPrice", "total", "sku"}
    assert all(value is None for value in item.values())


def test_validation_failures_never_call_provider() -> None:
    client, transport = client_for(FakeResponse("{}"))
    requests = [valid_request()]
    requests[0].template = "caller_blueprint"
    missing_source = valid_request()
    missing_source.file_url = ""
    bad_data = valid_request()
    bad_data.file_url = ""
    bad_data.file_data = "invalid"
    bad_data.file_name = "receipt.jpg"
    requests.extend([missing_source, bad_data])
    for request in requests:
        result = Extractor(client).extract(request)
        assert result.status == "failed"
        assert result.error is not None
        assert result.error.retryable is False
    assert transport.calls == []


def test_missing_delivery_blueprint_is_operational_and_never_calls_provider() -> None:
    client, transport = client_for(FakeResponse("{}"), blueprint="")
    request = valid_request()
    request.template = "delivery_proof_v1"
    result = Extractor(client).extract(request)
    assert result.error is not None
    assert result.error.code == CODE_CONFIGURATION
    assert result.error.retryable is True
    assert transport.calls == []


def test_result_error_json_contains_only_public_contract() -> None:
    text = stringify_json(Extractor(None).extract(valid_request()))
    assert '"status":"failed"' in text
    assert '"code":"configuration_failure"' in text
    assert '"message":' in text
    assert '"retryable":true' in text
    assert "cause" not in text
    assert '"data"' not in text


def test_numeric_quantities_preserve_exact_json_number_text() -> None:
    body = '{"id":1,"line_items":[{"quantity":9007199254740993,"price":3.50,"total":1.2300e+2}]}'
    client, _ = client_for(FakeResponse(body))
    result = Extractor(client).extract(valid_request())
    assert isinstance(result.data, ReceiptV1)
    item = result.data.line_items[0]
    assert str(item.quantity) == "9007199254740993"
    assert item.unit_price == "3.50"
    assert item.total == "1.2300e+2"
    encoded = stringify_json(result)
    assert '"quantity":9007199254740993' in encoded
    assert '"unitPrice":"3.50"' in encoded
    assert '"total":"1.2300e+2"' in encoded


@pytest.mark.parametrize(
    "quantity",
    ["1.2300e+2", "0.000", "-0", "1E-10", "123456789012345678901234567890", "1e9999999999999999999999999999"],
)
def test_quantity_lexical_form_round_trips(quantity: str) -> None:
    client, _ = client_for(FakeResponse(f'{{"id":1,"line_items":[{{"quantity":{quantity}}}]}}'))
    result = Extractor(client).extract(valid_request())
    encoded = stringify_json(result)
    assert f'"quantity":{quantity}' in encoded


def test_extractor_forwards_cancellation_to_provider() -> None:
    client, transport = client_for(FakeResponse(fixture("receipt_response.json")))
    context = RequestContext()
    context.cancelled.set()
    result = Extractor(client).extract(valid_request(), context)
    assert result.error is not None
    assert result.error.code == CODE_NETWORK
    assert result.error.retryable is True
    assert transport.calls == []


def test_missing_client_is_retryable_configuration_failure() -> None:
    result = Extractor(None).extract(valid_request())
    assert result.error is not None
    assert result.error.code == CODE_CONFIGURATION
    assert result.error.retryable is True


def test_missing_document_payload_is_permanent_mapping_failure() -> None:
    client, _ = client_for(FakeResponse('{"id":1}'))
    original = client.process_document
    client.process_document = lambda request, context=None: VeryfiResponse(document_id=1)
    result = Extractor(client).extract(valid_request())
    assert result.error is not None
    assert result.error.code == "response_mapping_failed"
    client.process_document = original
