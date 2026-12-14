from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from typing import Self


@dataclass(frozen=True, slots=True)
class ExactDecimal(Decimal):
    text: str

    def __new__(cls, value: str) -> Self:
        try:
            instance = super().__new__(cls, value)
        except InvalidOperation:
            instance = super().__new__(cls, 0)
        object.__setattr__(instance, "text", value)
        return instance

    def __str__(self) -> str:
        return self.text
