from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import asdict

from ocr_plumber.errors import failure_result, success_result
from ocr_plumber.extract import Extractor
from ocr_plumber.json import stringify_json
from ocr_plumber.numbers import ExactDecimal
from ocr_plumber.observability import Observability
from ocr_plumber.sqs import SQSEvent, SQSHandler, SQSPublisher
from ocr_plumber.types import (
    CODE_CONFIGURATION,
    CODE_MAPPING_FAILED,
    CODE_PROVIDER_REJECTED,
    CODE_TIMEOUT,
    ExtractionError,
    ExtractionRequest,
    LineItem,
    ReceiptV1,
    RequestContext,
    Result,
)
from tests.helpers import CaptureLogger, CaptureMetrics, CollectingPublisher, FakeResponse, client_for, valid_request

VALID_BODY = '{"request_id":"request","file_url":"https://example.com/receipt.jpg","template":"receipt_v1"}'


class ExtractorStub:
    def __init__(self, callback: Callable[[ExtractionRequest], Result]) -> None:
        self.callback = callback
        self.calls = 0

    def extract(self, request: ExtractionRequest, context: RequestContext | None = None) -> Result:
        self.calls += 1
        return self.callback(request)


def event(message_id: str, body: str) -> SQSEvent:
    return {"Records": [{"messageId": message_id, "body": body}]}


def test_sqs_publishes_success_and_acknowledges() -> None:
    publisher = CollectingPublisher()
    handler = SQSHandler(ExtractorStub(lambda request: result_success(request)), publisher)
    response = handler.handle(event("message", VALID_BODY))
    assert response["batchItemFailures"] == []
    assert len(publisher.published) == 1
    assert publisher.published[0].status == "succeeded"


def result_success(request: ExtractionRequest) -> Result:
    return success_result(request, {"value": "ok"})


def test_sqs_publishes_permanent_failure_and_acknowledges() -> None:
    publisher = CollectingPublisher()
    extractor = ExtractorStub(
        lambda request: failure_result(request, ExtractionError(CODE_PROVIDER_REJECTED, "rejected"))
    )
    response = SQSHandler(extractor, publisher).handle(event("message", VALID_BODY))
    assert response["batchItemFailures"] == []
    assert len(publisher.published) == 1
    assert publisher.published[0].error is not None


def test_sqs_requeues_transient_failure_without_publishing() -> None:
    publisher = CollectingPublisher()
    extractor = ExtractorStub(lambda request: failure_result(request, ExtractionError(CODE_TIMEOUT, "timeout", True)))
    response = SQSHandler(extractor, publisher).handle(event("message", VALID_BODY))
    assert response["batchItemFailures"] == [{"itemIdentifier": "message"}]
    assert publisher.published == []


def test_sqs_retry_logging_is_safe_and_diagnostic() -> None:
    logger = CaptureLogger()
    metrics = CaptureMetrics()
    extractor = ExtractorStub(lambda request: failure_result(request, ExtractionError(CODE_TIMEOUT, "timeout", True)))
    handler = SQSHandler(extractor, CollectingPublisher(), Observability(logger, metrics))
    body = (
        '{"request_id":"request","file_url":"https://example.com/private.jpg?signature=secret","template":"receipt_v1"}'
    )
    handler.handle(event("message", body))
    text = stringify_json([asdict(entry) for entry in logger.entries])
    for expected in ["message", "request", "receipt_v1", CODE_TIMEOUT, "SQS extraction will be retried"]:
        assert expected in text
    assert "example.com" not in text
    assert "signature=secret" not in text
    assert "file_url" not in text


def test_sqs_retries_null_provider_response_without_publishing() -> None:
    client, _ = client_for(FakeResponse("null"))
    publisher = CollectingPublisher()
    response = SQSHandler(Extractor(client), publisher).handle(event("message", VALID_BODY))
    assert response["batchItemFailures"] == [{"itemIdentifier": "message"}]
    assert publisher.published == []


def test_sqs_retries_publication_failure_and_sanitizes_error() -> None:
    logger = CaptureLogger()
    metrics = CaptureMetrics()
    unsafe_type = type("Error https://queue.invalid/private", (RuntimeError,), {})

    class Publisher:
        def publish(self, result: Result) -> None:
            raise unsafe_type()

    handler = SQSHandler(
        ExtractorStub(lambda request: success_result(request, None)),
        Publisher(),
        Observability(logger, metrics),
    )
    response = handler.handle(event("message", VALID_BODY))
    assert response["batchItemFailures"] == [{"itemIdentifier": "message"}]
    entry = next(entry for entry in logger.entries if entry.message == "SQS result publication failed")
    text = stringify_json(asdict(entry))
    assert "queue.invalid" not in text
    assert "secret=" not in text
    assert entry.attributes["error_type"] == "Error"


def test_sqs_rejects_anydocs_before_extraction_and_publishes_permanent_failure() -> None:
    extractor = ExtractorStub(lambda request: success_result(request, None))
    publisher = CollectingPublisher()
    body = VALID_BODY.replace("receipt.jpg", "proof.jpg").replace("receipt_v1", "delivery_proof_v1")
    response = SQSHandler(extractor, publisher).handle(event("message", body))
    assert response["batchItemFailures"] == []
    assert extractor.calls == 0
    assert len(publisher.published) == 1
    assert publisher.published[0].error is not None
    assert publisher.published[0].error.retryable is False
    assert "only through HTTP" in publisher.published[0].error.message


def test_sqs_rejects_base64_before_extraction() -> None:
    extractor = ExtractorStub(lambda request: success_result(request, None))
    publisher = CollectingPublisher()
    body = '{"request_id":"request","file_data":"YQ==","file_name":"a.jpg","template":"receipt_v1"}'
    response = SQSHandler(extractor, publisher).handle(event("message", body))
    assert response["batchItemFailures"] == []
    assert extractor.calls == 0
    assert len(publisher.published) == 1
    assert publisher.published[0].error is not None
    assert "file_url only" in publisher.published[0].error.message


def test_sqs_handles_malformed_input_and_partial_batch_independently() -> None:
    publisher = CollectingPublisher()
    extractor = ExtractorStub(lambda request: success_result(request, None))
    response = SQSHandler(extractor, publisher).handle(
        {
            "Records": [
                {"messageId": "bad-json", "body": "{"},
                {"messageId": "trailing", "body": "{} {}"},
                {"messageId": "unknown", "body": '{"unknown":true}'},
                {"messageId": "good", "body": VALID_BODY},
            ]
        }
    )
    assert response["batchItemFailures"] == []
    assert len(publisher.published) == 4
    assert [result.request_id for result in publisher.published[:3]] == ["bad-json", "trailing", "unknown"]
    assert all(result.status == "failed" for result in publisher.published[:3])
    assert publisher.published[3].status == "succeeded"


def test_sqs_transport_validation_uses_message_id() -> None:
    publisher = CollectingPublisher()
    body = '{"file_data":"YQ==","file_name":"a.jpg","template":"receipt_v1"}'
    response = SQSHandler(Extractor(None), publisher).handle(event("message", body))
    assert response["batchItemFailures"] == []
    assert publisher.published[0].request_id == "message"


def test_sqs_uses_message_id_for_missing_request_id() -> None:
    publisher = CollectingPublisher()
    body = '{"file_url":"https://example.com/receipt.jpg","template":"receipt_v1"}'
    response = SQSHandler(Extractor(None), publisher).handle(event("message", body))
    assert response["batchItemFailures"] == []
    assert publisher.published[0].request_id == "message"
    assert publisher.published[0].error is not None
    assert publisher.published[0].error.code == "invalid_request"


def test_sqs_null_body_gets_permanent_result_with_message_id() -> None:
    publisher = CollectingPublisher()
    response = SQSHandler(Extractor(None), publisher).handle(event("message", "null"))
    assert response["batchItemFailures"] == []
    assert publisher.published[0].request_id == "message"
    assert publisher.published[0].error is not None
    assert publisher.published[0].error.code == "invalid_request"


def test_sqs_mixed_batch_returns_only_retryable_message_ids() -> None:
    publisher = CollectingPublisher()

    def extract(request: ExtractionRequest) -> Result:
        if request.request_id == "permanent":
            return failure_result(request, ExtractionError(CODE_PROVIDER_REJECTED, "rejected"))
        if request.request_id == "retry":
            return failure_result(request, ExtractionError(CODE_TIMEOUT, "timeout", True))
        return success_result(request, None)

    records = []
    for message_id, request_id in [
        ("success-message", "success"),
        ("permanent-message", "permanent"),
        ("retry-message", "retry"),
    ]:
        records.append({"messageId": message_id, "body": VALID_BODY.replace('"request"', f'"{request_id}"')})
    response = SQSHandler(ExtractorStub(extract), publisher).handle({"Records": records})
    assert response["batchItemFailures"] == [{"itemIdentifier": "retry-message"}]
    assert [result.request_id for result in publisher.published] == ["success", "permanent"]


def test_sqs_publication_failure_adds_only_failed_publication_to_retry_set() -> None:
    class Publisher:
        attempts = 0

        def publish(self, result: Result) -> None:
            self.attempts += 1
            if self.attempts == 2:
                raise OSError()

    records = [
        {"messageId": identifier, "body": VALID_BODY.replace('"request"', f'"{identifier}"')}
        for identifier in ["one", "two", "three"]
    ]
    response = SQSHandler(ExtractorStub(lambda request: success_result(request, None)), Publisher()).handle(
        {"Records": records}
    )
    assert response["batchItemFailures"] == [{"itemIdentifier": "two"}]


def test_sqs_repeated_delivery_can_publish_duplicate_results() -> None:
    publisher = CollectingPublisher()
    handler = SQSHandler(ExtractorStub(lambda request: success_result(request, None)), publisher)
    input_event = event("message", VALID_BODY)
    handler.handle(input_event)
    handler.handle(input_event)
    assert len(publisher.published) == 2


def test_sqs_missing_publisher_configuration_is_retryable() -> None:
    response = SQSHandler(None, None).handle(event("message", VALID_BODY))
    assert response["batchItemFailures"] == [{"itemIdentifier": "message"}]


def test_sqs_validation_failures_emit_metrics_and_correlated_logs() -> None:
    metrics = CaptureMetrics()
    logger = CaptureLogger()
    handler = SQSHandler(
        None,
        CollectingPublisher(),
        Observability(logger, metrics),
    )
    response = handler.handle(
        {
            "Records": [
                {"messageId": "malformed", "body": "{"},
                {"messageId": "anydocs", "body": VALID_BODY.replace("receipt_v1", "delivery_proof_v1")},
                {
                    "messageId": "base64",
                    "body": '{"request_id":"base64","file_data":"YQ==","file_name":"a.jpg","template":"receipt_v1"}',
                },
            ]
        }
    )
    assert response["batchItemFailures"] == []
    assert len(metrics.results) == 3
    extraction_logs = [entry for entry in logger.entries if entry.message == "OCR extraction failed"]
    assert [entry.attributes["message_id"] for entry in extraction_logs] == ["malformed", "anydocs", "base64"]
    assert all(entry.attributes["request_id"] for entry in extraction_logs)


def test_sqs_extractor_exception_preserves_permanent_item_result() -> None:
    def extract(request: ExtractionRequest) -> Result:
        raise OSError()

    publisher = CollectingPublisher()
    response = SQSHandler(ExtractorStub(extract), publisher).handle(event("message", VALID_BODY))
    assert response["batchItemFailures"] == []
    assert len(publisher.published) == 1
    assert publisher.published[0].error is not None
    assert publisher.published[0].error.code == CODE_MAPPING_FAILED
    assert publisher.published[0].error.retryable is False


def test_sqs_emits_retry_and_publication_failure_metrics() -> None:
    retry_metrics = CaptureMetrics()
    retry_handler = SQSHandler(
        ExtractorStub(lambda request: failure_result(request, ExtractionError(CODE_TIMEOUT, "timeout", True))),
        CollectingPublisher(),
        Observability(CaptureLogger(), retry_metrics),
    )
    retry_handler.handle(event("retry", VALID_BODY))
    assert retry_metrics.counters == ["SQSRetries"]
    assert len(retry_metrics.results) == 1

    publication_metrics = CaptureMetrics()
    publication_handler = SQSHandler(
        ExtractorStub(lambda request: success_result(request, None)),
        CollectingPublisher(True),
        Observability(CaptureLogger(), publication_metrics),
    )
    publication_handler.handle(event("publication", VALID_BODY))
    assert publication_metrics.counters == ["SQSResultPublishFailures", "SQSRetries"]
    assert len(publication_metrics.results) == 1


def test_sqs_publisher_sends_exactly_one_result_object_per_message() -> None:
    class Client:
        def __init__(self) -> None:
            self.calls: list[dict[str, str]] = []

        def send_message(self, *, QueueUrl: str, MessageBody: str) -> object:
            self.calls.append({"QueueUrl": QueueUrl, "MessageBody": MessageBody})
            return {}

    client = Client()
    publisher = SQSPublisher(client, "queue")
    data = ReceiptV1(
        line_items=[
            LineItem(quantity=ExactDecimal("9007199254740993")),
        ]
    )
    result = success_result(valid_request(), data)
    publisher.publish(result)
    assert len(client.calls) == 1
    sent = client.calls[0]
    assert sent["QueueUrl"] == "queue"
    body = sent["MessageBody"]
    assert body.startswith("{")
    assert not body.startswith("[")
    assert '"quantity":9007199254740993' in body
    decoded = json.loads(body)
    assert decoded["request_id"] == result.request_id


def test_sqs_publisher_requires_configuration() -> None:
    result = success_result(valid_request(), None)
    for publisher in [SQSPublisher(None, "queue"), SQSPublisher(Clientless(), "")]:
        try:
            publisher.publish(result)
        except RuntimeError as error:
            assert "not configured" in str(error)
        else:
            raise AssertionError()


class Clientless:
    def send_message(self, *, QueueUrl: str, MessageBody: str) -> object:
        return {}


def test_sqs_extractor_absence_produces_retryable_configuration_result() -> None:
    logger = CaptureLogger()
    metrics = CaptureMetrics()
    handler = SQSHandler(None, CollectingPublisher(), Observability(logger, metrics))
    response = handler.handle(event("message", VALID_BODY))
    assert response["batchItemFailures"] == [{"itemIdentifier": "message"}]
    entry = next(entry for entry in logger.entries if entry.message == "OCR extraction failed")
    assert entry.attributes["error_code"] == CODE_CONFIGURATION
