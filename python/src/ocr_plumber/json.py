from __future__ import annotations

import json
import math
from collections.abc import Mapping, Sequence
from dataclasses import fields, is_dataclass
from decimal import Decimal
from typing import cast

from .errors import JsonSerializationError, JsonValueError
from .numbers import ExactDecimal

type JsonValue = bool | int | Decimal | str | list[JsonValue] | dict[str, JsonValue] | None


def _invalid_constant(value: str) -> None:
    raise JsonValueError()


def json_decoder() -> json.JSONDecoder:
    return json.JSONDecoder(
        parse_float=ExactDecimal,
        parse_int=ExactDecimal,
        parse_constant=_invalid_constant,
    )


def decode_json(text: str) -> JsonValue:
    return cast(JsonValue, json_decoder().decode(text))


def stringify_json(value: object) -> str:
    return _encode(value)


def _encode(value: object) -> str:
    if value is None:
        return "null"
    if value is True:
        return "true"
    if value is False:
        return "false"
    if isinstance(value, str):
        encoded = json.dumps(value, ensure_ascii=False, separators=(",", ":"))
        return encoded.encode("utf-8", errors="backslashreplace").decode("utf-8")
    if isinstance(value, Decimal):
        if not value.is_finite():
            raise JsonValueError()
        return str(value)
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        if not math.isfinite(value):
            raise JsonValueError()
        return json.dumps(value, allow_nan=False, separators=(",", ":"))
    if is_dataclass(value) and not isinstance(value, type):
        parts: list[str] = []
        for item in fields(value):
            if item.metadata.get("json_exclude", False):
                continue
            item_value = getattr(value, item.name)
            if item_value is None and item.metadata.get("json_omit_none", False):
                continue
            name = str(item.metadata.get("json_name", item.name))
            parts.append(f"{_encode(name)}:{_encode(item_value)}")
        return "{" + ",".join(parts) + "}"
    if isinstance(value, Mapping):
        parts = []
        for key, item_value in value.items():
            if not isinstance(key, str):
                raise JsonSerializationError()
            parts.append(f"{_encode(key)}:{_encode(item_value)}")
        return "{" + ",".join(parts) + "}"
    if isinstance(value, Sequence) and not isinstance(value, str | bytes | bytearray):
        return "[" + ",".join(_encode(item) for item in value) + "]"
    raise JsonSerializationError()
