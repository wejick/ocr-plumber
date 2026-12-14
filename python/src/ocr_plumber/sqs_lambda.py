from __future__ import annotations

from collections.abc import Callable, Mapping

import boto3

from .config import config_from_env
from .errors import ConfigError
from .extract import Extractor
from .observability import append_lambda_context, production_observability
from .sqs import SQSBatchResponse, SQSClientLike, SQSEvent, SQSHandler, SQSPublisher
from .types import RequestContext
from .veryfi import VeryfiClient, VeryfiConfig

ProductionHandler = Callable[[SQSEvent, object | None], SQSBatchResponse]


def build_handler(
    env: Mapping[str, str] | None = None,
    sqs_client: SQSClientLike | None = None,
) -> ProductionHandler:
    config = config_from_env(env)
    if not config.output_queue_url:
        raise ConfigError.required("OUTPUT_QUEUE_URL")
    client = VeryfiClient(
        VeryfiConfig(
            api_key=config.veryfi_api_key,
            client_id=config.veryfi_client_id,
            base_url=config.veryfi_base_url,
            delivery_proof_blueprint=config.delivery_proof_blueprint,
            timeout_ms=config.veryfi_timeout_ms,
        )
    )
    publisher = SQSPublisher(
        sqs_client if sqs_client is not None else boto3.client("sqs"),
        config.output_queue_url,
    )
    observability = production_observability()
    sqs_handler = SQSHandler(
        Extractor(client),
        publisher,
        observability,
    )

    def handle(event: SQSEvent, context: object | None = None) -> SQSBatchResponse:
        append_lambda_context(observability, context)
        return sqs_handler.handle(event, RequestContext())

    return handle


handler = build_handler()
