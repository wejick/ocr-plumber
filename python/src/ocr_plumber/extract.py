from __future__ import annotations

from typing import Protocol

from .errors import failure_result, mapping_failure, success_result
from .mappers import map_delivery_proof, map_invoice, map_receipt
from .types import (
    CODE_CONFIGURATION,
    CODE_UNKNOWN_TEMPLATE,
    TEMPLATE_DELIVERY_PROOF_V1,
    TEMPLATE_INVOICE_V1,
    TEMPLATE_RECEIPT_V1,
    ExtractionError,
    ExtractionRequest,
    RequestContext,
    Result,
)
from .validation import validate_extraction_request
from .veryfi import VeryfiResponse


class VeryfiClientLike(Protocol):
    delivery_proof_blueprint: str

    def process_document(self, request: ExtractionRequest, context: RequestContext | None = None) -> VeryfiResponse: ...

    def process_any_document(
        self,
        request: ExtractionRequest,
        blueprint_name: str,
        context: RequestContext | None = None,
    ) -> VeryfiResponse: ...


class ItemExtractor(Protocol):
    def extract(self, request: ExtractionRequest, context: RequestContext | None = None) -> Result: ...


class Extractor:
    def __init__(self, client: VeryfiClientLike | None) -> None:
        self.client = client

    def extract(self, request: ExtractionRequest, context: RequestContext | None = None) -> Result:
        try:
            validate_extraction_request(request)
        except Exception as error:
            return failure_result(request, error)
        if self.client is None:
            return failure_result(
                request,
                ExtractionError(CODE_CONFIGURATION, "Veryfi client is not configured", True),
            )
        try:
            if request.template in {TEMPLATE_RECEIPT_V1, TEMPLATE_INVOICE_V1}:
                response = self.client.process_document(request, context)
                if response.document is None:
                    return failure_result(request, mapping_missing_document())
                data = (
                    map_receipt(response.document)
                    if request.template == TEMPLATE_RECEIPT_V1
                    else map_invoice(response.document)
                )
                return success_result(request, data)
            if request.template == TEMPLATE_DELIVERY_PROOF_V1:
                if not self.client.delivery_proof_blueprint:
                    return failure_result(
                        request,
                        ExtractionError(
                            CODE_CONFIGURATION,
                            "delivery-proof Blueprint is not configured",
                            True,
                        ),
                    )
                response = self.client.process_any_document(
                    request,
                    self.client.delivery_proof_blueprint,
                    context,
                )
                if response.any_document is None:
                    return failure_result(request, mapping_missing_any_document())
                return success_result(request, map_delivery_proof(response.any_document))
            return failure_result(
                request,
                ExtractionError(CODE_UNKNOWN_TEMPLATE, "template is not supported"),
            )
        except Exception as error:
            return failure_result(request, error)


def mapping_missing_document() -> ExtractionError:
    return mapping_failure(ValueError())


def mapping_missing_any_document() -> ExtractionError:
    return mapping_failure(ValueError())
