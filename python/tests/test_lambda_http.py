from __future__ import annotations

import base64
import json

from ocr_plumber.errors import success_result
from ocr_plumber.http import HttpRequest, HttpResponse, create_http_handler
from ocr_plumber.lambda_http import FunctionUrlEvent, create_function_url_handler
from ocr_plumber.types import ExtractionRequest, RequestContext, Result

BODY = '[{"request_id":"request","file_url":"https://example.com/receipt.jpg","template":"receipt_v1"}]'


class ExtractorStub:
    def extract(self, request: ExtractionRequest, context: RequestContext | None = None) -> Result:
        return success_result(request, {"source": "lambda"})


def event() -> FunctionUrlEvent:
    return {
        "rawPath": "/v1/extractions",
        "rawQueryString": "",
        "headers": {"host": "example.com", "content-type": "application/json"},
        "body": BODY,
        "requestContext": {"http": {"method": "POST"}},
    }


def application():
    return create_http_handler(ExtractorStub(), 1)


def test_function_url_handler_adapts_http_batch() -> None:
    response = create_function_url_handler(application())(event())
    assert response["statusCode"] == 200
    assert response["headers"]["Content-Type"] == "application/json"
    results = json.loads(response["body"])
    assert results[0]["request_id"] == "request"
    assert results[0]["data"] == {"source": "lambda"}


def test_function_url_handler_decodes_base64_body() -> None:
    input_event = event()
    input_event["body"] = base64.b64encode(BODY.encode()).decode()
    input_event["isBase64Encoded"] = True
    response = create_function_url_handler(application())(input_event)
    assert response["statusCode"] == 200


def test_function_url_handler_accepts_crlf_in_base64() -> None:
    input_event = event()
    encoded = base64.b64encode(BODY.encode()).decode()
    input_event["body"] = encoded[:20] + "\r\n" + encoded[20:]
    input_event["isBase64Encoded"] = True
    response = create_function_url_handler(application())(input_event)
    assert response["statusCode"] == 200


def test_function_url_handler_rejects_invalid_base64_without_invoking_http() -> None:
    called = False

    def handler(request: HttpRequest) -> HttpResponse:
        nonlocal called
        called = True
        return HttpResponse(404, {}, "")

    input_event = event()
    input_event["body"] = "not-base64"
    input_event["isBase64Encoded"] = True
    response = create_function_url_handler(handler)(input_event)
    assert response["statusCode"] == 400
    assert response["body"] == "invalid base64 request body"
    assert response["headers"]["Content-Type"] == "text/plain"
    assert called is False


def test_function_url_omitted_body_follows_get_routing() -> None:
    input_event = event()
    del input_event["body"]
    input_event["requestContext"]["http"]["method"] = "GET"
    response = create_function_url_handler(application())(input_event)
    assert response["statusCode"] == 405


def test_function_url_omitted_body_follows_post_validation() -> None:
    input_event = event()
    del input_event["body"]
    response = create_function_url_handler(application())(input_event)
    assert response["statusCode"] == 400
    assert "valid JSON array" in response["body"]


def test_function_url_rejects_invalid_http_method() -> None:
    input_event = event()
    input_event["requestContext"]["http"]["method"] = "BAD METHOD"
    response = create_function_url_handler(application())(input_event)
    assert response["statusCode"] == 400
    assert response["body"] == "invalid HTTP request"
