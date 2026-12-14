from __future__ import annotations

import contextlib
import logging
import sys
import threading
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Literal, Protocol, TextIO, cast

from aws_lambda_powertools import Logger as PowertoolsLogger
from aws_lambda_powertools import Metrics as PowertoolsMetrics
from aws_lambda_powertools.metrics import MetricUnit

from .errors import failure_result
from .extract import ItemExtractor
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
        self._lock = threading.Lock()
        self._logger = (
            PowertoolsLogger(service="ocr-plumber", level="INFO", stream=output) if output is not None else None
        )

    def info(self, message: str, attributes: LogAttributes) -> None:
        self._write("info", message, attributes)

    def warn(self, message: str, attributes: LogAttributes) -> None:
        self._write("warning", message, attributes)

    def error(self, message: str, attributes: LogAttributes) -> None:
        self._write("error", message, attributes)

    def _write(self, method: str, message: str, attributes: LogAttributes) -> None:
        if self._logger is None or self.output is None:
            return
        with self._lock:
            handler = cast(logging.StreamHandler[TextIO], self._logger.logger_handler)
            handler.setStream(self.output)
            getattr(self._logger, method)(message, extra=dict(attributes))

    def append_lambda_context(self, context: object) -> None:
        if self._logger is None:
            return
        values: dict[str, object] = {}
        for name, attribute in (
            ("function_name", "function_name"),
            ("function_version", "function_version"),
            ("function_memory_size", "memory_limit_in_mb"),
            ("function_arn", "invoked_function_arn"),
            ("function_request_id", "aws_request_id"),
        ):
            value = getattr(context, attribute, None)
            if value is not None:
                values[name] = value
        if values:
            self._logger.append_context_keys(**values)


class CloudWatchMetrics:
    def __init__(self, output: TextIO | None = None, clock: Callable[[], int] | None = None) -> None:
        self.output = output
        self.clock = clock
        self.lock = threading.Lock()
        self._metrics = PowertoolsMetrics(namespace="OCRPlumber")

    def record_extraction(self, result: Result, duration_ms: int | float) -> None:
        milliseconds = max(0, int(duration_ms + 0.5))
        self._emit(
            result.template,
            [
                ("Extractions", MetricUnit.Count, 1),
                ("ExtractionSuccesses", MetricUnit.Count, int(result.status == "succeeded")),
                ("ExtractionFailures", MetricUnit.Count, int(result.status == "failed")),
                ("ExtractionLatency", MetricUnit.Milliseconds, milliseconds),
            ],
        )

    def increment(self, name: CounterMetric, template: str) -> None:
        self._emit(template, [(name, MetricUnit.Count, 1)])

    def _emit(self, template: str, values: list[tuple[str, MetricUnit, int]]) -> None:
        if self.output is None:
            return
        with self.lock:
            self._metrics.add_dimension(
                name="Template",
                value=template if template in SUPPORTED_TEMPLATES else "unknown",
            )
            if self.clock is not None:
                self._metrics.set_timestamp(self.clock())
            for name, unit, value in values:
                self._metrics.add_metric(name=name, unit=unit, value=value)
            with contextlib.redirect_stdout(self.output):
                self._metrics.flush_metrics()


@dataclass(slots=True)
class Observability:
    logger: StructuredLogger
    metrics: Metrics


def new_observability(log_output: TextIO | None, metric_output: TextIO | None) -> Observability:
    return Observability(JsonLogger(log_output), CloudWatchMetrics(metric_output))


def production_observability() -> Observability:
    return new_observability(sys.stderr, sys.stdout)


def append_lambda_context(observability: Observability | None, context: object | None) -> None:
    if observability is None or context is None or not isinstance(observability.logger, JsonLogger):
        return
    observability.logger.append_lambda_context(context)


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
