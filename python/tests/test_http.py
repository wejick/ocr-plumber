from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import asdict

import pytest

from ocr_plumber.errors import failure_result, success_result
from ocr_plumber.extract import Extractor
from ocr_plumber.http import MAX_HTTP_BODY_BYTES, HttpRequest, create_http_handler
from ocr_plumber.types import (
    CODE_INVALID_REQUEST,
    CODE_PROVIDER_UNAVAILABLE,
    ExtractionError,
    ExtractionRequest,
    RequestContext,
    Result,
)
from tests.helpers import FakeResponse, client_for, fixture, valid_request


class StubExtractor:
    def __init__(self, callback: Callable[[ExtractionRequest], Result]) -> None:
        self.callback = callback
        self.contexts: list[RequestContext | None] = []

    def extract(self, request: ExtractionRequest, context: RequestContext | None = None) -> Result:
        self.contexts.append(context)
        return self.callback(request)


def call(handler, body: str | bytes, content_type: str = "application/json"):
    encoded = body.encode("utf-8") if isinstance(body, str) else body
    return handler(
        HttpRequest(
            method="POST",
            raw_path="/v1/extractions",
            headers={"Content-Type": content_type},
            body=encoded,
        )
    )


def decoded_results(response) -> list[dict[str, object]]:
    value = json.loads(response.body)
    assert isinstance(value, list)
    return value


def test_http_batch_returns_ordered_independent_results() -> None:
    seen: list[str] = []

    def extract(request: ExtractionRequest) -> Result:
        seen.append(request.request_id)
        if request.template == "bad":
            return failure_result(request, ExtractionError(CODE_INVALID_REQUEST, "invalid item"))
        return success_result(request, {"id": request.request_id})

    handler = create_http_handler(StubExtractor(extract), 10)
    body = """[
      {"request_id":"one","file_url":"https://example.com/1.jpg","template":"receipt_v1"},
      {"request_id":"two","file_url":"https://example.com/2.jpg","template":"bad"},
      {"request_id":"three","file_url":"https://example.com/3.jpg","template":"invoice_v1"}
    ]"""
    response = call(handler, body, "application/json; charset=utf-8")
    assert response.status_code == 200
    results = decoded_results(response)
    assert [result["request_id"] for result in results] == ["one", "two", "three"]
    assert [result["status"] for result in results] == ["succeeded", "failed", "succeeded"]
    assert seen == ["one", "two", "three"]
    assert "data" not in results[1]
    assert response.body.endswith("\n")


def test_http_batch_integrates_with_veryfi_backend() -> None:
    client, transport = client_for(
        FakeResponse(fixture("receipt_response.json")),
        FakeResponse(fixture("invoice_response.json")),
    )
    handler = create_http_handler(Extractor(client), 2)
    body = """[
      {"request_id":"receipt","file_url":"https://example.com/receipt.jpg","template":"receipt_v1"},
      {"request_id":"invoice","file_url":"https://example.com/invoice.pdf","template":"invoice_v1"}
    ]"""
    response = call(handler, body)
    results = decoded_results(response)
    assert response.status_code == 200
    assert [result["status"] for result in results] == ["succeeded", "succeeded"]
    assert results[0]["data"]["merchant"] == "Example Cafe"
    assert results[1]["data"]["invoiceNumber"] == "INV-42"
    assert len(transport.calls) == 2


def test_http_null_provider_response_is_result_level_failure() -> None:
    client, _ = client_for(FakeResponse("null"))
    handler = create_http_handler(Extractor(client), 1)
    response = call(
        handler,
        '[{"request_id":"request","file_url":"https://example.com/receipt.jpg","template":"receipt_v1"}]',
    )
    results = decoded_results(response)
    assert response.status_code == 200
    assert results[0]["status"] == "failed"
    assert results[0]["error"]["code"] == CODE_PROVIDER_UNAVAILABLE


@pytest.mark.parametrize(
    ("body", "content_type"),
    [
        ("[]", "text/plain"),
        ("[", "application/json"),
        ("{}", "application/json"),
        ("null", "application/json"),
        ("[]", "application/json"),
        ("[] []", "application/json"),
        ("[] xyz", "application/json"),
        ('[{"request_id":"one","unexpected":true}]', "application/json"),
        ('[{"request_id":1}]', "application/json"),
        ("[1]", "application/json"),
        ('[{"request_id":"one"},{"request_id":"two"},{"request_id":"three"}]', "application/json"),
        ('[{"request_id":"same"},{"request_id":"same"}]', "application/json"),
        ("[NaN]", "application/json"),
    ],
)
def test_http_rejects_invalid_batch_envelopes(body: str, content_type: str) -> None:
    extractor = StubExtractor(lambda request: success_result(request, None))
    handler = create_http_handler(extractor, 2)
    response = call(handler, body, content_type)
    assert response.status_code == 400
    value = json.loads(response.body)
    assert value["error"]["code"] == CODE_INVALID_REQUEST
    assert value["error"]["retryable"] is False
    assert extractor.contexts == []


def test_http_trailing_json_has_specific_error() -> None:
    response = call(create_http_handler(None, 1), "[] []")
    assert "request body must contain only one JSON array" in response.body


def test_http_batch_body_limit() -> None:
    body = bytearray(MAX_HTTP_BODY_BYTES + 2)
    body[0] = ord("[")
    body[1] = ord("]")
    body[2:] = b" " * (len(body) - 2)
    response = call(create_http_handler(None, 1), bytes(body))
    assert response.status_code == 400


def test_http_routes_return_405_and_404() -> None:
    handler = create_http_handler(None, 1)
    method = handler(HttpRequest("GET", "/v1/extractions", {}, b""))
    assert method.status_code == 405
    assert method.headers["Allow"] == "POST"
    missing = handler(HttpRequest("POST", "/unknown", {}, b""))
    assert missing.status_code == 404
    assert missing.body == "404 page not found\n"


def test_http_request_field_matching_is_case_insensitive() -> None:
    extractor = StubExtractor(lambda request: success_result(request, None))
    response = call(create_http_handler(extractor), '[{"REQUEST_ID":"one","TEMPLATE":"receipt_v1"}]')
    assert response.status_code == 200


def test_http_media_type_is_case_insensitive() -> None:
    extractor = StubExtractor(lambda request: success_result(request, None))
    response = call(create_http_handler(extractor), '[{"request_id":"one"}]', " Application/JSON ; charset=utf-8")
    assert response.status_code == 200


def test_empty_request_ids_do_not_trigger_duplicate_detection() -> None:
    handler = create_http_handler(Extractor(None), 2)
    response = call(handler, '[{"template":"receipt_v1"},{"template":"receipt_v1"}]')
    results = decoded_results(response)
    assert response.status_code == 200
    assert len(results) == 2
    assert all(result["error"]["code"] == CODE_INVALID_REQUEST for result in results)


def test_null_extractor_produces_independent_configuration_failures() -> None:
    response = call(create_http_handler(None, 1), "[" + json.dumps(asdict(valid_request())) + "]")
    result = decoded_results(response)[0]
    assert result["error"]["code"] == "configuration_failure"
    assert result["error"]["retryable"] is True


def test_null_batch_item_gets_per_item_validation_failure() -> None:
    response = call(create_http_handler(Extractor(None), 1), "[null]")
    result = decoded_results(response)[0]
    assert result["request_id"] == ""
    assert result["error"]["code"] == CODE_INVALID_REQUEST


def test_extractor_exception_becomes_permanent_item_failure() -> None:
    def extract(request: ExtractionRequest) -> Result:
        raise OSError()

    response = call(create_http_handler(StubExtractor(extract), 1), "[" + json.dumps(asdict(valid_request())) + "]")
    result = decoded_results(response)[0]
    assert result["error"]["code"] == "response_mapping_failed"
    assert result["error"]["retryable"] is False


def test_http_invalid_utf8_inside_string_follows_item_validation() -> None:
    body = b'[{"request_id":"\xff","file_url":"https://example.com/receipt.jpg","template":"receipt_v1"}]'
    response = call(create_http_handler(Extractor(None), 1), body)
    assert response.status_code == 200
    result = decoded_results(response)[0]
    assert result["error"]["code"] == CODE_INVALID_REQUEST
