from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal
from threading import Event
from typing import Final, Literal

type Template = Literal["receipt_v1", "invoice_v1", "delivery_proof_v1"]
type ResultStatus = Literal["succeeded", "failed"]
type ErrorCode = Literal[
    "invalid_request",
    "unknown_template",
    "provider_rejected",
    "configuration_failure",
    "veryfi_rate_limited",
    "veryfi_unavailable",
    "veryfi_timeout",
    "veryfi_network",
    "provider_outcome_unknown",
    "response_mapping_failed",
]

TEMPLATE_RECEIPT_V1: Final[Template] = "receipt_v1"
TEMPLATE_INVOICE_V1: Final[Template] = "invoice_v1"
TEMPLATE_DELIVERY_PROOF_V1: Final[Template] = "delivery_proof_v1"
SUPPORTED_TEMPLATES: Final[frozenset[str]] = frozenset(
    {TEMPLATE_RECEIPT_V1, TEMPLATE_INVOICE_V1, TEMPLATE_DELIVERY_PROOF_V1}
)
STATUS_SUCCEEDED: Final[ResultStatus] = "succeeded"
STATUS_FAILED: Final[ResultStatus] = "failed"
CODE_INVALID_REQUEST: Final[ErrorCode] = "invalid_request"
CODE_UNKNOWN_TEMPLATE: Final[ErrorCode] = "unknown_template"
CODE_PROVIDER_REJECTED: Final[ErrorCode] = "provider_rejected"
CODE_CONFIGURATION: Final[ErrorCode] = "configuration_failure"
CODE_RATE_LIMITED: Final[ErrorCode] = "veryfi_rate_limited"
CODE_PROVIDER_UNAVAILABLE: Final[ErrorCode] = "veryfi_unavailable"
CODE_TIMEOUT: Final[ErrorCode] = "veryfi_timeout"
CODE_NETWORK: Final[ErrorCode] = "veryfi_network"
CODE_PROVIDER_OUTCOME_UNKNOWN: Final[ErrorCode] = "provider_outcome_unknown"
CODE_MAPPING_FAILED: Final[ErrorCode] = "response_mapping_failed"


@dataclass(slots=True)
class ExtractionRequest:
    request_id: str = ""
    file_url: str = ""
    file_data: str = ""
    file_name: str = ""
    template: str = ""


@dataclass(eq=False, slots=True)
class ExtractionError(Exception):
    code: ErrorCode
    message: str
    retryable: bool = False
    cause: BaseException | None = field(default=None, repr=False, metadata={"json_exclude": True})

    def __post_init__(self) -> None:
        super().__init__(self.message)

    def __str__(self) -> str:
        return self.message


@dataclass(slots=True)
class LineItem:
    description: str | None = None
    quantity: Decimal | int | None = None
    unit_price: str | None = field(default=None, metadata={"json_name": "unitPrice"})
    total: str | None = None
    sku: str | None = None


@dataclass(slots=True)
class ReceiptV1:
    merchant: str | None = None
    date: str | None = None
    currency: str | None = None
    subtotal: str | None = None
    tax: str | None = None
    tip: str | None = None
    discount: str | None = None
    total: str | None = None
    line_items: list[LineItem] = field(default_factory=list, metadata={"json_name": "lineItems"})


@dataclass(slots=True)
class InvoiceV1:
    invoice_number: str | None = field(default=None, metadata={"json_name": "invoiceNumber"})
    purchase_order_number: str | None = field(default=None, metadata={"json_name": "purchaseOrderNumber"})
    vendor: str | None = None
    date: str | None = None
    due_date: str | None = field(default=None, metadata={"json_name": "dueDate"})
    currency: str | None = None
    subtotal: str | None = None
    tax: str | None = None
    total: str | None = None
    line_items: list[LineItem] = field(default_factory=list, metadata={"json_name": "lineItems"})


@dataclass(slots=True)
class DeliveryProofV1:
    delivery_date: str | None = field(default=None, metadata={"json_name": "deliveryDate"})
    recipient_name: str | None = field(default=None, metadata={"json_name": "recipientName"})
    signature_name: str | None = field(default=None, metadata={"json_name": "signatureName"})
    tracking_number: str | None = field(default=None, metadata={"json_name": "trackingNumber"})
    delivery_status: str | None = field(default=None, metadata={"json_name": "deliveryStatus"})
    line_items: list[LineItem] = field(default_factory=list, metadata={"json_name": "lineItems"})


type ExtractionData = ReceiptV1 | InvoiceV1 | DeliveryProofV1


@dataclass(slots=True)
class RequestContext:
    cancelled: Event = field(default_factory=Event, repr=False)


@dataclass(slots=True)
class Result:
    request_id: str
    status: ResultStatus
    template: str
    data: ExtractionData | dict[str, object] | None = field(default=None, metadata={"json_omit_none": True})
    error: ExtractionError | None = field(default=None, metadata={"json_omit_none": True})
