from __future__ import annotations

import base64
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path

from ocr_plumber.errors import failure_result, success_result
from ocr_plumber.observability import CounterMetric, LogAttributes
from ocr_plumber.types import ExtractionRequest, Result
from ocr_plumber.veryfi import VeryfiClient, VeryfiConfig

TESTDATA = Path(__file__).parents[1] / "testdata"


def valid_request() -> ExtractionRequest:
    return ExtractionRequest(
        request_id="request-1",
        file_url="https://example.com/receipt.jpg",
        template="receipt_v1",
    )


def valid_file_data(size: int = 250) -> str:
    return base64.b64encode(bytes([7]) * size).decode("ascii")


def fixture(name: str) -> str:
    return (TESTDATA / name).read_text(encoding="utf-8")


class FakeResponse:
    def __init__(self, body: bytes | str = b"", status: int = 201, failure: Exception | None = None) -> None:
        self.body = body.encode("utf-8") if isinstance(body, str) else body
        self.status = status
        self.failure = failure
        self.closed = False

    def read(self, size: int = -1) -> bytes:
        if self.failure is not None:
            raise self.failure
        return self.body

    def close(self) -> None:
        self.closed = True


@dataclass(slots=True)
class ProviderCall:
    request: urllib.request.Request
    timeout: float


@dataclass(slots=True)
class FakeTransport:
    outcomes: list[FakeResponse | Exception]
    calls: list[ProviderCall] = field(default_factory=list)

    def open(self, request: urllib.request.Request, timeout: float) -> FakeResponse:
        self.calls.append(ProviderCall(request, timeout))
        outcome = self.outcomes[min(len(self.calls) - 1, len(self.outcomes) - 1)]
        if isinstance(outcome, Exception):
            raise outcome
        return outcome


def client_for(
    *outcomes: FakeResponse | Exception,
    blueprint: str = "delivery_proof_test",
    timeout_ms: int | float = 0,
    max_response_bytes: int = 0,
) -> tuple[VeryfiClient, FakeTransport]:
    transport = FakeTransport(list(outcomes))
    client = VeryfiClient(
        VeryfiConfig(
            api_key="test-api-key",
            client_id="test-client-id",
            base_url="https://veryfi.invalid",
            delivery_proof_blueprint=blueprint,
            transport=transport,
            timeout_ms=timeout_ms,
            max_response_bytes=max_response_bytes,
        )
    )
    return client, transport


def result_success(request: ExtractionRequest, value: str = "ok") -> Result:
    return success_result(request, {"value": value})


def result_failure(request: ExtractionRequest, error: Exception) -> Result:
    return failure_result(request, error)


@dataclass(slots=True)
class LogEntry:
    level: str
    message: str
    attributes: dict[str, str | int]


class CaptureLogger:
    def __init__(self) -> None:
        self.entries: list[LogEntry] = []

    def info(self, message: str, attributes: LogAttributes) -> None:
        self.entries.append(LogEntry("info", message, dict(attributes)))

    def warn(self, message: str, attributes: LogAttributes) -> None:
        self.entries.append(LogEntry("warn", message, dict(attributes)))

    def error(self, message: str, attributes: LogAttributes) -> None:
        self.entries.append(LogEntry("error", message, dict(attributes)))


class CaptureMetrics:
    def __init__(self) -> None:
        self.results: list[tuple[Result, int | float]] = []
        self.counters: list[CounterMetric] = []

    def record_extraction(self, result: Result, duration_ms: int | float) -> None:
        self.results.append((result, duration_ms))

    def increment(self, name: CounterMetric, template: str) -> None:
        self.counters.append(name)


class CollectingPublisher:
    def __init__(self, fail: bool = False) -> None:
        self.published: list[Result] = []
        self.fail = fail

    def publish(self, result: Result) -> None:
        if self.fail:
            raise OSError()
        self.published.append(result)
