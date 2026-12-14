from __future__ import annotations

import io
import json
import threading
import time

from ocr_plumber.errors import failure_result, success_result
from ocr_plumber.json import stringify_json
from ocr_plumber.observability import (
    CloudWatchMetrics,
    JsonLogger,
    Observability,
    extract_with_observability,
    new_observability,
)
from ocr_plumber.types import (
    CODE_MAPPING_FAILED,
    CODE_TIMEOUT,
    ExtractionError,
    ExtractionRequest,
    RequestContext,
    Result,
)
from tests.helpers import CaptureLogger, CaptureMetrics, valid_request


class ExtractorStub:
    def __init__(self, callback) -> None:
        self.callback = callback

    def extract(self, request: ExtractionRequest, context: RequestContext | None = None) -> Result:
        return self.callback(request)


def test_cloudwatch_emf_extraction_metrics_have_values_and_bounded_dimensions() -> None:
    output = io.StringIO()
    timestamp_ms = int(time.time() * 1000)
    metrics = CloudWatchMetrics(output, lambda: timestamp_ms)
    request = valid_request()
    metrics.record_extraction(success_result(request, {"ok": True}), 12.4)
    metrics.record_extraction(
        failure_result(request, ExtractionError(CODE_TIMEOUT, "timeout", True)),
        5,
    )
    metrics.increment("SQSRetries", request.template)
    metrics.increment("SQSResultPublishFailures", request.template)
    lines = output.getvalue().splitlines()
    assert len(lines) == 4
    success, failure, retry, publication = [json.loads(line) for line in lines]
    directive = success["_aws"]["CloudWatchMetrics"][0]
    assert success["_aws"]["Timestamp"] == timestamp_ms
    assert directive["Namespace"] == "OCRPlumber"
    assert directive["Dimensions"] == [["Template"]]
    assert len(directive["Metrics"]) == 4
    assert success["Template"] == "receipt_v1"
    assert success["Extractions"] == [1.0]
    assert success["ExtractionSuccesses"] == [1.0]
    assert success["ExtractionFailures"] == [0.0]
    assert success["ExtractionLatency"] == [12.0]
    assert failure["ExtractionSuccesses"] == [0.0]
    assert failure["ExtractionFailures"] == [1.0]
    assert retry["SQSRetries"] == [1.0]
    assert publication["SQSResultPublishFailures"] == [1.0]
    for line in lines:
        assert "request-1" not in line
        assert "request_id" not in line
        assert "message_id" not in line


def test_unsupported_metric_templates_normalize_to_unknown() -> None:
    output = io.StringIO()
    metrics = CloudWatchMetrics(output)
    attacker_controlled = "x" + "1" * 1_000
    metrics.increment("SQSRetries", attacker_controlled)
    document = json.loads(output.getvalue())
    assert document["Template"] == "unknown"
    assert attacker_controlled not in output.getvalue()


def test_observability_latency_is_nonnegative() -> None:
    output = io.StringIO()
    metrics = CloudWatchMetrics(output)
    result = failure_result(valid_request(), ExtractionError(CODE_TIMEOUT, "timeout", True))
    metrics.record_extraction(result, -1)
    assert json.loads(output.getvalue())["ExtractionLatency"] == [0.0]


def test_extractor_exception_preserves_per_item_failure_contract() -> None:
    def extract(request: ExtractionRequest) -> Result:
        raise OSError()

    result = extract_with_observability(ExtractorStub(extract), valid_request(), "sqs")
    assert result.status == "failed"
    assert result.error is not None
    assert result.error.code == CODE_MAPPING_FAILED
    assert result.error.retryable is False


def test_observed_extraction_emits_structured_logs_and_metrics_without_document_data() -> None:
    logger = CaptureLogger()
    metrics = CaptureMetrics()
    observability = Observability(logger, metrics)
    request = valid_request()
    result = extract_with_observability(
        ExtractorStub(lambda request: success_result(request, {"value": "ok"})),
        request,
        "http",
        observability=observability,
    )
    assert result.status == "succeeded"
    assert len(logger.entries) == 1
    entry = logger.entries[0]
    assert entry.message == "OCR extraction completed"
    assert entry.attributes["transport"] == "http"
    assert entry.attributes["request_id"] == request.request_id
    assert entry.attributes["duration_ms"] >= 0
    assert "example.com" not in stringify_json(entry.attributes)
    assert len(metrics.results) == 1
    assert metrics.results[0][0] is result


def test_new_observability_writes_json_log_and_emf() -> None:
    logs = io.StringIO()
    metric_output = io.StringIO()
    observability = new_observability(logs, metric_output)
    request = valid_request()
    request.file_url = "https://example.com/private.jpg?signature=secret"
    result = extract_with_observability(
        ExtractorStub(lambda request: success_result(request, None)),
        request,
        "http",
        observability=observability,
        message_id="message",
    )
    assert result.status == "succeeded"
    log = json.loads(logs.getvalue())
    assert log["message"] == "OCR extraction completed"
    assert log["request_id"] == "request-1"
    assert log["message_id"] == "message"
    assert log["level"] == "INFO"
    assert "timestamp" in log
    assert "example.com" not in logs.getvalue()
    metric = json.loads(metric_output.getvalue())
    assert metric["Extractions"] == [1.0]
    assert metric["ExtractionSuccesses"] == [1.0]


def test_json_loggers_write_to_their_own_streams() -> None:
    first_output = io.StringIO()
    second_output = io.StringIO()
    first = JsonLogger(first_output)
    second = JsonLogger(second_output)
    second.info("second", {"request_id": "second"})
    first.info("first", {"request_id": "first"})
    assert "second" in second_output.getvalue()
    assert "second" not in first_output.getvalue()
    assert "first" in first_output.getvalue()
    assert "first" not in second_output.getvalue()


def test_observe_result_uses_message_id_for_missing_request_id() -> None:
    logger = CaptureLogger()
    metrics = CaptureMetrics()
    request = valid_request()
    request.request_id = ""
    result = extract_with_observability(
        ExtractorStub(lambda request: success_result(request, None)),
        request,
        "sqs",
        observability=Observability(logger, metrics),
        message_id="message",
    )
    assert result.request_id == "message"
    assert logger.entries[0].attributes["request_id"] == "message"


def test_metric_writes_are_thread_safe_and_bounded() -> None:
    output = io.StringIO()
    metrics = CloudWatchMetrics(output)
    threads = [
        threading.Thread(target=metrics.increment, args=("SQSRetries", "attacker-controlled")) for _ in range(20)
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    lines = output.getvalue().splitlines()
    assert len(lines) == 20
    assert all(json.loads(line)["Template"] == "unknown" for line in lines)
