from __future__ import annotations

import pytest

from ocr_plumber.json import decode_json, stringify_json


def test_json_preserves_numeric_lexical_forms() -> None:
    text = '{"integer":9007199254740993,"decimal":1.2300e+2,"exponent":1E-10}'
    assert stringify_json(decode_json(text)) == text


def test_json_escapes_lone_surrogates_without_escaping_unicode() -> None:
    assert stringify_json(decode_json('"\\ud800"')) == '"\\ud800"'
    assert stringify_json("café") == '"café"'


def test_json_rejects_non_finite_constants() -> None:
    for text in ["NaN", "Infinity", "-Infinity"]:
        with pytest.raises(ValueError):
            decode_json(text)
