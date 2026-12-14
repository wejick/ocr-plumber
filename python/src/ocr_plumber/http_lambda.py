from __future__ import annotations

from collections.abc import Callable, Mapping

from .config import config_from_env
from .extract import Extractor
from .http import create_http_handler
from .lambda_http import FunctionUrlEvent, FunctionUrlResponse, create_function_url_handler
from .observability import append_lambda_context, production_observability
from .types import RequestContext
from .veryfi import VeryfiClient, VeryfiConfig

ProductionHandler = Callable[[FunctionUrlEvent, object | None], FunctionUrlResponse]


def build_handler(env: Mapping[str, str] | None = None) -> ProductionHandler:
    config = config_from_env(env)
    client = VeryfiClient(
        VeryfiConfig(
            api_key=config.veryfi_api_key,
            client_id=config.veryfi_client_id,
            base_url=config.veryfi_base_url,
            delivery_proof_blueprint=config.delivery_proof_blueprint,
            timeout_ms=config.veryfi_timeout_ms,
        )
    )
    observability = production_observability()
    application = create_function_url_handler(
        create_http_handler(
            Extractor(client),
            config.http_batch_limit,
            observability,
        )
    )

    def handle(event: FunctionUrlEvent, context: object | None = None) -> FunctionUrlResponse:
        append_lambda_context(observability, context)
        return application(event, RequestContext())

    return handle


handler = build_handler()
