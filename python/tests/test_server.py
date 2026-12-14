from __future__ import annotations

import json
import socket
import threading
import time
import urllib.error
import urllib.request
from collections.abc import Generator
from contextlib import contextmanager
from dataclasses import asdict
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from ocr_plumber.errors import failure_result, success_result
from ocr_plumber.extract import Extractor
from ocr_plumber.http import HttpHandler, create_http_handler
from ocr_plumber.server import create_http_server
from ocr_plumber.types import CODE_INVALID_REQUEST, ExtractionError, ExtractionRequest, RequestContext, Result
from ocr_plumber.veryfi import DOCUMENTS_PATH, VeryfiClient, VeryfiConfig
from tests.helpers import fixture, valid_request


@contextmanager
def running_application(
    application: HttpHandler,
    socket_timeout: float = 60.0,
) -> Generator[tuple[ThreadingHTTPServer, int]]:
    server = create_http_server(0, application, "127.0.0.1", socket_timeout)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield server, server.server_address[1]
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


@contextmanager
def running_provider() -> Generator[tuple[list[dict[str, object]], str]]:
    calls: list[dict[str, object]] = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            body = self.rfile.read(int(self.headers.get("Content-Length", "0")))
            calls.append(
                {
                    "path": self.path,
                    "headers": {name.lower(): value for name, value in self.headers.items()},
                    "body": json.loads(body),
                }
            )
            encoded = fixture("receipt_response.json").encode()
            self.send_response(201)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(encoded)))
            self.end_headers()
            self.wfile.write(encoded)

        def log_message(self, format: str, *args: object) -> None:
            return

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield calls, f"http://127.0.0.1:{server.server_address[1]}"
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_actual_http_integration_and_exact_veryfi_request() -> None:
    with running_provider() as (calls, base_url):
        client = VeryfiClient(VeryfiConfig(api_key="test-api-key", client_id="test-client-id", base_url=base_url))
        application = create_http_handler(Extractor(client), 1)
        with running_application(application) as (_, port):
            body = json.dumps([asdict(valid_request())]).encode()
            request = urllib.request.Request(
                f"http://127.0.0.1:{port}/v1/extractions",
                data=body,
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(request, timeout=2) as response:
                assert response.status == 200
                results = json.loads(response.read())
        assert results[0]["status"] == "succeeded"
        assert results[0]["data"]["merchant"] == "Example Cafe"
        assert len(calls) == 1
        provider_call = calls[0]
        assert provider_call["path"] == DOCUMENTS_PATH
        headers = provider_call["headers"]
        assert headers["authorization"] == "Bearer test-api-key"
        assert headers["client-id"] == "test-client-id"
        assert headers["idempotency-key"] == "request-1"
        assert provider_call["body"] == {
            "file_url": "https://example.com/receipt.jpg",
            "external_id": "request-1",
            "confidence_details": False,
        }


def test_actual_http_routing_and_json_errors() -> None:
    application = create_http_handler(None, 1)
    with running_application(application) as (_, port):
        with pytest.raises(urllib.error.HTTPError) as method_error:
            urllib.request.urlopen(f"http://127.0.0.1:{port}/v1/extractions", timeout=2)
        assert method_error.value.code == 405
        request = urllib.request.Request(
            f"http://127.0.0.1:{port}/v1/extractions",
            data=b"[] []",
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with pytest.raises(urllib.error.HTTPError) as body_error:
            urllib.request.urlopen(request, timeout=2)
        assert body_error.value.code == 400
        assert b"only one JSON array" in body_error.value.read()


def test_standalone_server_decodes_chunked_json_bodies() -> None:
    class ChunkedExtractor:
        def extract(self, request: ExtractionRequest, context: RequestContext | None = None) -> Result:
            return success_result(request, {"source": "chunked"})

    application = create_http_handler(ChunkedExtractor(), 1)
    with running_application(application) as (_, port):
        client = socket.create_connection(("127.0.0.1", port), timeout=2)
        body = json.dumps([asdict(valid_request())]).encode()
        midpoint = len(body) // 2
        chunks = [body[:midpoint], body[midpoint:]]
        encoded_chunks = b"".join(f"{len(chunk):x};test=1\r\n".encode() + chunk + b"\r\n" for chunk in chunks)
        client.sendall(
            b"POST /v1/extractions HTTP/1.1\r\n"
            b"Host: localhost\r\n"
            b"Content-Type: application/json\r\n"
            b"Transfer-Encoding: chunked\r\n"
            b"Connection: close\r\n\r\n" + encoded_chunks + b"0\r\n\r\n"
        )
        response = bytearray()
        while True:
            part = client.recv(65_536)
            if not part:
                break
            response.extend(part)
        client.close()
    assert response.startswith(b"HTTP/1.1 200")
    results = json.loads(bytes(response).split(b"\r\n\r\n", 1)[1])
    assert results[0]["data"] == {"source": "chunked"}


def test_standalone_client_disconnect_cancels_in_flight_extraction() -> None:
    started = threading.Event()
    finished = threading.Event()
    cancelled: list[bool] = []

    class DisconnectExtractor:
        def extract(self, request: ExtractionRequest, context: RequestContext | None = None) -> Result:
            assert context is not None
            started.set()
            cancelled.append(context.cancelled.wait(2))
            finished.set()
            return failure_result(request, ExtractionError(CODE_INVALID_REQUEST, "aborted"))

    application = create_http_handler(DisconnectExtractor(), 1)
    with running_application(application) as (_, port):
        client = socket.create_connection(("127.0.0.1", port), timeout=2)
        body = json.dumps([asdict(valid_request())])
        client.sendall(
            (
                "POST /v1/extractions HTTP/1.1\r\n"
                "Host: localhost\r\n"
                "Content-Type: application/json\r\n"
                f"Content-Length: {len(body.encode())}\r\n"
                "Connection: close\r\n\r\n" + body
            ).encode()
        )
        assert started.wait(1)
        client.close()
        assert finished.wait(2)
        assert cancelled == [True]


def test_standalone_server_times_out_stalled_request_body() -> None:
    application = create_http_handler(None, 1)
    with running_application(application, socket_timeout=0.05) as (_, port):
        client = socket.create_connection(("127.0.0.1", port), timeout=2)
        client.settimeout(2)
        client.sendall(
            b"POST /v1/extractions HTTP/1.1\r\n"
            b"Host: localhost\r\n"
            b"Content-Type: application/json\r\n"
            b"Content-Length: 100\r\n\r\n{"
        )
        started = time.monotonic()
        while client.recv(65_536):
            pass
        elapsed = time.monotonic() - started
        client.close()
    assert elapsed < 1
