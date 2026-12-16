import json
import math
import random
import re
import struct
import sys
from dataclasses import dataclass, field
from decimal import Decimal
from enum import Enum

import pytest

from jserpy import serialize_json, serialize_json_as_obj
from jserpy.json_handler import _SerializationContext
from jserpy.jsonable import Jsonable

E30 = "1000000000000000000000000000000.0"
# A JSON string, or (group 1) a JSON number with an exponent
TOKEN = re.compile(r'"[^"\\]*(?:\\.[^"\\]*)*"|(-?\d+(?:\.\d+)?e[+-]\d+)')


def plain(value, **options):
    return serialize_json(value, float_notation="plain", **options)


def reference(text):
    """The slow and obvious way: rewrite the numbers that have an exponent in JSON text of the "repr" notation."""
    def rewrite(match):
        if match.group(1) is None:
            return match.group(0)
        digits = format(Decimal(match.group(1)), "f")
        return digits if "." in digits else digits + ".0"

    return TOKEN.sub(rewrite, text)


def float_tokens(text):
    tokens = []
    json.loads(text, parse_float=lambda token: tokens.append(token) or float(token))
    return tokens


def types(value):
    if isinstance(value, dict):
        return {key: types(item) for key, item in value.items()}
    if isinstance(value, list):
        return [types(item) for item in value]
    return type(value)


class Weight(float):
    def __repr__(self):
        return "Weight"

    def __abs__(self):
        return 1.0


class Celsius(float, Jsonable):
    def to_json(self):
        return {"celsius": float(self)}

    @classmethod
    def from_json(cls, data):
        return cls(data["celsius"])


class Level(Enum):
    HIGH = 1e30


class Unknown:
    pass


@dataclass(frozen=True)
class Point:
    x: float
    y: float = 2.5


@dataclass
class Measurement:
    value: float
    amount: Decimal
    readings: list[float]
    meta: dict[str, object]
    pair: tuple[float, int]
    tags: frozenset[float] = field(default_factory=frozenset)


LOOKALIKE = "0123456789abcdef0123456789abcdef1000.0" + "0123456789abcdef0123456789abcdef"
DOCUMENT = {
    "big": 1e30, "negative": -1e30, "e16": 1e16, "below_e16": 9999999999999998.0, "e22": 1e22, "e23": 1e23,
    "largest": 1.7976931348623157e308, "small": 1e-05, "smallest": 5e-324, "e-4": 0.0001,
    "digits": -1.2345678901234567e-07, "ordinary": 1.25, "one": 1.0, "zero": 0.0, "negative_zero": -0.0,
    "int": 42, "big_int": 10**40, "true": True, "none": None,
    "text": "1e+30", "quoted": 'say "1e+30" \\ 2e-05', "lookalike": LOOKALIKE, "שלום": 3e-9,
    "nested": [1e20, [2.5e-10, {"x": -3e-7}], (4e17, "t")],
    "measurement": Measurement(1e21, Decimal("1e30"), [1e-9, 2.0], {"k": 6e25}, (7e-12, 3), frozenset({0.5, 1e30})),
    "weight": Weight(8e18), "celsius": Celsius(9e-6), "level": Level.HIGH,
}


@pytest.mark.parametrize("value, expected", [
    (1e30, E30), (-1e30, "-" + E30), (1e16, "10000000000000000.0"), (-1.5e16, "-15000000000000000.0"),
    (1.2345678901234568e16, "12345678901234568.0"), (1e-05, "0.00001"), (-9.999e-05, "-0.00009999"),
    (5e-324, "0." + "0" * 323 + "5"), (1.25, "1.25"), (-1.25, "-1.25"), (1.0, "1.0"), (0.0001, "0.0001"),
    (9999999999999998.0, "9999999999999998.0"), (0.0, "0.0"), (-0.0, "-0.0"),
    (42, "42"), (-(10**40), "-" + str(10**40)), (True, "true"), (None, "null"), ("1e+30", '"1e+30"'),
])
def test_root_values(value, expected):
    assert plain(value) == expected


def test_document_keeps_values_and_types():
    text = plain(DOCUMENT)
    loaded = json.loads(text)

    assert text == reference(serialize_json(DOCUMENT))
    assert loaded == json.loads(serialize_json(DOCUMENT))
    assert types(loaded) == types(json.loads(serialize_json(DOCUMENT)))
    tokens = float_tokens(text)
    assert len(tokens) == 30
    assert all("e" not in token.lower() and "." in token for token in tokens)
    assert (loaded["big_int"], loaded["text"], loaded["lookalike"]) == (10**40, "1e+30", LOOKALIKE)
    assert loaded["measurement"]["amount"] == "1E+30"


@pytest.mark.parametrize("options", [
    {"indent": 2}, {"indent": "\t"}, {"separators": (",", ":")}, {"sort_keys": True}, {"ensure_ascii": False},
    {"indent": 1, "separators": (", ", " : "), "sort_keys": True, "ensure_ascii": False, "allow_nan": False},
])
def test_formatting_options(options):
    text = plain(DOCUMENT, **options)

    assert text == reference(serialize_json(DOCUMENT, **options))
    assert text.count(E30) == 4


@pytest.mark.parametrize("members", [
    {0.5, 2.5, 1e30, 1e-5, 3e16, -4e20},
    {1e30, 1e-5, 10.5, "x", 3, None},
    {(1e30, 1), (2.5, 2), (1e-7, frozenset({5e18, 1.5}))},
    frozenset({frozenset({1e20, 1.0}), frozenset({3e-9})}),
    {Point(1e30), Point(2e-6, 1e17), Point(1.5)},
])
def test_sets_keep_their_order(members):
    measurement = Measurement(1e30, Decimal(1), [], {"s": members}, (1e30, 1))
    for value in (members, [members, 1e30], {"s": members}, measurement):
        text = plain(value)
        assert text == reference(serialize_json(value))
        assert all("e" not in token for token in float_tokens(text))


def test_mapping_keys_are_unchanged():
    value = {
        1e30: "float", -2e-7: 1e30, (1e30, 2): "tuple",
        (frozenset({1e30, 1.5}), 1e-7): 2e-7, "nested": {(1e-5,): [2e-5, {3e16: 3e16}]},
    }
    text = plain(value, sort_keys=True)

    assert text == reference(serialize_json(value, sort_keys=True))
    assert plain({Level.HIGH: 1.5e20, (1e30, 2.5): 1e30}) == (
        '{"1e+30": 150000000000000000000.0, "[1e+30, 2.5]": ' + E30 + "}"
    )
    assert list(json.loads(plain(value))) == ["1e+30", "-2e-07", "[1e+30, 2]", "[[1.5, 1e+30], 1e-07]", "nested"]


def test_non_finite_floats_follow_allow_nan():
    value = [float("nan"), float("inf"), float("-inf"), 1e30]

    assert plain(value) == "[NaN, Infinity, -Infinity, " + E30 + "]"
    for non_finite in value[:3]:
        with pytest.raises(ValueError):
            plain({"values": [1e30, non_finite]}, allow_nan=False)


def test_fallback_and_jsonable_results_are_plain():
    assert plain(Unknown(), fallback=lambda value: 1e30) == E30
    assert plain({"u": Unknown()}, fallback=lambda value: {"v": 1e30, "w": [2e-7, {1e30}]}) == (
        '{"u": {"v": ' + E30 + ', "w": [0.0000002, [' + E30 + "]]}}"
    )
    assert plain(Celsius(9e-6)) == '{"celsius": 0.000009}'
    assert plain([Celsius(-9e20)]) == '[{"celsius": -900000000000000000000.0}]'


def test_float_subclass_is_written_as_the_float():
    assert plain(Weight(8e18)) == "8000000000000000000.0"
    assert plain([Weight(1.5), Weight(-2e-9)]) == "[1.5, -0.000000002]"


def test_numpy_values():
    np = pytest.importorskip("numpy")
    value = {
        "float64": np.float64(1e30), "float32": np.float32(1e-5), "array": np.array([[1e20, 1.5], [3e-8, -0.0]]),
        "ints": np.array([10**18, 1]), "set": {np.float64(2e16), np.float64(0.5)},
    }
    text = plain(value)

    assert text == reference(serialize_json(value))
    assert json.loads(text)["array"] == [[1e20, 1.5], [3e-8, -0.0]]
    assert len(float_tokens(text)) == 8 and all("e" not in token for token in float_tokens(text))


def test_deep_nesting():
    # Python 3.10 and 3.11 count the levels of the C encoder against the recursion limit
    depth = 5000 if sys.version_info >= (3, 12) else 500
    root = level = []
    for _ in range(depth):
        level.extend([1e30, []])
        level = level[1]

    assert plain(root).count(E30) == depth


def test_plain_text_is_the_same_number():
    rng = random.Random(20261217)
    edges = [
        1e16, math.nextafter(1e16, 0), math.nextafter(1e16, math.inf), 1e-4, math.nextafter(1e-4, 0),
        math.nextafter(1e-4, 1), 2.0**53, 2.0**63, 5e-324, 2.2250738585072014e-308, 1.7976931348623157e308,
    ]
    bit_patterns = (struct.unpack("<d", rng.randbytes(8))[0] for _ in range(60_000))
    values = edges + [-value for value in edges] + [value for value in bit_patterns if math.isfinite(value)]
    values += [rng.uniform(-1, 1) * 10.0 ** rng.randint(-30, 30) for _ in range(40_000)]

    tokens = float_tokens(plain(values))

    assert len(tokens) == len(values)
    rewritten = 0
    for value, token in zip(values, tokens):
        text = repr(value)
        assert float(token) == value and Decimal(token) == Decimal(text)
        assert "e" not in token and "." in token
        assert ("e" in text) == (abs(value) >= 1e16 or 0.0 < abs(value) < 1e-4)
        if "e" in text:
            rewritten += 1
        else:
            assert token == text
    assert rewritten > 50_000


def test_default_notation_is_unchanged():
    assert serialize_json(DOCUMENT, float_notation="repr") == serialize_json(DOCUMENT)
    assert serialize_json([1e30, 1e-05]) == "[1e+30, 1e-05]"
    assert plain({"no": "exponent", "n": [1, 2.5]}) == serialize_json({"no": "exponent", "n": [1, 2.5]})
    assert serialize_json_as_obj({"b": 1e30, "s": {1e-5}}) == {"b": 1e30, "s": [1e-5]}
    assert plain(serialize_json_as_obj(DOCUMENT)) == plain(DOCUMENT)


@pytest.mark.parametrize("notation", ["fixed", "PLAIN", "", None, True, 1, ["plain"]])
def test_unknown_notation_raises_value_error(notation):
    with pytest.raises(ValueError) as error:
        serialize_json(Unknown(), float_notation=notation)

    assert str(error.value) == 'float_notation must be "repr" or "plain"'


def test_marker_mismatch_is_an_internal_error():
    context = _SerializationContext(fallback=None, allow_nan=True, float_notation="plain")
    prepared = context.prepare([1e30, 2e-7])

    assert context.unmark_floats(json.dumps(prepared)) == "[" + E30 + ", 0.0000002]"
    for damaged in (json.dumps(prepared[:1]), json.dumps(json.dumps(prepared))):
        with pytest.raises(RuntimeError) as error:
            context.unmark_floats(damaged)
        assert str(error.value) == "Internal error: float markers do not match the encoded JSON text"
