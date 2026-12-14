from __future__ import annotations

import os
import re
import unicodedata
from collections.abc import Mapping
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from urllib.parse import urlsplit

from .errors import ConfigError

DEFAULT_VERYFI_BASE_URL = "https://api.veryfi.com"
DEFAULT_HTTP_BATCH_LIMIT = 10
DEFAULT_VERYFI_TIMEOUT_MS = 60_000
_DURATION_PART = re.compile(r"([0-9]+(?:\.[0-9]*)?|\.[0-9]+)(ns|us|µs|μs|ms|s|m|h)")
_INTEGER = re.compile(r"^[+-]?[0-9]+$")
_PORT = re.compile(r"^\+?[0-9]+$")
_BAD_ESCAPE = re.compile(r"%(?![0-9A-Fa-f]{2})")


@dataclass(frozen=True, slots=True)
class Config:
    veryfi_base_url: str
    veryfi_client_id: str
    veryfi_api_key: str
    delivery_proof_blueprint: str
    http_batch_limit: int
    veryfi_timeout_ms: int | float
    output_queue_url: str
    port: str


def parse_go_duration_ms(value: str) -> int | float | None:
    if value in {"0", "+0", "-0"}:
        return 0
    sign = Decimal(-1) if value.startswith("-") else Decimal(1)
    input_value = value[1:] if value.startswith(("+", "-")) else value
    if not input_value:
        return None
    multipliers = {
        "h": Decimal(3_600_000),
        "m": Decimal(60_000),
        "s": Decimal(1_000),
        "ms": Decimal(1),
        "us": Decimal("0.001"),
        "µs": Decimal("0.001"),
        "μs": Decimal("0.001"),
        "ns": Decimal("0.000001"),
    }
    position = 0
    total = Decimal(0)
    try:
        while position < len(input_value):
            match = _DURATION_PART.match(input_value, position)
            if match is None:
                return None
            total += Decimal(match.group(1)) * multipliers[match.group(2)]
            position = match.end()
    except (InvalidOperation, ValueError, OverflowError):
        return None
    if position == 0:
        return None
    total *= sign
    if not total.is_finite():
        return None
    if total == total.to_integral_value():
        try:
            return int(total)
        except (ValueError, OverflowError):
            return None
    try:
        converted = float(total)
    except (ValueError, OverflowError):
        return None
    return converted if converted != float("inf") and converted != float("-inf") else None


def config_from_env(env: Mapping[str, str] | None = None) -> Config:
    source = os.environ if env is None else env
    base_url = source.get("VERYFI_BASE_URL", "").strip().rstrip("/") or DEFAULT_VERYFI_BASE_URL
    client_id = source.get("VERYFI_CLIENT_ID", "").strip()
    api_key = source.get("VERYFI_API_KEY", "").strip()
    blueprint = source.get("VERYFI_DELIVERY_PROOF_BLUEPRINT", "").strip()
    output_queue_url = source.get("OUTPUT_QUEUE_URL", "").strip()
    port = source.get("PORT", "").strip() or "8080"
    batch_limit = DEFAULT_HTTP_BATCH_LIMIT
    timeout_ms: int | float = DEFAULT_VERYFI_TIMEOUT_MS
    if not client_id:
        raise ConfigError.required("VERYFI_CLIENT_ID")
    if not api_key:
        raise ConfigError.required("VERYFI_API_KEY")
    _validate_config_base_url(base_url)
    configured_limit = source.get("HTTP_BATCH_LIMIT", "").strip()
    if configured_limit:
        if not _INTEGER.fullmatch(configured_limit):
            raise ConfigError.batch_limit()
        try:
            batch_limit = int(configured_limit)
        except ValueError:
            raise ConfigError.batch_limit() from None
        if batch_limit < 1 or batch_limit > 100:
            raise ConfigError.batch_limit()
    configured_timeout = source.get("VERYFI_TIMEOUT", "").strip()
    if configured_timeout:
        parsed_timeout = parse_go_duration_ms(configured_timeout)
        if parsed_timeout is None or parsed_timeout < 1_000 or parsed_timeout > 300_000:
            raise ConfigError.timeout()
        timeout_ms = parsed_timeout
    if not _PORT.fullmatch(port):
        raise ConfigError.port()
    try:
        port_number = int(port)
    except ValueError:
        raise ConfigError.port() from None
    if port_number < 1 or port_number > 65_535:
        raise ConfigError.port()
    return Config(
        veryfi_base_url=base_url,
        veryfi_client_id=client_id,
        veryfi_api_key=api_key,
        delivery_proof_blueprint=blueprint,
        http_batch_limit=batch_limit,
        veryfi_timeout_ms=timeout_ms,
        output_queue_url=output_queue_url,
        port=port,
    )


def _validate_config_base_url(value: str) -> None:
    origin_error = ConfigError.base_url_origin()
    path_error = ConfigError.base_url_path()
    try:
        parsed = urlsplit(value)
        _ = parsed.port
    except ValueError as error:
        raise origin_error from error
    authority = value.split("://", 1)[1].split("/", 1)[0] if "://" in value else ""
    if (
        not parsed.hostname
        or parsed.scheme.lower() not in {"http", "https"}
        or parsed.username is not None
        or parsed.password is not None
        or "@" in authority
        or "?" in value
        or "#" in value
    ):
        raise origin_error
    if any(unicodedata.category(character) == "Cc" for character in value) or " " in value or _BAD_ESCAPE.search(value):
        raise path_error
    separator = value.find("://")
    remainder = value[separator + 3 :] if separator >= 0 else ""
    slash = remainder.find("/")
    raw_path = remainder[slash:] if slash >= 0 else ""
    if raw_path not in {"", "/"} or parsed.path not in {"", "/"}:
        raise path_error
