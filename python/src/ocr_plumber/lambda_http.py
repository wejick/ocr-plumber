from __future__ import annotations

import base64
import binascii
import re
from collections.abc import Callable
from typing import NotRequired, TypedDict

from .errors import Base64DecodeError
from .http import HttpHandler, HttpRequest
from .types import RequestContext

_METHOD = re.compile(r"^[!#$%&'*+\-.^_`|~0-9A-Za-z]+$")
_BASE64 = re.compile(r"^[A-Za-z0-9+/]*={0,2}$")


class FunctionUrlEvent(TypedDict):
    rawPath: str
    rawQueryString: NotRequired[str]
    headers: dict[str, str]
    body: NotRequired[str | None]
    isBase64Encoded: NotRequired[bool]
    requestContext: dict[str, dict[str, str]]


class FunctionUrlResponse(TypedDict):
    statusCode: int
    headers: dict[str, str]
    body: str


FunctionUrlHandler = Callable[[FunctionUrlEvent, RequestContext | None], FunctionUrlResponse]


def decode_lambda_base64(value: str) -> bytes:
    payload = value.replace("\r", "").replace("\n", "")
    if not _BASE64.fullmatch(payload) or len(payload) % 4:
        raise Base64DecodeError()
    try:
        return base64.b64decode(payload, validate=True)
    except (binascii.Error, ValueError) as error:
        raise Base64DecodeError() from error


def create_function_url_handler(handler: HttpHandler) -> FunctionUrlHandler:
    def handle(event: FunctionUrlEvent, context: RequestContext | None = None) -> FunctionUrlResponse:
        encoded_body = event.get("body") or ""
        if event.get("isBase64Encoded") is True:
            try:
                body = decode_lambda_base64(encoded_body)
            except ValueError:
                return _function_url_error("invalid base64 request body")
        else:
            body = encoded_body.encode("utf-8")
        request_context = event.get("requestContext", {})
        method = request_context.get("http", {}).get("method", "")
        if not _METHOD.fullmatch(method):
            return _function_url_error("invalid HTTP request")
        response = handler(
            HttpRequest(
                method=method,
                raw_path=event["rawPath"],
                headers=event.get("headers", {}),
                body=body,
                context=context or RequestContext(),
            )
        )
        return {
            "statusCode": response.status_code,
            "headers": response.headers,
            "body": response.body,
        }

    return handle


def _function_url_error(message: str) -> FunctionUrlResponse:
    return {"statusCode": 400, "headers": {"Content-Type": "text/plain"}, "body": message}
