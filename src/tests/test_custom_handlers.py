import json
from abc import ABC
from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal
from enum import Enum, IntEnum
from types import UnionType
from typing import Any, Generic, Literal, NamedTuple, Optional, TypeVar, Union, get_args

import pytest

import jserpy
from jserpy import _registry, deserialize_json, json_handler, serialize_json
from jserpy.jsonable import Jsonable

T = TypeVar("T")


@pytest.fixture(autouse=True)
def restore_global_registry():
    """Put the global registry and the "in use" flag back as they were, whatever the test registered."""
    registry = _registry._global_registry
    saved = registry._lookup, _registry.in_use
    yield
    registry._lookup, _registry.in_use = saved


class Money:
    def __init__(self, amount: Decimal, currency: str):
        self.amount = amount
        self.currency = currency

    def __eq__(self, other):
        return type(other) is Money and (self.amount, self.currency) == (other.amount, other.currency)

    def __hash__(self):
        return hash((self.amount, self.currency))


def encode_money(money):
    return {"amount": money.amount, "currency": money.currency}


def decode_money(data, cls):
    return cls(deserialize_json(data["amount"], Decimal), data["currency"])


@dataclass
class Order:
    total: Money
    tip: Optional[Money] = None


@dataclass
class Point:
    x: int
    y: int


@dataclass
class Point3D(Point):
    z: int = 0


@dataclass
class Chain:
    next: Optional["Chain"] = None


class Shape(ABC):
    pass


Shape.register(Point3D)


class Token(Jsonable):
    def __init__(self, text):
        self.text = text

    def __eq__(self, other):
        return type(other) is Token and self.text == other.text

    def to_json(self):
        return {"token": self.text}

    @classmethod
    def from_json(cls, data):
        return cls(data["token"])


class Color(str, Enum):
    RED = "red"


class Level(Enum):
    LOW = 1


class Priority(IntEnum):
    HIGH = 3


class UserId(str):
    pass


class Pair(NamedTuple):
    x: int
    y: int


class Tags(dict):
    pass


class Celsius(float):
    pass


class Box(Generic[T]):
    def __init__(self, item):
        self.item = item

    def __eq__(self, other):
        return type(other) is Box and self.item == other.item


EUR =Money(Decimal("1.50"), "EUR")
EUR_JSON = '{"amount": "1.50", "currency": "EUR"}'
MOMENT = datetime(2026, 1, 2, tzinfo=timezone.utc)
ENUMS = (Color.RED, Level.LOW, Priority.HIGH)
BY_NAME = {"encode": lambda member: member.name, "decode": lambda data, cls: cls[data]}
FLOAT_NOTATIONS = pytest.mark.parametrize(
    ("float_notation", "number"), [("repr", "1e+20"), ("plain", "100000000000000000000.0")]
)


def round_trip(value, cls):
    text = serialize_json(value)
    return text, deserialize_json(json.loads(text), cls)


def raising(error):
    def decode(data, cls):
        raise error

    return decode


@pytest.mark.parametrize(
    ("value", "cls", "text"),
    [
        pytest.param(EUR, Money, EUR_JSON, id="root"),
        pytest.param(Order(EUR), Order, f'{{"total": {EUR_JSON}, "tip": null}}', id="dataclass-field"),
        pytest.param([EUR], list[Money], f"[{EUR_JSON}]", id="list-item"),
        pytest.param({"a": EUR}, dict[str, Money], f'{{"a": {EUR_JSON}}}', id="dict-value"),
        pytest.param((1, EUR), tuple[int, Money], f"[1, {EUR_JSON}]", id="tuple-item"),
        pytest.param(frozenset({EUR}), frozenset[Money], f"[{EUR_JSON}]", id="set-item"),
        pytest.param(EUR, Optional[Money], EUR_JSON, id="optional"),
        pytest.param(None, Optional[Money], "null", id="optional-null"),
        pytest.param(EUR, Union[int, Money], EUR_JSON, id="union-member"),
        pytest.param("none", Union[Money, str], '"none"', id="union-other-member"),
    ],
)
def test_new_type_round_trips_wherever_a_built_in_type_can_be(value, cls, text):
    with pytest.raises(TypeError):
        serialize_json(EUR)

    jserpy.register(Money, encode=encode_money, decode=decode_money)

    assert round_trip(value, cls) == (text, value)


def test_result_of_encode_is_serialized_by_jserpy():
    # a dataclass that holds another custom type, which holds a Decimal
    jserpy.register(Money, encode=encode_money, decode=decode_money)
    jserpy.register(
        Box,
        encode=lambda box: Order(box.item),
        decode=lambda data, cls: cls(deserialize_json(data, Order).total),
    )

    assert round_trip(Box(EUR), Box) == (f'{{"total": {EUR_JSON}, "tip": null}}', Box(EUR))


def test_encode_that_returns_its_argument_raises_value_error():
    jserpy.register(Money, encode=lambda money: money, decode=decode_money)

    with pytest.raises(ValueError, match="Cyclic reference returned by registered JSON handler"):
        serialize_json([EUR])


@pytest.mark.parametrize(
    ("value", "encode", "decode", "custom_text", "built_in_text"),
    [
        pytest.param(
            MOMENT,
            lambda moment: int(moment.timestamp()),
            lambda data, cls: cls.fromtimestamp(data, timezone.utc),
            "1767312000",
            '"2026-01-02T00:00:00+00:00"',
            id="datetime",
        ),
        pytest.param(Level.LOW, BY_NAME["encode"], BY_NAME["decode"], '"LOW"', "1", id="enum"),
        pytest.param(
            Point(1, 2), lambda point: [point.x, point.y], lambda data, cls: cls(*data), "[1, 2]", '{"x": 1, "y": 2}',
            id="dataclass",
        ),
        pytest.param(
            Token("t"), lambda token: token.text, lambda data, cls: cls(data), '"t"', '{"token": "t"}', id="jsonable"
        ),
    ],
)
def test_override_of_a_built_in_handler_and_unregister_restores_it(value, encode, decode, custom_text, built_in_text):
    cls = type(value)
    jserpy.register(cls, encode=encode, decode=decode)
    assert round_trip(value, cls) == (custom_text, value)
    assert round_trip({"k": [value]}, dict[str, list[cls]]) == (f'{{"k": [{custom_text}]}}', {"k": [value]})

    jserpy.unregister(cls)
    assert round_trip(value, cls) == (built_in_text, value)


def test_subclasses_true_serves_every_enum_class():
    jserpy.register(Enum, subclasses=True, **BY_NAME)

    # a str-mixin member and an IntEnum member, which the stdlib encoder would write as a string and a number
    assert round_trip(ENUMS, tuple[Color, Level, Priority]) == ('["RED", "LOW", "HIGH"]', ENUMS)


def test_exact_registration_beats_inherited_and_nearest_base_wins():
    jserpy.register(Enum, subclasses=True, **BY_NAME)
    jserpy.register(IntEnum, subclasses=True, encode=lambda member: [member.value], decode=lambda data, cls: cls(*data))
    jserpy.register(Color, encode=lambda color: {"color": color.value}, decode=lambda data, cls: cls(data["color"]))

    assert round_trip(ENUMS, tuple[Color, Level, Priority]) == ('[{"color": "red"}, "LOW", [3]]', ENUMS)


def test_subclass_is_served_only_with_subclasses_true_and_never_a_virtual_one():
    as_list = {"encode": lambda point: [point.x, point.y], "decode": lambda data, cls: cls(*data)}
    jserpy.register(Point, **as_list)
    jserpy.register(Shape, subclasses=True, encode=lambda shape: "shape", decode=lambda data, cls: None)
    assert serialize_json(Point3D(1, 2, 3)) == '{"x": 1, "y": 2, "z": 3}'

    jserpy.register(Point, subclasses=True, replace=True, **as_list)
    assert round_trip(Point3D(1, 2), Point3D) == ("[1, 2]", Point3D(1, 2))


@pytest.mark.parametrize(
    ("value", "encode", "decode", "text"),
    [
        pytest.param(
            UserId("u1"), lambda user: {"id": str(user)}, lambda data, cls: cls(data["id"]), '{"id": "u1"}', id="str"
        ),
        pytest.param(
            Pair(1, 2), lambda pair: {"x": pair.x, "y": pair.y}, lambda data, cls: cls(**data), '{"x": 1, "y": 2}',
            id="named-tuple",
        ),
        pytest.param(
            Tags(b=True, a=True), lambda tags: sorted(tags), lambda data, cls: cls.fromkeys(data, True), '["a", "b"]',
            id="dict",
        ),
    ],
)
def test_subclass_of_a_json_native_type_reaches_its_handler(value, encode, decode, text):
    cls = type(value)
    jserpy.register(cls, encode=encode, decode=decode)

    for holder, holder_cls, holder_text in ((value, cls, text), ([value], list[cls], f"[{text}]")):
        restored_text, restored = round_trip(holder, holder_cls)
        assert (restored_text, restored) == (holder_text, holder)
        assert type(restored if holder is value else restored[0]) is cls


def test_generic_class_matches_by_origin_and_decode_receives_the_whole_annotation():
    annotations = []

    def decode_box(data, cls):
        annotations.append(cls)
        return Box(deserialize_json(data["item"], get_args(cls)[0]))

    jserpy.register(Money, encode=encode_money, decode=decode_money)
    jserpy.register(Box, encode=lambda box: {"item": box.item}, decode=decode_box)

    assert round_trip(Box(EUR), Box[Money]) == (f'{{"item": {EUR_JSON}}}', Box(EUR))
    assert annotations == [Box[Money]]


@pytest.mark.parametrize(
    "not_a_class",
    [list[int], Union[int, str], Optional[Money], Literal["a"], Any, T, None, "Money", EUR, "SECRET", ["SECRET"]],
)
def test_register_refuses_what_is_not_a_class(not_a_class):
    with pytest.raises(TypeError, match="Expected a class") as raised:
        jserpy.register(not_a_class, encode=encode_money, decode=decode_money)
    # the type of the argument, never the argument: it may be a value passed by mistake
    assert str(raised.value).endswith(f", got {type(not_a_class).__name__}")
    assert "SECRET" not in str(raised.value)


@pytest.mark.parametrize("reserved", [str, int, float, bool, type(None), list, tuple, dict, object, UnionType])
def test_register_refuses_the_reserved_types(reserved):
    with pytest.raises(TypeError, match=f"cannot be registered for {reserved.__name__}"):
        jserpy.register(reserved, encode=encode_money, decode=decode_money, subclasses=True)


def test_duplicate_registration_raises_unless_replace_is_true():
    jserpy.register(Money, encode=encode_money, decode=decode_money)

    with pytest.raises(ValueError, match="already registered"):
        jserpy.register(Money, encode=lambda money: money.currency, decode=decode_money)
    assert serialize_json(EUR) == EUR_JSON

    jserpy.register(Money, encode=lambda money: money.currency, decode=decode_money, replace=True)
    assert serialize_json(EUR) == '"EUR"'


def test_unregister_raises_key_error_for_a_class_that_is_not_registered_itself():
    with pytest.raises(KeyError):
        jserpy.unregister(Money)

    jserpy.register(Enum, subclasses=True, **BY_NAME)
    with pytest.raises(KeyError):
        jserpy.unregister(Color)
    assert serialize_json(Color.RED) == '"RED"'


def test_decode_is_never_called_with_null():
    calls = []
    jserpy.register(Money, encode=encode_money, decode=lambda data, cls: calls.append(data))

    assert deserialize_json(None, Optional[Money]) is None
    with pytest.raises(TypeError, match="got NoneType"):
        deserialize_json(None, Money)
    assert calls == []


def test_decode_receives_the_data_itself_not_a_copy():
    data = {"amount": "1.50", "currency": "EUR"}
    jserpy.register(Money, encode=encode_money, decode=lambda data, cls: data)

    assert deserialize_json([data], list[Money])[0] is data


@pytest.mark.parametrize("error", [ValueError("SECRET"), KeyError("SECRET"), ZeroDivisionError("SECRET")])
def test_mismatch_error_of_decode_becomes_a_chained_type_error_without_the_data(error):
    jserpy.register(Money, encode=encode_money, decode=raising(error))

    with pytest.raises(TypeError) as raised:
        deserialize_json("SECRET", Money)
    assert raised.value.__cause__ is error
    assert str(raised.value) == f"Invalid value for {Money}, got str"
    # a TypeError, so a union moves on to its next member
    assert deserialize_json("SECRET", Union[Money, str]) == "SECRET"


def test_depth_error_of_a_nested_call_in_decode_stays_a_value_error(monkeypatch):
    # jserpy's own error for input nested too deeply (here cyclic) is not a mismatch: it is not turned into a
    # TypeError, which would also make a union try its next member
    monkeypatch.setattr(json_handler, "_MAX_DESERIALIZE_DEPTH", 100)
    jserpy.register(
        Box, encode=lambda box: {"item": box.item}, decode=lambda data, cls: cls(deserialize_json(data["item"], Chain))
    )
    cyclic: dict[str, Any] = {}
    cyclic["next"] = cyclic

    for cls in (Box, Union[Box, dict]):
        with pytest.raises(ValueError) as raised:
            deserialize_json({"item": cyclic}, cls)
        assert type(raised.value) is ValueError and raised.value.__cause__ is None
        assert str(raised.value) == "JSON structure is nested too deeply to deserialize"


def test_type_error_of_decode_passes_unchanged_and_a_union_moves_on():
    error = TypeError("not money")
    jserpy.register(Money, encode=encode_money, decode=raising(error))

    with pytest.raises(TypeError) as raised:
        deserialize_json("x", Money)
    assert raised.value is error
    assert deserialize_json("x", Union[Money, str]) == "x"


@pytest.mark.parametrize("error", [RuntimeError("bug"), AttributeError("bug")])
def test_any_other_error_of_decode_passes_through_unchanged(error):
    jserpy.register(Money, encode=encode_money, decode=raising(error))

    with pytest.raises(type(error)) as raised:
        deserialize_json("x", Union[Money, str])
    assert raised.value is error


def test_custom_handler_comes_before_fallback_which_still_serves_other_types():
    jserpy.register(Money, encode=encode_money, decode=decode_money)

    text = serialize_json([EUR, Box(EUR)], fallback=lambda value: type(value).__name__)

    assert text == f'[{EUR_JSON}, "Box"]'


@FLOAT_NOTATIONS
def test_floats_in_the_result_of_encode_follow_float_notation(float_notation, number):
    jserpy.register(Box, encode=lambda box: {"item": box.item}, decode=lambda data, cls: cls(data["item"]))

    text = serialize_json({"box": Box(1e20)}, float_notation=float_notation)

    assert text == f'{{"box": {{"item": {number}}}}}'
    assert deserialize_json(json.loads(text), dict[str, Box]) == {"box": Box(1e20)}


@FLOAT_NOTATIONS
def test_float_subclass_reaches_its_handler_with_any_float_notation(float_notation, number):
    # without the handler it is written as the float it is: 1e+20, or 100000000000000000000.0 in the plain notation
    jserpy.register(Celsius, encode=lambda celsius: f"{float(celsius)} C", decode=lambda data, cls: cls(data[:-2]))

    text = serialize_json([Celsius(1e20), 1e20], float_notation=float_notation)

    assert text == f'["1e+20 C", {number}]'
    assert type(deserialize_json(json.loads(text), tuple[Celsius, float])[0]) is Celsius
