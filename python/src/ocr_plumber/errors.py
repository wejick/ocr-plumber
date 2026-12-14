from __future__ import annotations

from .types import (
    CODE_MAPPING_FAILED,
    STATUS_FAILED,
    STATUS_SUCCEEDED,
    ExtractionData,
    ExtractionError,
    ExtractionRequest,
    Result,
)


class ConfigError(ValueError):
    @classmethod
    def required(cls, name: str) -> ConfigError:
        return cls(f"{name} is required")

    @classmethod
    def base_url_origin(cls) -> ConfigError:
        return cls("VERYFI_BASE_URL must be an HTTP(S) origin")

    @classmethod
    def base_url_path(cls) -> ConfigError:
        return cls("VERYFI_BASE_URL must not contain a path")

    @classmethod
    def batch_limit(cls) -> ConfigError:
        return cls("HTTP_BATCH_LIMIT must be between 1 and 100")

    @classmethod
    def timeout(cls) -> ConfigError:
        return cls("VERYFI_TIMEOUT must be between 1s and 5m")

    @classmethod
    def port(cls) -> ConfigError:
        return cls("PORT must be a valid nonzero port")


class RequestDecodeError(ValueError):
    def __init__(self) -> None:
        super().__init__("request body must be a valid JSON array")


class TrailingRequestError(ValueError):
    def __init__(self) -> None:
        super().__init__("request body must contain only one JSON array")


class RequestFieldError(TypeError):
    pass


class ProviderDecodeError(TypeError):
    pass


class JsonValueError(ValueError):
    pass


class JsonSerializationError(TypeError):
    pass


class Base64DecodeError(ValueError):
    pass


class PublisherError(RuntimeError):
    def __init__(self) -> None:
        super().__init__("SQS publisher is not configured")


def mapping_failure(cause: BaseException | None = None) -> ExtractionError:
    return ExtractionError(CODE_MAPPING_FAILED, "Veryfi response could not be mapped", cause=cause)


def failure_result(request: ExtractionRequest, error: BaseException) -> Result:
    extraction_error = error if isinstance(error, ExtractionError) else mapping_failure(error)
    return Result(
        request_id=request.request_id,
        status=STATUS_FAILED,
        template=request.template,
        error=extraction_error,
    )


def success_result(request: ExtractionRequest, data: ExtractionData | dict[str, object] | None) -> Result:
    return Result(
        request_id=request.request_id,
        status=STATUS_SUCCEEDED,
        template=request.template,
        data=data,
    )
