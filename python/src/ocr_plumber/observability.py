from __future__ import annotations

import sys
import threading
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Literal, Protocol, TextIO

from .errors import failure_result
from .extract import ItemExtractor
from .json import stringify_json
from .types import (
    CODE_CONFIGURATION,
    SUPPORTED_TEMPLATES,
    ExtractionError,
    ExtractionRequest,
    RequestContext,
    Result,
)

type TransportName = Literal["http", "sqs"]
type CounterMetric = Literal["SQSRetries", "SQSResultPublishFailures"]
type LogAttributes = Mapping[str, str | int]


class StructuredLogger(Protocol):
    def info(self, message: str, attributes: LogAttributes) -> None: ...

    def warn(self, message: str, attributes: LogAttributes) -> None: ...

    def error(self, message: str, attributes: LogAttributes) -> None: ...


class Metrics(Protocol):
    def record_extraction(self, result: Result, duration_ms: int | float) -> None: ...

    def increment(self, name: CounterMetric, template: str) -> None: ...


class JsonLogger:
    def __init__(self, output: TextIO | None = None) -> None:
        self.output = output
        self.lock = threading.Lock()

    def info(self, message: str, attributes: LogAttributes) -> None:
        self._write("info", message, attributes)

    def warn(self, message: str, attributes: LogAttributes) -> None:
        self._write("warn", message, attributes)

    def error(self, message: str, attributes: LogAttributes) -> None:
        self._write("error", message, attributes)

    def _write(self, level: str, message: str, attributes: LogAttributes) -> None:
        if self.output is None:
            return
        entry: dict[str, object] = {
            "timestamp": datetime.now(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z"),
            "level": level,
            "message": message,
        }
        entry.update(attributes)
        with self.lock:
            self.output.write(stringify_json(entry) + "\n")
            self.output.flush()


class CloudWatchMetrics:
    def __init__(self, output: TextIO | None = None, clock: Callable[[], int] | None = None) -> None:
        self.output = output
        self.clock = clock
        self.lock = threading.Lock()

    def record_extraction(self, result: Result, duration_ms: int | float) -> None:
        milliseconds = max(0, int(duration_ms + 0.5))
        self._emit(
            result.template,
            [
                ("Extractions", "Count", 1),
                ("ExtractionSuccesses", "Count", int(result.status == "succeeded")),
                ("ExtractionFailures", "Count", int(result.status == "failed")),
                ("ExtractionLatency", "Milliseconds", milliseconds),
            ],
        )

    def increment(self, name: CounterMetric, template: str) -> None:
        self._emit(template, [(name, "Count", 1)])

    def _emit(self, template: str, values: list[tuple[str, str, int]]) -> None:
        if self.output is None:
            return
        timestamp = self.clock() if self.clock is not None else time.time_ns() // 1_000_000
        document: dict[str, object] = {
            "_aws": {
                "Timestamp": timestamp,
                "CloudWatchMetrics": [
                    {
                        "Namespace": "OCRPlumber",
                        "Dimensions": [["Template"]],
                        "Metrics": [{"Name": name, "Unit": unit} for name, unit, _ in values],
                    }
                ],
            },
            "Template": template if template in SUPPORTED_TEMPLATES else "unknown",
        }
        document.update({name: value for name, _, value in values})
        with self.lock:
            self.output.write(stringify_json(document) + "\n")
            self.output.flush()


@dataclass(slots=True)
class Observability:
    logger: StructuredLogger
    metrics: Metrics


def new_observability(log_output: TextIO | None, metric_output: TextIO | None) -> Observability:
    return Observability(JsonLogger(log_output), CloudWatchMetrics(metric_output))


def production_observability() -> Observability:
    return new_observability(sys.stderr, sys.stdout)


def extract_with_observability(
    extractor: ItemExtractor | None,
    request: ExtractionRequest,
    transport: TransportName,
    context: RequestContext | None = None,
    observability: Observability | None = None,
    message_id: str | None = None,
) -> Result:
    started = time.perf_counter_ns()
    if extractor is None:
        result = failure_result(
            request,
            ExtractionError(CODE_CONFIGURATION, "extractor is not configured", True),
        )
    else:
        try:
            result = extractor.extract(request, context)
        except Exception as error:
            result = failure_result(request, error)
    duration_ms = max(0, (time.perf_counter_ns() - started) // 1_000_000)
    return observe_result(result, transport, duration_ms, observability, message_id)


def observe_result(
    result: Result,
    transport: TransportName,
    duration_ms: int | float,
    observability: Observability | None = None,
    message_id: str | None = None,
) -> Result:
    if not result.request_id and message_id is not None:
        result.request_id = message_id
    if observability is None:
        return result
    duration = max(0, int(duration_ms))
    attributes: dict[str, str | int] = {
        "request_id": result.request_id,
        "template": result.template,
        "status": result.status,
        "transport": transport,
        "duration_ms": duration,
    }
    if message_id is not None:
        attributes["message_id"] = message_id
    if result.error is not None:
        attributes["error_code"] = result.error.code
        observability.logger.warn("OCR extraction failed", attributes)
    else:
        observability.logger.info("OCR extraction completed", attributes)
    observability.metrics.record_extraction(result, duration_ms)
    return result
