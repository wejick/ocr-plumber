from __future__ import annotations

import json
import threading
import urllib.error
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from ocr_plumber.extract import Extractor
from ocr_plumber.types import (
    CODE_CONFIGURATION,
    CODE_MAPPING_FAILED,
    CODE_NETWORK,
    CODE_PROVIDER_OUTCOME_UNKNOWN,
    CODE_PROVIDER_REJECTED,
    CODE_PROVIDER_UNAVAILABLE,
    CODE_RATE_LIMITED,
    CODE_TIMEOUT,
    ExtractionError,
    RequestContext,
)
from ocr_plumber.veryfi import (
    ANY_DOCUMENTS_PATH,
    DEFAULT_CLIENT_TIMEOUT_MS,
    DEFAULT_RESPONSE_BODY_LIMIT,
    DOCUMENTS_PATH,
    VeryfiClient,
    VeryfiConfig,
)
from tests.helpers import FakeResponse, client_for, fixture, valid_file_data, valid_request


def sent_headers(transport_call) -> dict[str, str]:
    return {name.lower(): value for name, value in transport_call.request.header_items()}


def sent_payload(transport_call) -> dict[str, object]:
    data = transport_call.request.data
    assert isinstance(data, bytes)
    value = json.loads(data)
    assert isinstance(value, dict)
    return value


def assert_failure(result, code: str, retryable: bool) -> None:
    assert result.status == "failed"
    assert result.data is None
    assert result.error is not None
    assert result.error.code == code
    assert result.error.retryable == retryable


def test_process_document_sends_exact_provider_request() -> None:
    client, transport = client_for(FakeResponse(fixture("receipt_response.json")))
    request = valid_request()
    request.file_name = "receipt.jpg"
    response = client.process_document(request)
    assert response.document_id == 101
    assert len(transport.calls) == 1
    call = transport.calls[0]
    assert call.request.full_url == f"https://veryfi.invalid{DOCUMENTS_PATH}"
    assert call.request.get_method() == "POST"
    headers = sent_headers(call)
    assert headers["authorization"] == "Bearer test-api-key"
    assert headers["client-id"] == "test-client-id"
    assert headers["idempotency-key"] == "request-1"
    assert headers["content-type"] == "application/json"
    assert headers["accept"] == "application/json"
    assert "x-veryfi-request-signature" not in headers
    assert "x-veryfi-request-timestamp" not in headers
    assert sent_payload(call) == {
        "file_url": "https://example.com/receipt.jpg",
        "file_name": "receipt.jpg",
        "external_id": "request-1",
        "confidence_details": False,
    }


def test_process_anydocs_sends_exact_unsigned_non_idempotent_request() -> None:
    data = valid_file_data()
    client, transport = client_for(FakeResponse(fixture("delivery_proof_response.json")))
    request = valid_request()
    request.template = "delivery_proof_v1"
    request.file_url = ""
    request.file_data = data
    request.file_name = "delivery.pdf"
    response = client.process_any_document(request, "delivery_proof_test")
    assert response.document_id == 303
    call = transport.calls[0]
    assert call.request.full_url == f"https://veryfi.invalid{ANY_DOCUMENTS_PATH}"
    headers = sent_headers(call)
    assert headers["authorization"] == "Bearer test-api-key"
    assert headers["client-id"] == "test-client-id"
    assert "idempotency-key" not in headers
    assert "x-veryfi-request-signature" not in headers
    assert "x-veryfi-request-timestamp" not in headers
    assert sent_payload(call) == {
        "file_data": data,
        "file_name": "delivery.pdf",
        "blueprint_name": "delivery_proof_test",
    }


@pytest.mark.parametrize(
    ("status", "code", "retryable"),
    [
        (400, CODE_PROVIDER_REJECTED, False),
        (401, CODE_CONFIGURATION, True),
        (403, CODE_CONFIGURATION, True),
        (409, CODE_PROVIDER_REJECTED, False),
        (413, CODE_PROVIDER_REJECTED, False),
        (418, CODE_PROVIDER_REJECTED, False),
        (429, CODE_RATE_LIMITED, True),
        (499, CODE_NETWORK, True),
        (500, CODE_PROVIDER_UNAVAILABLE, True),
        (502, CODE_PROVIDER_UNAVAILABLE, True),
        (503, CODE_PROVIDER_UNAVAILABLE, True),
        (504, CODE_PROVIDER_UNAVAILABLE, True),
    ],
)
def test_document_http_error_classification(status: int, code: str, retryable: bool) -> None:
    client, transport = client_for(FakeResponse('{"secret":"provider response must not escape"}', status))
    result = Extractor(client).extract(valid_request())
    assert_failure(result, code, retryable)
    assert result.error is not None
    assert "secret" not in result.error.message
    assert "provider response" not in result.error.message
    assert len(transport.calls) == 1


@pytest.mark.parametrize(
    ("status", "code", "retryable"),
    [
        (400, CODE_PROVIDER_REJECTED, False),
        (401, CODE_CONFIGURATION, True),
        (403, CODE_CONFIGURATION, True),
        (409, CODE_PROVIDER_REJECTED, False),
        (413, CODE_PROVIDER_REJECTED, False),
        (418, CODE_PROVIDER_REJECTED, False),
        (429, CODE_RATE_LIMITED, True),
        (499, CODE_PROVIDER_OUTCOME_UNKNOWN, False),
        (500, CODE_PROVIDER_OUTCOME_UNKNOWN, False),
        (502, CODE_PROVIDER_OUTCOME_UNKNOWN, False),
        (503, CODE_PROVIDER_OUTCOME_UNKNOWN, False),
        (504, CODE_PROVIDER_OUTCOME_UNKNOWN, False),
    ],
)
def test_anydocs_http_error_classification(status: int, code: str, retryable: bool) -> None:
    client, _ = client_for(FakeResponse("", status))
    request = valid_request()
    request.template = "delivery_proof_v1"
    result = Extractor(client).extract(request)
    assert_failure(result, code, retryable)


@pytest.mark.parametrize(
    ("failure", "template", "code", "retryable"),
    [
        (OSError(), "receipt_v1", CODE_NETWORK, True),
        (TimeoutError(), "receipt_v1", CODE_TIMEOUT, True),
        (urllib.error.URLError(TimeoutError()), "receipt_v1", CODE_TIMEOUT, True),
        (OSError(), "delivery_proof_v1", CODE_PROVIDER_OUTCOME_UNKNOWN, False),
        (TimeoutError(), "delivery_proof_v1", CODE_PROVIDER_OUTCOME_UNKNOWN, False),
    ],
)
def test_transport_classification(failure: Exception, template: str, code: str, retryable: bool) -> None:
    client, transport = client_for(failure)
    request = valid_request()
    request.template = template
    result = Extractor(client).extract(request)
    assert_failure(result, code, retryable)
    assert len(transport.calls) == 1


def test_configured_timeout_is_applied_without_retrying() -> None:
    client, transport = client_for(TimeoutError(), timeout_ms=5)
    result = Extractor(client).extract(valid_request())
    assert_failure(result, CODE_TIMEOUT, True)
    assert len(transport.calls) == 1
    assert transport.calls[0].timeout == 0.005


@pytest.mark.parametrize(
    ("template", "code", "retryable"),
    [
        ("receipt_v1", CODE_NETWORK, True),
        ("delivery_proof_v1", CODE_PROVIDER_OUTCOME_UNKNOWN, False),
    ],
)
def test_unreadable_success_response(template: str, code: str, retryable: bool) -> None:
    client, _ = client_for(FakeResponse(failure=OSError()))
    request = valid_request()
    request.template = template
    result = Extractor(client).extract(request)
    assert_failure(result, code, retryable)


@pytest.mark.parametrize(
    ("template", "body", "code", "retryable"),
    [
        ("receipt_v1", "", CODE_PROVIDER_UNAVAILABLE, True),
        ("receipt_v1", '{"id":', CODE_PROVIDER_UNAVAILABLE, True),
        ("receipt_v1", "{} {}", CODE_PROVIDER_UNAVAILABLE, True),
        ("receipt_v1", "null", CODE_PROVIDER_UNAVAILABLE, True),
        ("receipt_v1", "{}", CODE_PROVIDER_UNAVAILABLE, True),
        ("receipt_v1", '{"id":0}', CODE_PROVIDER_UNAVAILABLE, True),
        ("receipt_v1", '{"id":-1}', CODE_PROVIDER_UNAVAILABLE, True),
        ("delivery_proof_v1", "", CODE_PROVIDER_OUTCOME_UNKNOWN, False),
        ("delivery_proof_v1", '{"id":', CODE_PROVIDER_OUTCOME_UNKNOWN, False),
        ("delivery_proof_v1", "{} {}", CODE_PROVIDER_OUTCOME_UNKNOWN, False),
        ("delivery_proof_v1", "null", CODE_PROVIDER_OUTCOME_UNKNOWN, False),
        ("delivery_proof_v1", "{}", CODE_PROVIDER_OUTCOME_UNKNOWN, False),
        ("delivery_proof_v1", '{"id":0}', CODE_PROVIDER_OUTCOME_UNKNOWN, False),
        ("delivery_proof_v1", '{"id":-1}', CODE_PROVIDER_OUTCOME_UNKNOWN, False),
    ],
)
def test_invalid_success_json(template: str, body: str, code: str, retryable: bool) -> None:
    client, transport = client_for(FakeResponse(body))
    request = valid_request()
    request.template = template
    result = Extractor(client).extract(request)
    assert_failure(result, code, retryable)
    assert len(transport.calls) == 1


@pytest.mark.parametrize(
    ("template", "body"),
    [
        ("receipt_v1", '{"id":1,"total":{}}'),
        ("delivery_proof_v1", '{"id":1,"line_items":{}}'),
        ("receipt_v1", '{"id":1.0}'),
        ("receipt_v1", '{"id":"1"}'),
        ("receipt_v1", '{"id":9223372036854775808}'),
        ("receipt_v1", "[]"),
        ("receipt_v1", '{"id":1,"date":1}'),
        ("receipt_v1", '{"id":1,"vendor":[]}'),
    ],
)
def test_mapping_failure_is_permanent_and_does_not_repeat_upload(template: str, body: str) -> None:
    client, transport = client_for(FakeResponse(body))
    request = valid_request()
    request.template = template
    result = Extractor(client).extract(request)
    assert_failure(result, CODE_MAPPING_FAILED, False)
    assert len(transport.calls) == 1


@pytest.mark.parametrize("value", ['"+1"', '"01"', '"NaN"', '"1."', "true", "{}"])
def test_invalid_decimal_is_permanent_mapping_failure(value: str) -> None:
    client, _ = client_for(FakeResponse(f'{{"id":1,"line_items":[{{"quantity":{value}}}]}}'))
    result = Extractor(client).extract(valid_request())
    assert_failure(result, CODE_MAPPING_FAILED, False)


def test_duplicate_provider_fields_use_last_value() -> None:
    client, _ = client_for(FakeResponse('{"id":0,"id":101,"total":1,"total":"2.00"}'))
    response = client.process_document(valid_request())
    assert response.document_id == 101
    assert response.document is not None
    assert response.document.total is not None
    assert response.document.total.text == "2.00"


@pytest.mark.parametrize(
    ("template", "code", "retryable"),
    [
        ("receipt_v1", CODE_PROVIDER_UNAVAILABLE, True),
        ("delivery_proof_v1", CODE_PROVIDER_OUTCOME_UNKNOWN, False),
    ],
)
def test_response_body_limit(template: str, code: str, retryable: bool) -> None:
    client, _ = client_for(FakeResponse('{"id":101}'), max_response_bytes=4)
    request = valid_request()
    request.template = template
    result = Extractor(client).extract(request)
    assert_failure(result, code, retryable)


def test_response_body_exactly_at_limit_is_accepted() -> None:
    body = '{"id":1}'
    client, _ = client_for(FakeResponse(body), max_response_bytes=len(body.encode()))
    response = client.process_document(valid_request())
    assert response.document_id == 1


@pytest.mark.parametrize(
    "config",
    [
        VeryfiConfig(api_key="key", client_id=""),
        VeryfiConfig(api_key="", client_id="client"),
        VeryfiConfig(api_key="key", client_id="client", base_url="file:///veryfi"),
        VeryfiConfig(api_key="key", client_id="client", base_url=" https://veryfi.invalid"),
        VeryfiConfig(api_key="key", client_id="client", base_url="https://veryfi.invalid/%zz"),
        VeryfiConfig(api_key="key", client_id="client", timeout_ms=-1),
        VeryfiConfig(api_key="key", client_id="client", timeout_ms=float("nan")),
        VeryfiConfig(api_key="key", client_id="client", timeout_ms=float("inf")),
        VeryfiConfig(api_key="key", client_id="client", max_response_bytes=-1),
    ],
)
def test_client_rejects_invalid_configuration(config: VeryfiConfig) -> None:
    with pytest.raises(ExtractionError) as captured:
        VeryfiClient(config)
    assert captured.value.code == CODE_CONFIGURATION
    assert captured.value.retryable is True


def test_client_zero_limits_use_defaults() -> None:
    client, transport = client_for(FakeResponse('{"id":1}'))
    assert client.timeout_ms == DEFAULT_CLIENT_TIMEOUT_MS
    assert client.max_response_bytes == DEFAULT_RESPONSE_BODY_LIMIT
    client.process_document(valid_request())
    assert transport.calls[0].timeout == 120


def test_anydocs_requires_blueprint_before_transport() -> None:
    client, transport = client_for(FakeResponse('{"id":1}'))
    with pytest.raises(ExtractionError) as captured:
        client.process_any_document(valid_request(), " ")
    assert captured.value.code == CODE_CONFIGURATION
    assert transport.calls == []


def test_provider_invalid_utf8_inside_string_uses_replacement_character() -> None:
    client, _ = client_for(FakeResponse(b'{"id":1,"vendor":{"name":"\xff"}}'))
    response = client.process_document(valid_request())
    assert response.document is not None
    assert response.document.vendor is not None
    assert response.document.vendor.name == "�"


def test_pre_cancelled_request_never_opens_provider_transport() -> None:
    client, transport = client_for(FakeResponse(fixture("receipt_response.json")))
    context = RequestContext()
    context.cancelled.set()
    with pytest.raises(ExtractionError) as captured:
        client.process_document(valid_request(), context)
    assert captured.value.code == CODE_NETWORK
    assert captured.value.retryable is True
    assert transport.calls == []


def test_cancellation_closes_in_flight_provider_response() -> None:
    class BlockingResponse(FakeResponse):
        def __init__(self) -> None:
            super().__init__(fixture("receipt_response.json"))
            self.started = threading.Event()
            self.closed_event = threading.Event()

        def read(self, size: int = -1) -> bytes:
            self.started.set()
            if not self.closed_event.wait(1):
                raise AssertionError()
            raise OSError("closed")

        def close(self) -> None:
            self.closed_event.set()
            super().close()

    response = BlockingResponse()
    client, _ = client_for(response)
    context = RequestContext()
    failures: list[ExtractionError] = []

    def extract() -> None:
        try:
            client.process_document(valid_request(), context)
        except ExtractionError as error:
            failures.append(error)

    thread = threading.Thread(target=extract)
    thread.start()
    assert response.started.wait(1)
    context.cancelled.set()
    thread.join(timeout=2)
    assert not thread.is_alive()
    assert response.closed is True
    assert len(failures) == 1
    assert failures[0].code == CODE_NETWORK
    assert failures[0].retryable is True


def test_httpx_transport_follows_redirects() -> None:
    captured: list[dict[str, object]] = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            body = self.rfile.read(int(self.headers.get("Content-Length", "0")))
            if self.path.startswith("/old"):
                self.send_response(307)
                self.send_header("Location", "/final")
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            captured.append(json.loads(body))
            data = fixture("receipt_response.json").encode()
            self.send_response(201)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, format: str, *args: object) -> None:
            return

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        client = VeryfiClient(
            VeryfiConfig(
                api_key="key",
                client_id="client",
                base_url=f"http://127.0.0.1:{server.server_address[1]}/old",
            )
        )
        response = client.process_document(valid_request())
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)
    assert response.document_id == 101
    assert captured[0]["external_id"] == "request-1"
