from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field

from .config import DEFAULT_HTTP_BATCH_LIMIT
from .errors import RequestDecodeError, RequestFieldError, TrailingRequestError
from .extract import ItemExtractor
from .json import JsonValue, json_decoder, stringify_json
from .observability import Observability, extract_with_observability
from .types import CODE_INVALID_REQUEST, ExtractionRequest, RequestContext

MAX_HTTP_BODY_BYTES = 29 << 20
_REQUEST_FIELDS = frozenset({"request_id", "file_url", "file_data", "file_name", "template"})


@dataclass(slots=True)
class HttpRequest:
    method: str
    raw_path: str
    headers: Mapping[str, str]
    body: bytes
    context: RequestContext = field(default_factory=RequestContext)


@dataclass(slots=True)
class HttpResponse:
    status_code: int
    headers: dict[str, str]
    body: str


HttpHandler = Callable[[HttpRequest], HttpResponse]


def create_http_handler(
    extractor: ItemExtractor | None,
    batch_limit: int = DEFAULT_HTTP_BATCH_LIMIT,
    observability: Observability | None = None,
) -> HttpHandler:
    limit = (
        batch_limit
        if isinstance(batch_limit, int) and not isinstance(batch_limit, bool) and batch_limit >= 1
        else DEFAULT_HTTP_BATCH_LIMIT
    )

    def handle(request: HttpRequest) -> HttpResponse:
        if request.raw_path != "/v1/extractions":
            return _plain_response(404, "404 page not found\n")
        if request.method != "POST":
            response = _plain_response(405, "Method Not Allowed\n")
            response.headers["Allow"] = "POST"
            return response
        content_type = _header(request.headers, "content-type") or ""
        media_type = content_type.split(";", 1)[0].strip()
        if media_type.lower() != "application/json":
            return _batch_error("Content-Type must be application/json")
        if len(request.body) > MAX_HTTP_BODY_BYTES:
            return _batch_error("request body must be a valid JSON array")
        try:
            requests = decode_batch(request.body.decode("utf-8", errors="replace"))
        except (UnicodeDecodeError, ValueError, TypeError) as error:
            return _batch_error(str(error))
        if not requests:
            return _batch_error("batch must not be null or empty")
        if len(requests) > limit:
            return _batch_error("batch exceeds the configured limit")
        seen: set[str] = set()
        for item in requests:
            if not item.request_id:
                continue
            if item.request_id in seen:
                return _batch_error("request_id values must be unique within a batch")
            seen.add(item.request_id)
        results = [
            extract_with_observability(
                extractor,
                item,
                "http",
                request.context,
                observability,
            )
            for item in requests
        ]
        return HttpResponse(200, {"Content-Type": "application/json"}, stringify_json(results) + "\n")

    return handle


def decode_batch(body: str) -> list[ExtractionRequest]:
    try:
        value, position = _first_json_value(body)
    except (ValueError, TypeError) as error:
        raise RequestDecodeError() from error
    if value is not None and not isinstance(value, list):
        raise RequestDecodeError()
    try:
        requests = [decode_extraction_request(entry) for entry in value or []]
    except (TypeError, ValueError) as error:
        raise RequestDecodeError() from error
    if body[position:].strip(" \t\r\n"):
        raise TrailingRequestError()
    return requests


def decode_extraction_request(value: JsonValue) -> ExtractionRequest:
    if value is None:
        return ExtractionRequest()
    if not isinstance(value, dict):
        raise RequestFieldError()
    decoded: dict[str, str] = {
        "request_id": "",
        "file_url": "",
        "file_data": "",
        "file_name": "",
        "template": "",
    }
    for key, field_value in value.items():
        normalized = key.lower()
        if normalized not in _REQUEST_FIELDS:
            raise RequestFieldError()
        if field_value is None:
            decoded[normalized] = ""
        elif isinstance(field_value, str):
            decoded[normalized] = field_value
        else:
            raise RequestFieldError()
    return ExtractionRequest(**decoded)


def _first_json_value(body: str) -> tuple[JsonValue, int]:
    start = len(body) - len(body.lstrip(" \t\r\n"))
    if start == len(body):
        raise RequestDecodeError()
    value, end = json_decoder().raw_decode(body, start)
    return value, end


def _batch_error(message: str) -> HttpResponse:
    body = {
        "error": {
            "code": CODE_INVALID_REQUEST,
            "message": message,
            "retryable": False,
        }
    }
    return HttpResponse(400, {"Content-Type": "application/json"}, stringify_json(body) + "\n")


def _plain_response(status_code: int, body: str) -> HttpResponse:
    return HttpResponse(
        status_code,
        {"Content-Type": "text/plain; charset=utf-8"},
        body,
    )


def _header(headers: Mapping[str, str], name: str) -> str | None:
    for key, value in headers.items():
        if key.lower() == name:
            return value
    return None
