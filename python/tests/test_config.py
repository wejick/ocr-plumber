from __future__ import annotations

import pytest

from ocr_plumber.config import (
    DEFAULT_HTTP_BATCH_LIMIT,
    DEFAULT_VERYFI_BASE_URL,
    DEFAULT_VERYFI_TIMEOUT_MS,
    config_from_env,
    parse_go_duration_ms,
)


def environment() -> dict[str, str]:
    return {
        "VERYFI_CLIENT_ID": "client",
        "VERYFI_API_KEY": "key",
        "VERYFI_BASE_URL": "",
        "VERYFI_DELIVERY_PROOF_BLUEPRINT": "",
        "HTTP_BATCH_LIMIT": "",
        "VERYFI_TIMEOUT": "",
        "OUTPUT_QUEUE_URL": "",
        "PORT": "",
    }


def test_config_defaults() -> None:
    config = config_from_env(environment())
    assert config.veryfi_base_url == DEFAULT_VERYFI_BASE_URL
    assert config.http_batch_limit == DEFAULT_HTTP_BATCH_LIMIT
    assert config.veryfi_timeout_ms == DEFAULT_VERYFI_TIMEOUT_MS
    assert config.port == "8080"


def test_config_overrides() -> None:
    env = environment()
    env.update(
        VERYFI_BASE_URL=" https://example.com/ ",
        HTTP_BATCH_LIMIT="25",
        VERYFI_TIMEOUT="15s",
        PORT="9000",
        VERYFI_DELIVERY_PROOF_BLUEPRINT=" proof ",
        OUTPUT_QUEUE_URL=" queue ",
    )
    config = config_from_env(env)
    assert config.veryfi_base_url == "https://example.com"
    assert config.http_batch_limit == 25
    assert config.veryfi_timeout_ms == 15_000
    assert config.port == "9000"
    assert config.delivery_proof_blueprint == "proof"
    assert config.output_queue_url == "queue"


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("VERYFI_CLIENT_ID", ""),
        ("VERYFI_API_KEY", ""),
        ("VERYFI_BASE_URL", "file:///tmp/veryfi"),
        ("VERYFI_BASE_URL", "https://user:pass@example.com"),
        ("VERYFI_BASE_URL", "https://@example.com"),
        ("VERYFI_BASE_URL", "https://example.com/api"),
        ("VERYFI_BASE_URL", "https://example.com/./"),
        ("VERYFI_BASE_URL", "https://example.com?x=1"),
        ("VERYFI_BASE_URL", "https://example.com?"),
        ("VERYFI_BASE_URL", "https://example.com#"),
        ("VERYFI_BASE_URL", "https://example.com/%zz"),
        ("VERYFI_BASE_URL", "https://example.com:bad"),
        ("HTTP_BATCH_LIMIT", "many"),
        ("HTTP_BATCH_LIMIT", "0"),
        ("HTTP_BATCH_LIMIT", "101"),
        ("HTTP_BATCH_LIMIT", "1.5"),
        ("VERYFI_TIMEOUT", "soon"),
        ("VERYFI_TIMEOUT", "0s"),
        ("VERYFI_TIMEOUT", "6m"),
        ("VERYFI_TIMEOUT", "1"),
        ("PORT", "http"),
        ("PORT", "000"),
        ("PORT", "-1"),
        ("PORT", "65536"),
    ],
)
def test_config_rejects_invalid_values(key: str, value: str) -> None:
    env = environment()
    env[key] = value
    with pytest.raises(ValueError):
        config_from_env(env)


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("0", 0),
        ("+0", 0),
        ("-0", 0),
        ("1m30s", 90_000),
        ("1.5s", 1_500),
        ("500ms", 500),
        ("1.5ms", 1.5),
        ("500us", 0.5),
        ("500µs", 0.5),
        ("500μs", 0.5),
        ("500ns", 0.0005),
        ("1h2m3.5s", 3_723_500),
        ("1.s", 1_000),
        (".5s", 500),
    ],
)
def test_parse_go_duration(value: str, expected: int | float) -> None:
    assert parse_go_duration_ms(value) == expected


@pytest.mark.parametrize("value", ["", "+", "1", "1ss", "s1", "1 s", "1S", "1e3s", "--1s"])
def test_parse_go_duration_rejects_invalid(value: str) -> None:
    assert parse_go_duration_ms(value) is None


@pytest.mark.parametrize(
    ("key", "message"),
    [
        ("HTTP_BATCH_LIMIT", "HTTP_BATCH_LIMIT must be between 1 and 100"),
        ("PORT", "PORT must be a valid nonzero port"),
    ],
)
def test_config_handles_arbitrarily_long_integers(key: str, message: str) -> None:
    env = environment()
    env[key] = "9" * 5_000
    with pytest.raises(ValueError) as captured:
        config_from_env(env)
    assert str(captured.value) == message


def test_config_accepts_boundaries() -> None:
    minimum = environment()
    minimum.update(VERYFI_TIMEOUT="1s", HTTP_BATCH_LIMIT="1", PORT="1")
    assert config_from_env(minimum).veryfi_timeout_ms == 1_000
    maximum = environment()
    maximum.update(VERYFI_TIMEOUT="5m", HTTP_BATCH_LIMIT="100", PORT="65535")
    config = config_from_env(maximum)
    assert config.veryfi_timeout_ms == 300_000
    assert config.http_batch_limit == 100
    assert config.port == "65535"
