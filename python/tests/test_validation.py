from __future__ import annotations

from collections.abc import Callable

import pytest

from ocr_plumber.types import CODE_INVALID_REQUEST, CODE_UNKNOWN_TEMPLATE, ExtractionError, ExtractionRequest
from ocr_plumber.validation import (
    MAXIMUM_FILE_BYTES,
    MINIMUM_FILE_BYTES,
    validate_extraction_request,
)
from tests.helpers import valid_file_data, valid_request


@pytest.mark.parametrize(
    ("mutate", "code"),
    [
        (lambda request: setattr(request, "request_id", ""), CODE_INVALID_REQUEST),
        (lambda request: setattr(request, "request_id", " \t "), CODE_INVALID_REQUEST),
        (lambda request: setattr(request, "request_id", "a" * 256), CODE_INVALID_REQUEST),
        (lambda request: setattr(request, "request_id", "request\r\ninjected"), CODE_INVALID_REQUEST),
        (lambda request: setattr(request, "request_id", "request-✓"), CODE_INVALID_REQUEST),
        (lambda request: setattr(request, "request_id", "request-\ud800"), CODE_INVALID_REQUEST),
        (lambda request: setattr(request, "request_id", " request-1"), CODE_INVALID_REQUEST),
        (lambda request: setattr(request, "template", ""), CODE_INVALID_REQUEST),
        (lambda request: setattr(request, "template", "arbitrary_blueprint"), CODE_UNKNOWN_TEMPLATE),
        (lambda request: setattr(request, "file_url", ""), CODE_INVALID_REQUEST),
        (lambda request: setattr(request, "file_url", "file:///receipt.jpg"), CODE_INVALID_REQUEST),
        (
            lambda request: setattr(request, "file_url", "https://user:password@example.com/receipt.jpg"),
            CODE_INVALID_REQUEST,
        ),
        (lambda request: setattr(request, "file_url", "https://@example.com/receipt.jpg"), CODE_INVALID_REQUEST),
        (lambda request: setattr(request, "file_url", "https://example.com/a file.jpg"), CODE_INVALID_REQUEST),
        (lambda request: setattr(request, "file_url", "https://example.com/receipt.jpg\n"), CODE_INVALID_REQUEST),
        (lambda request: setattr(request, "file_url", "https://example.com/%zz"), CODE_INVALID_REQUEST),
        (lambda request: setattr(request, "file_url", "https://example.com:bad/a"), CODE_INVALID_REQUEST),
    ],
)
def test_validation_rejects_requests(mutate: Callable[[ExtractionRequest], object], code: str) -> None:
    request = valid_request()
    mutate(request)
    with pytest.raises(ExtractionError) as captured:
        validate_extraction_request(request)
    assert captured.value.code == code
    assert captured.value.retryable is False


def test_validation_rejects_both_sources() -> None:
    request = valid_request()
    request.file_data = valid_file_data()
    request.file_name = "receipt.jpg"
    with pytest.raises(ExtractionError, match="exactly one"):
        validate_extraction_request(request)


@pytest.mark.parametrize(
    "data",
    [
        "not base64!",
        "Zh==",
        valid_file_data() + "\n",
        valid_file_data(MINIMUM_FILE_BYTES - 1),
        "data:image/png;base64",
        "data:image/png;base64;base64," + valid_file_data() + "====",
    ],
)
def test_validation_rejects_invalid_file_data(data: str) -> None:
    request = valid_request()
    request.file_url = ""
    request.file_data = data
    request.file_name = "receipt.jpg"
    with pytest.raises(ExtractionError, match="base64"):
        validate_extraction_request(request)


def test_validation_rejects_oversized_file_without_decoding() -> None:
    request = valid_request()
    request.file_url = ""
    request.file_data = valid_file_data(MAXIMUM_FILE_BYTES + 1)
    request.file_name = "receipt.jpg"
    with pytest.raises(ExtractionError):
        validate_extraction_request(request)


def test_validation_requires_file_name() -> None:
    request = valid_request()
    request.file_url = ""
    request.file_data = valid_file_data()
    with pytest.raises(ExtractionError, match="file_name"):
        validate_extraction_request(request)


@pytest.mark.parametrize("template", ["receipt_v1", "invoice_v1", "delivery_proof_v1"])
def test_validation_accepts_templates(template: str) -> None:
    request = valid_request()
    request.template = template
    validate_extraction_request(request)


def test_validation_accepts_sources_and_limits() -> None:
    request = valid_request()
    request.file_url = ""
    request.file_data = valid_file_data()
    request.file_name = "receipt.pdf"
    validate_extraction_request(request)
    request.file_data = valid_file_data(MAXIMUM_FILE_BYTES)
    validate_extraction_request(request)
    request.file_data = "data:image/png;base64," + valid_file_data()
    validate_extraction_request(request)
    request.request_id = "x" * 255
    validate_extraction_request(request)
