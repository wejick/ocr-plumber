from __future__ import annotations

import base64
import binascii
import re
import unicodedata
from urllib.parse import urlsplit

from .types import (
    CODE_INVALID_REQUEST,
    CODE_UNKNOWN_TEMPLATE,
    SUPPORTED_TEMPLATES,
    ExtractionError,
    ExtractionRequest,
)

MINIMUM_FILE_BYTES = 250
MAXIMUM_FILE_BYTES = 20 << 20
_BASE64 = re.compile(r"^[A-Za-z0-9+/]*={0,2}$")
_BAD_ESCAPE = re.compile(r"%(?![0-9A-Fa-f]{2})")


def validate_extraction_request(request: ExtractionRequest) -> None:
    validate_request_id(request.request_id)
    if not (request.template or "").strip():
        raise ExtractionError(CODE_INVALID_REQUEST, "template is required")
    if request.template not in SUPPORTED_TEMPLATES:
        raise ExtractionError(CODE_UNKNOWN_TEMPLATE, "template is not supported")
    validate_document_source(request)


def validate_request_id(request_id: str) -> None:
    value = request_id or ""
    if not value.strip():
        raise ExtractionError(CODE_INVALID_REQUEST, "request_id is required")
    if len(value.encode("utf-8", errors="replace")) > 255:
        raise ExtractionError(CODE_INVALID_REQUEST, "request_id must not exceed 255 bytes")
    if value != value.strip():
        raise ExtractionError(CODE_INVALID_REQUEST, "request_id must not have surrounding whitespace")
    if any(ord(character) < 0x20 or ord(character) > 0x7E for character in value):
        raise ExtractionError(
            CODE_INVALID_REQUEST,
            "request_id must contain only header-safe ASCII characters",
        )


def validate_document_source(request: ExtractionRequest) -> None:
    file_url = request.file_url or ""
    file_data = request.file_data or ""
    has_url = bool(file_url.strip())
    has_data = bool(file_data.strip())
    if has_url == has_data:
        raise ExtractionError(CODE_INVALID_REQUEST, "exactly one of file_url or file_data is required")
    if has_url:
        _validate_file_url(file_url)
        return
    if not (request.file_name or "").strip():
        raise ExtractionError(CODE_INVALID_REQUEST, "file_name is required with file_data")
    if not valid_base64_document(file_data):
        raise ExtractionError(CODE_INVALID_REQUEST, "file_data must be valid non-empty base64")


def _validate_file_url(file_url: str) -> None:
    if any(unicodedata.category(character) == "Cc" for character in file_url):
        raise ExtractionError(CODE_INVALID_REQUEST, "file_url must not contain control characters")
    invalid_url = ExtractionError(CODE_INVALID_REQUEST, "file_url must be a valid HTTP or HTTPS URL")
    if file_url != file_url.strip() or " " in file_url or _BAD_ESCAPE.search(file_url):
        raise invalid_url
    try:
        parsed = urlsplit(file_url)
        _ = parsed.port
    except ValueError as error:
        raise invalid_url from error
    if not parsed.hostname or parsed.scheme.lower() not in {"http", "https"}:
        raise invalid_url
    authority_match = re.match(r"^[A-Za-z][A-Za-z0-9+.-]*://([^/?#]*)", file_url)
    authority = authority_match.group(1) if authority_match else ""
    if parsed.username is not None or parsed.password is not None or "@" in authority:
        raise ExtractionError(CODE_INVALID_REQUEST, "file_url must not contain credentials")


def valid_base64_document(data: str) -> bool:
    payload = data
    if data[:5].lower() == "data:":
        comma = data.find(",")
        if comma < 0 or ";base64" not in data[:comma].lower():
            return False
        payload = data[comma + 1 :]
    if not _BASE64.fullmatch(payload) or len(payload) % 4 != 0:
        return False
    estimated_size = len(payload) * 3 // 4
    if payload.endswith("=="):
        estimated_size -= 2
    elif payload.endswith("="):
        estimated_size -= 1
    if estimated_size < MINIMUM_FILE_BYTES or estimated_size > MAXIMUM_FILE_BYTES:
        return False
    try:
        decoded = base64.b64decode(payload, validate=True)
    except (binascii.Error, ValueError):
        return False
    return (
        base64.b64encode(decoded).decode("ascii") == payload
        and MINIMUM_FILE_BYTES <= len(decoded) <= MAXIMUM_FILE_BYTES
    )
