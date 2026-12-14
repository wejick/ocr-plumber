from __future__ import annotations

import contextlib
import math
import re
import socket
import threading
import unicodedata
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Protocol, cast
from urllib.parse import urlsplit

import httpx

from .config import DEFAULT_VERYFI_BASE_URL
from .errors import mapping_failure
from .json import JsonValue, decode_json, stringify_json
from .mappers import (
    VeryfiAnyDocument,
    VeryfiDocument,
    decode_veryfi_any_document,
    decode_veryfi_document,
)
from .types import (
    CODE_CONFIGURATION,
    CODE_NETWORK,
    CODE_PROVIDER_OUTCOME_UNKNOWN,
    CODE_PROVIDER_REJECTED,
    CODE_PROVIDER_UNAVAILABLE,
    CODE_RATE_LIMITED,
    CODE_TIMEOUT,
    ExtractionError,
    ExtractionRequest,
    RequestContext,
)
from .validation import validate_document_source, validate_request_id

DOCUMENTS_PATH = "/api/v8/partner/documents/"
ANY_DOCUMENTS_PATH = "/api/v8/partner/any-documents/"
DEFAULT_CLIENT_TIMEOUT_MS = 120_000
DEFAULT_RESPONSE_BODY_LIMIT = 10 << 20
_BAD_ESCAPE = re.compile(r"%(?![0-9A-Fa-f]{2})")


class ResponseStream(Protocol):
    status: int

    def read(self, size: int = -1) -> bytes: ...

    def close(self) -> None: ...


class Transport(Protocol):
    def open(self, request: urllib.request.Request, timeout: float) -> ResponseStream: ...


@dataclass(frozen=True, slots=True)
class VeryfiConfig:
    api_key: str
    client_id: str
    base_url: str = ""
    delivery_proof_blueprint: str = ""
    transport: Transport | None = None
    timeout_ms: int | float = 0
    max_response_bytes: int = 0


@dataclass(slots=True)
class VeryfiResponse:
    document_id: int
    document: VeryfiDocument | None = None
    any_document: VeryfiAnyDocument | None = None


class _HttpxResponseStream:
    def __init__(self, response: httpx.Response) -> None:
        self._response = response
        self.status = response.status_code
        self._buffer: bytes | None = None
        self._offset = 0

    def read(self, size: int = -1) -> bytes:
        if self._buffer is None:
            self._buffer = self._response.read()
        if size < 0:
            chunk = self._buffer[self._offset :]
            self._offset = len(self._buffer)
            return chunk
        chunk = self._buffer[self._offset : self._offset + size]
        self._offset += len(chunk)
        return chunk

    def close(self) -> None:
        self._response.close()


class _HttpxTransport:
    def __init__(self) -> None:
        self._client = httpx.Client()

    def open(self, request: urllib.request.Request, timeout: float) -> ResponseStream:
        content = request.data
        content_bytes: bytes | None = None
        if isinstance(content, str):
            content_bytes = content.encode("utf-8")
        elif content is not None:
            content_bytes = cast(bytes, content)
        httpx_request = httpx.Request(
            request.method or "POST",
            request.full_url,
            headers=dict(request.header_items()),
            content=content_bytes,
            extensions={"timeout": httpx.Timeout(timeout).as_dict()},
        )
        response = self._client.send(httpx_request, stream=True, follow_redirects=True)
        return _HttpxResponseStream(response)


class VeryfiClient:
    def __init__(self, config: VeryfiConfig) -> None:
        if not config.client_id.strip():
            raise ExtractionError(CODE_CONFIGURATION, "Veryfi Client-Id is required", True)
        if not config.api_key.strip():
            raise ExtractionError(CODE_CONFIGURATION, "Veryfi Bearer API key is required", True)
        configured_base_url = config.base_url or DEFAULT_VERYFI_BASE_URL
        self._validate_base_url(configured_base_url)
        if (
            not math.isfinite(config.timeout_ms)
            or config.timeout_ms < 0
            or isinstance(config.max_response_bytes, bool)
            or not isinstance(config.max_response_bytes, int)
            or config.max_response_bytes < 0
        ):
            raise ExtractionError(CODE_CONFIGURATION, "Veryfi client limits are invalid", True)
        self.api_key = config.api_key
        self.client_id = config.client_id
        self.base_url = configured_base_url.rstrip("/")
        self.delivery_proof_blueprint = config.delivery_proof_blueprint
        self.transport = config.transport or _HttpxTransport()
        self.timeout_ms = config.timeout_ms or DEFAULT_CLIENT_TIMEOUT_MS
        self.max_response_bytes = config.max_response_bytes or DEFAULT_RESPONSE_BODY_LIMIT

    @staticmethod
    def _validate_base_url(value: str) -> None:
        failure = ExtractionError(CODE_CONFIGURATION, "Veryfi base URL is invalid", True)
        try:
            parsed = urlsplit(value)
            _ = parsed.port
        except ValueError as error:
            raise failure from error
        if (
            value != value.strip()
            or any(unicodedata.category(character) == "Cc" for character in value)
            or " " in value
            or _BAD_ESCAPE.search(value)
            or not parsed.hostname
            or parsed.scheme.lower() not in {"http", "https"}
        ):
            raise failure

    def process_document(self, request: ExtractionRequest, context: RequestContext | None = None) -> VeryfiResponse:
        validate_request_id(request.request_id)
        validate_document_source(request)
        payload = self._source_payload(request)
        payload["external_id"] = request.request_id
        payload["confidence_details"] = False
        body = self._post(DOCUMENTS_PATH, payload, request.request_id, False, context)
        value = _decode_provider_response(body, False)
        try:
            document = decode_veryfi_document(value)
            if document.id <= 0:
                raise _invalid_provider_response(False)
            return VeryfiResponse(document_id=document.id, document=document)
        except ExtractionError:
            raise
        except (TypeError, ValueError, OverflowError) as error:
            raise mapping_failure(error) from error

    def process_any_document(
        self,
        request: ExtractionRequest,
        blueprint_name: str,
        context: RequestContext | None = None,
    ) -> VeryfiResponse:
        validate_request_id(request.request_id)
        validate_document_source(request)
        if not blueprint_name.strip():
            raise ExtractionError(CODE_CONFIGURATION, "AnyDocs Blueprint is not configured", True)
        payload = self._source_payload(request)
        payload["blueprint_name"] = blueprint_name
        body = self._post(ANY_DOCUMENTS_PATH, payload, "", True, context)
        value = _decode_provider_response(body, True)
        try:
            document = decode_veryfi_any_document(value)
            if document.id <= 0:
                raise _invalid_provider_response(True)
            return VeryfiResponse(document_id=document.id, any_document=document)
        except ExtractionError:
            raise
        except (TypeError, ValueError, OverflowError) as error:
            raise mapping_failure(error) from error

    @staticmethod
    def _source_payload(request: ExtractionRequest) -> dict[str, object]:
        payload: dict[str, object] = {}
        if request.file_url:
            payload["file_url"] = request.file_url
        if request.file_data:
            payload["file_data"] = request.file_data
        if request.file_name:
            payload["file_name"] = request.file_name
        return payload

    def _post(
        self,
        path: str,
        payload: dict[str, object],
        idempotency_key: str,
        any_document: bool,
        context: RequestContext | None,
    ) -> bytes:
        _raise_if_cancelled(context, any_document)
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Client-Id": self.client_id,
            "Content-Type": "application/json",
            "Accept": "application/json",
        }
        if idempotency_key:
            headers["Idempotency-Key"] = idempotency_key
        request = urllib.request.Request(
            self.base_url + path,
            data=stringify_json(payload).encode("utf-8"),
            headers=headers,
            method="POST",
        )
        timeout = max(0.001, self.timeout_ms / 1000)
        try:
            response = self.transport.open(request, timeout)
        except urllib.error.HTTPError as error:
            with contextlib.suppress(Exception):
                error.read(self.max_response_bytes)
            error.close()
            raise classify_http_error(error.code, any_document) from None
        except Exception as error:
            raise classify_transport_error(error, any_document) from error
        done = threading.Event()
        watcher = _start_cancellation_watcher(response, context, done)
        try:
            _raise_if_cancelled(context, any_document)
            status = response.status
            if status < 200 or status >= 300:
                with contextlib.suppress(Exception):
                    response.read(self.max_response_bytes)
                _raise_if_cancelled(context, any_document)
                raise classify_http_error(status, any_document)
            try:
                body = response.read(self.max_response_bytes + 1)
            except Exception as error:
                if context is not None and context.cancelled.is_set():
                    raise _cancelled_error(any_document, error) from error
                raise classify_transport_error(error, any_document) from error
            _raise_if_cancelled(context, any_document)
            if len(body) > self.max_response_bytes:
                raise _invalid_provider_response(any_document)
            return body
        finally:
            done.set()
            if watcher is not None:
                watcher.join(timeout=0.1)
            with contextlib.suppress(Exception):
                response.close()


def _start_cancellation_watcher(
    response: ResponseStream,
    context: RequestContext | None,
    done: threading.Event,
) -> threading.Thread | None:
    if context is None:
        return None

    def watch() -> None:
        while not done.wait(0.01):
            if context.cancelled.is_set():
                with contextlib.suppress(Exception):
                    response.close()
                return

    watcher = threading.Thread(target=watch, daemon=True)
    watcher.start()
    return watcher


def _raise_if_cancelled(context: RequestContext | None, any_document: bool) -> None:
    if context is not None and context.cancelled.is_set():
        raise _cancelled_error(any_document)


def _cancelled_error(any_document: bool, cause: BaseException | None = None) -> ExtractionError:
    if any_document:
        return _invalid_provider_response(True, cause)
    return ExtractionError(CODE_NETWORK, "Veryfi request was cancelled", True, cause)


def _decode_provider_response(body: bytes, any_document: bool) -> JsonValue:
    try:
        value = decode_json(body.decode("utf-8", errors="replace"))
    except (UnicodeDecodeError, ValueError, TypeError) as error:
        raise _invalid_provider_response(any_document, error) from error
    if value is None:
        raise _invalid_provider_response(any_document)
    return value


def _invalid_provider_response(any_document: bool, cause: BaseException | None = None) -> ExtractionError:
    if any_document:
        return ExtractionError(
            CODE_PROVIDER_OUTCOME_UNKNOWN,
            "AnyDocs request outcome is unknown; manual reconciliation is required",
            cause=cause,
        )
    return ExtractionError(
        CODE_PROVIDER_UNAVAILABLE,
        "Veryfi returned an invalid success response",
        True,
        cause,
    )


def classify_http_error(status: int, any_document: bool) -> ExtractionError:
    if any_document and (status == 499 or 500 <= status <= 599):
        return _invalid_provider_response(True)
    if status in {400, 413}:
        return ExtractionError(CODE_PROVIDER_REJECTED, "Veryfi rejected the document")
    if status in {401, 403}:
        return ExtractionError(
            CODE_CONFIGURATION,
            "Veryfi authentication or authorization failed",
            True,
        )
    if status == 499:
        return ExtractionError(CODE_NETWORK, "Veryfi request was interrupted", True)
    if status == 429:
        return ExtractionError(CODE_RATE_LIMITED, "Veryfi rate limit exceeded", True)
    if 500 <= status <= 599:
        return ExtractionError(CODE_PROVIDER_UNAVAILABLE, "Veryfi service is unavailable", True)
    return ExtractionError(CODE_PROVIDER_REJECTED, "Veryfi rejected the request")


def classify_transport_error(error: BaseException, any_document: bool) -> ExtractionError:
    if any_document:
        return _invalid_provider_response(True, error)
    reason = error.reason if isinstance(error, urllib.error.URLError) else error
    if isinstance(reason, httpx.TimeoutException | TimeoutError | socket.timeout):
        return ExtractionError(CODE_TIMEOUT, "Document extraction timed out", True, error)
    return ExtractionError(CODE_NETWORK, "Veryfi request failed", True, error)
