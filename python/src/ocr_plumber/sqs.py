from __future__ import annotations

import logging
import re
from typing import Any, Protocol, TypedDict, cast

from aws_lambda_powertools.utilities.batch import BatchProcessor, EventType, process_partial_response
from aws_lambda_powertools.utilities.data_classes.sqs_event import SQSRecord

from .errors import PublisherError, failure_result
from .extract import ItemExtractor
from .http import decode_extraction_request
from .json import decode_json, stringify_json
from .observability import Observability, extract_with_observability, observe_result
from .types import (
    CODE_INVALID_REQUEST,
    TEMPLATE_DELIVERY_PROOF_V1,
    ExtractionError,
    ExtractionRequest,
    RequestContext,
    Result,
)

_ERROR_NAME = re.compile(r"^[A-Za-z][A-Za-z0-9]{0,63}$")

_batch_logger = logging.getLogger("ocr_plumber.batch")
_batch_logger.addHandler(logging.NullHandler())
_batch_logger.propagate = False


class _RetryRecordError(RuntimeError):
    pass


class SQSClientLike(Protocol):
    def send_message(self, *, QueueUrl: str, MessageBody: str) -> object: ...


class ResultPublisher(Protocol):
    def publish(self, result: Result) -> None: ...


class SQSMessage(TypedDict):
    messageId: str
    body: str


class SQSEvent(TypedDict):
    Records: list[SQSMessage]


class SQSBatchItemFailure(TypedDict):
    itemIdentifier: str


class SQSBatchResponse(TypedDict):
    batchItemFailures: list[SQSBatchItemFailure]


class SQSPublisher:
    def __init__(self, client: SQSClientLike | None, queue_url: str) -> None:
        self.client = client
        self.queue_url = queue_url

    def publish(self, result: Result) -> None:
        if self.client is None or not self.queue_url:
            raise PublisherError()
        self.client.send_message(
            QueueUrl=self.queue_url,
            MessageBody=stringify_json(result),
        )


class SQSHandler:
    def __init__(
        self,
        extractor: ItemExtractor | None,
        publisher: ResultPublisher | None,
        observability: Observability | None = None,
    ) -> None:
        self.extractor = extractor
        self.publisher = publisher
        self.observability = observability

    def handle(self, event: SQSEvent, context: RequestContext | None = None) -> SQSBatchResponse:
        processor = BatchProcessor(
            event_type=EventType.SQS,
            raise_on_entire_batch_failure=False,
            logger=_batch_logger,
        )
        response = process_partial_response(
            event=cast(dict[str, Any], event),
            record_handler=lambda record: self._handle_record(record, context),
            processor=processor,
        )
        return cast(SQSBatchResponse, response)

    def _handle_record(self, record: SQSRecord, context: RequestContext | None) -> None:
        message_id = record.message_id
        try:
            request = decode_sqs_request(record.body)
            validation_error = validate_sqs_request(request)
        except (TypeError, ValueError):
            request = ExtractionRequest(request_id=message_id)
            validation_error = ExtractionError(
                CODE_INVALID_REQUEST,
                "SQS body must contain one valid extraction object",
            )
        if validation_error is not None:
            result = failure_result(request, validation_error)
            observe_result(result, "sqs", 0, self.observability, message_id)
            if not self._publish(message_id, result):
                raise _RetryRecordError()
            return
        result = extract_with_observability(
            self.extractor,
            request,
            "sqs",
            context,
            self.observability,
            message_id,
        )
        if result.error is not None and result.error.retryable:
            if self.observability is not None:
                self.observability.metrics.increment("SQSRetries", result.template)
                self.observability.logger.warn(
                    "SQS extraction will be retried",
                    {
                        "message_id": message_id,
                        "request_id": result.request_id,
                        "template": result.template,
                        "error_code": result.error.code,
                    },
                )
            raise _RetryRecordError()
        if not self._publish(message_id, result):
            raise _RetryRecordError()

    def _publish(self, message_id: str, result: Result) -> bool:
        attributes: dict[str, str | int] = {
            "message_id": message_id,
            "request_id": result.request_id,
            "template": result.template,
            "status": result.status,
        }
        if result.error is not None:
            attributes["error_code"] = result.error.code
        try:
            self._publish_result(result)
        except Exception as error:
            if self.observability is not None:
                self.observability.metrics.increment("SQSResultPublishFailures", result.template)
                self.observability.metrics.increment("SQSRetries", result.template)
                error_name = type(error).__name__
                attributes["error_type"] = error_name if _ERROR_NAME.fullmatch(error_name) else "Error"
                report_error = self.observability.logger.error
                report_error("SQS result publication failed", attributes)
            return False
        if self.observability is not None:
            self.observability.logger.info("SQS result published", attributes)
        return True

    def _publish_result(self, result: Result) -> None:
        if self.publisher is None:
            raise PublisherError()
        self.publisher.publish(result)


def decode_sqs_request(body: str) -> ExtractionRequest:
    return decode_extraction_request(decode_json(body))


def validate_sqs_request(request: ExtractionRequest) -> ExtractionError | None:
    if request.template == TEMPLATE_DELIVERY_PROOF_V1:
        return ExtractionError(
            CODE_INVALID_REQUEST,
            "delivery_proof_v1 is supported only through HTTP",
        )
    if request.file_data:
        return ExtractionError(CODE_INVALID_REQUEST, "SQS supports file_url only")
    return None
