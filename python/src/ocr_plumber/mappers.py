from __future__ import annotations

import re
from dataclasses import dataclass
from decimal import Decimal

from .errors import ProviderDecodeError
from .json import JsonValue
from .numbers import ExactDecimal
from .types import DeliveryProofV1, InvoiceV1, LineItem, ReceiptV1

_DECIMAL = re.compile(r"^-?(0|[1-9][0-9]*)(\.[0-9]+)?([eE][+-]?[0-9]+)?$")
_INTEGER = re.compile(r"^-?(0|[1-9][0-9]*)$")


@dataclass(frozen=True, slots=True)
class DecimalValue:
    text: str


@dataclass(slots=True)
class VeryfiVendor:
    name: str | None


@dataclass(slots=True)
class VeryfiLineItem:
    description: str | None
    quantity: DecimalValue | None
    price: DecimalValue | None
    total: DecimalValue | None
    sku: str | None


@dataclass(slots=True)
class VeryfiDocument:
    id: int
    invoice_number: str | None
    purchase_order_number: str | None
    date: str | None
    due_date: str | None
    currency_code: str | None
    subtotal: DecimalValue | None
    tax: DecimalValue | None
    tip: DecimalValue | None
    discount: DecimalValue | None
    total: DecimalValue | None
    vendor: VeryfiVendor | None
    line_items: list[VeryfiLineItem] | None


@dataclass(slots=True)
class VeryfiAnyDocument:
    id: int
    delivery_date: str | None
    recipient_name: str | None
    signature_name: str | None
    tracking_number: str | None
    delivery_status: str | None
    line_items: list[VeryfiLineItem] | None


type ProviderValue = JsonValue


def decode_veryfi_document(value: ProviderValue) -> VeryfiDocument:
    record = _object_record(value)
    return VeryfiDocument(
        id=_provider_id(record.get("id")),
        invoice_number=_nullable_string(record.get("invoice_number"), "invoice_number"),
        purchase_order_number=_nullable_string(record.get("purchase_order_number"), "purchase_order_number"),
        date=_nullable_string(record.get("date"), "date"),
        due_date=_nullable_string(record.get("due_date"), "due_date"),
        currency_code=_nullable_string(record.get("currency_code"), "currency_code"),
        subtotal=_decimal_value(record.get("subtotal"), "subtotal"),
        tax=_decimal_value(record.get("tax"), "tax"),
        tip=_decimal_value(record.get("tip"), "tip"),
        discount=_decimal_value(record.get("discount"), "discount"),
        total=_decimal_value(record.get("total"), "total"),
        vendor=_vendor_value(record.get("vendor")),
        line_items=_provider_line_items(record.get("line_items")),
    )


def decode_veryfi_any_document(value: ProviderValue) -> VeryfiAnyDocument:
    record = _object_record(value)
    return VeryfiAnyDocument(
        id=_provider_id(record.get("id")),
        delivery_date=_nullable_string(record.get("delivery_date"), "delivery_date"),
        recipient_name=_nullable_string(record.get("recipient_name"), "recipient_name"),
        signature_name=_nullable_string(record.get("signature_name"), "signature_name"),
        tracking_number=_nullable_string(record.get("tracking_number"), "tracking_number"),
        delivery_status=_nullable_string(record.get("delivery_status"), "delivery_status"),
        line_items=_provider_line_items(record.get("line_items")),
    )


def map_receipt(document: VeryfiDocument) -> ReceiptV1:
    return ReceiptV1(
        merchant=document.vendor.name if document.vendor else None,
        date=document.date,
        currency=document.currency_code,
        subtotal=_decimal_string(document.subtotal),
        tax=_decimal_string(document.tax),
        tip=_decimal_string(document.tip),
        discount=_decimal_string(document.discount),
        total=_decimal_string(document.total),
        line_items=_map_line_items(document.line_items),
    )


def map_invoice(document: VeryfiDocument) -> InvoiceV1:
    return InvoiceV1(
        invoice_number=document.invoice_number,
        purchase_order_number=document.purchase_order_number,
        vendor=document.vendor.name if document.vendor else None,
        date=document.date,
        due_date=document.due_date,
        currency=document.currency_code,
        subtotal=_decimal_string(document.subtotal),
        tax=_decimal_string(document.tax),
        total=_decimal_string(document.total),
        line_items=_map_line_items(document.line_items),
    )


def map_delivery_proof(document: VeryfiAnyDocument) -> DeliveryProofV1:
    return DeliveryProofV1(
        delivery_date=document.delivery_date,
        recipient_name=document.recipient_name,
        signature_name=document.signature_name,
        tracking_number=document.tracking_number,
        delivery_status=document.delivery_status,
        line_items=_map_line_items(document.line_items),
    )


def _map_line_items(items: list[VeryfiLineItem] | None) -> list[LineItem]:
    return [
        LineItem(
            description=item.description,
            quantity=ExactDecimal(item.quantity.text) if item.quantity else None,
            unit_price=_decimal_string(item.price),
            total=_decimal_string(item.total),
            sku=item.sku,
        )
        for item in items or []
    ]


def _decimal_string(value: DecimalValue | None) -> str | None:
    return value.text if value else None


def _provider_line_items(value: ProviderValue | object) -> list[VeryfiLineItem] | None:
    if value is None:
        return None
    if not isinstance(value, list):
        raise ProviderDecodeError()
    items: list[VeryfiLineItem] = []
    for entry in value:
        item = {} if entry is None else _object_record(entry)
        items.append(
            VeryfiLineItem(
                description=_nullable_string(item.get("description"), "description"),
                quantity=_decimal_value(item.get("quantity"), "quantity"),
                price=_decimal_value(item.get("price"), "price"),
                total=_decimal_value(item.get("total"), "total"),
                sku=_nullable_string(item.get("sku"), "sku"),
            )
        )
    return items


def _vendor_value(value: ProviderValue | object) -> VeryfiVendor | None:
    if value is None:
        return None
    vendor = _object_record(value)
    return VeryfiVendor(name=_nullable_string(vendor.get("name"), "name"))


def _decimal_value(value: ProviderValue | object, field: str) -> DecimalValue | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, str | Decimal | int):
        raise ProviderDecodeError()
    text = value if isinstance(value, str) else str(value)
    if not _DECIMAL.fullmatch(text):
        raise ProviderDecodeError()
    return DecimalValue(text)


def _nullable_string(value: ProviderValue | object, field: str) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise ProviderDecodeError()
    return value


def _provider_id(value: ProviderValue | object) -> int:
    if value is None:
        return 0
    if isinstance(value, bool) or not isinstance(value, Decimal | int):
        raise ProviderDecodeError()
    text = str(value)
    if not _INTEGER.fullmatch(text):
        raise ProviderDecodeError()
    if len(text.lstrip("-")) > 19:
        raise ProviderDecodeError()
    document_id = int(text)
    if document_id < -(1 << 63) or document_id > (1 << 63) - 1:
        raise ProviderDecodeError()
    return document_id


def _object_record(value: ProviderValue | object) -> dict[str, ProviderValue]:
    if not isinstance(value, dict):
        raise ProviderDecodeError()
    return value
