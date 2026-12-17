import json
from dataclasses import dataclass
from decimal import Decimal
from enum import Enum
from types import MappingProxyType
from typing import Generic, Mapping, TypeVar, Union, get_args
from uuid import UUID

import pytest

import jserpy
from jserpy import Codec, deserialize_json, serialize_json
from test_codec import round_trip
# `restore_global_registry` is an autouse fixture: importing it makes it apply to the tests of this module too
from test_custom_handlers import (  # noqa: F401
    BY_NAME, EUR, FLOAT_NOTATIONS, Celsius, Color, Level, Money, Pair, Priority, UserId, restore_global_registry,
)
from test_mapping_keys import OddString

T = TypeVar("T")
USD = Money(Decimal("2"), "USD")
MONEY_KEY = f"{Money.__module__}.Money"


def encode_money_key(money):
    return f"{money.amount} {money.currency}"


def decode_money_key(data, cls):
    amount, currency = data.split(" ")
    return cls(Decimal(amount), currency)


@dataclass
class Ledger:
    balances: dict[Money, int]


@dataclass(frozen=True)
class Cell(Generic[T]):
    item: T


def key_types(mapping):
    return [type(key) for key in mapping]


@pytest.mark.parametrize(
    ("value", "cls", "text"),
    [
        pytest.param({EUR: 1, USD: 2}, dict[Money, int], '{"1.50 EUR": 1, "2 USD": 2}', id="dict"),
        pytest.param({EUR: [EUR]}, Mapping[Money, list[Money]], '{"1.50 EUR": ["1.50 EUR"]}', id="mapping"),
        pytest.param(MappingProxyType({EUR: 1}), MappingProxyType[Money, int], '{"1.50 EUR": 1}', id="mapping-proxy"),
        pytest.param(Ledger({EUR: 1}), Ledger, '{"balances": {"1.50 EUR": 1}}', id="dataclass-field"),
        pytest.param(
            {"a": {EUR: {USD: 1}}}, dict[str, dict[Money, dict[Money, int]]], '{"a": {"1.50 EUR": {"2 USD": 1}}}',
            id="nested",
        ),
    ],
)
def test_custom_type_round_trips_as_a_mapping_key(value, cls, text):
    with pytest.raises(TypeError, match=f"^Unsupported JSON mapping key type: {MONEY_KEY}$"):
        serialize_json(value)

    jserpy.register(Money, encode=encode_money_key, decode=decode_money_key)

    restored_text, restored = round_trip(value, cls)
    assert (restored_text, restored) == (text, value)
    assert type(restored) is type(value)


@pytest.mark.parametrize("encoded", [{"amount": "SECRET"}, ["SECRET"], 150, 1.5, True, None, b"SECRET", EUR])
def test_key_whose_encode_does_not_return_a_str_raises_type_error(encoded):
    jserpy.register(Money, encode=lambda money: encoded, decode=decode_money_key)

    for float_notation in ("repr", "plain"):
        with pytest.raises(TypeError) as raised:
            serialize_json({USD: 1}, float_notation=float_notation)
        # the types of the key and of the result, never the values
        assert str(raised.value) == (
            f"Unsupported JSON mapping key type: {MONEY_KEY} "
            f"(its custom handler encodes it as {type(encoded).__name__}, not str)"
        )


def test_key_encode_that_returns_its_argument_raises_value_error_as_for_a_value():
    jserpy.register(UserId, encode=lambda user: user, decode=lambda data, cls: cls(data))

    for value in ([UserId("u1")], {UserId("u1"): 1}):
        with pytest.raises(ValueError, match="Cyclic reference returned by registered JSON handler"):
            serialize_json(value)


@pytest.mark.parametrize("other_key", [Money(Decimal("9"), "EUR"), "EUR"])
def test_keys_that_encode_to_the_same_text_raise_the_collision_error(other_key):
    jserpy.register(Money, encode=lambda money: money.currency, decode=decode_money_key)

    with pytest.raises(ValueError, match="^JSON mapping key collision detected$"):
        serialize_json({EUR: "LEFT_PAYLOAD", other_key: "RIGHT_PAYLOAD"})


@pytest.mark.parametrize(
    ("key", "handler", "built_in_text", "custom_text"),
    [
        pytest.param(
            UUID(int=1), {"encode": lambda uuid: uuid.hex, "decode": lambda data, cls: cls(hex=data)},
            "00000000-0000-0000-0000-000000000001", "00000000000000000000000000000001", id="uuid",
        ),
        pytest.param(Level.LOW, BY_NAME, "1", "LOW", id="enum"),
        pytest.param(Color.RED, BY_NAME, "red", "RED", id="str-enum"),
        pytest.param(Priority.HIGH, BY_NAME, "3", "HIGH", id="int-enum"),
        pytest.param(
            Pair(1, 2),
            {"encode": lambda pair: f"{pair.x}x{pair.y}", "decode": lambda data, cls: cls(*map(int, data.split("x")))},
            "[1, 2]", "1x2", id="named-tuple",
        ),
    ],
)
def test_custom_handler_of_a_built_in_key_type_changes_the_key_text(key, handler, built_in_text, custom_text):
    value, cls = {key: [key]}, dict[type(key), list[type(key)]]
    built_in = round_trip(value, cls)
    assert json.loads(built_in[0]).keys() == {built_in_text} and built_in[1] == value

    jserpy.register(type(key), **handler)
    text, restored = round_trip(value, cls)
    assert (text, restored) == (json.dumps({custom_text: [custom_text]}), value)
    # not the str or the int that a member of a mixin enum is equal to
    assert key_types(restored) == [type(key)]

    jserpy.unregister(type(key))
    assert round_trip(value, cls) == built_in


def test_handler_registered_with_subclasses_true_serves_the_keys_of_every_subclass():
    jserpy.register(Enum, subclasses=True, **BY_NAME)
    value = {Color.RED: {Level.LOW: 1}, Priority.HIGH: {}}

    assert serialize_json(value) == '{"RED": {"LOW": 1}, "HIGH": {}}'
    restored = deserialize_json({"RED": {"LOW": 1}}, dict[Color, dict[Level, int]])
    assert key_types(restored) == [Color] and restored == {Color.RED: {Level.LOW: 1}}


def test_key_handler_is_looked_for_in_the_codec_then_globally_then_built_in():
    codec, isolated = Codec(), Codec(use_global=False)
    codec.register(Level, encode=lambda level: f"level {level.value}", decode=lambda data, cls: cls(int(data[6:])))
    jserpy.register(Level, **BY_NAME)
    value, cls = {Level.LOW: [Level.LOW]}, dict[Level, list[Level]]

    assert round_trip(value, cls, codec) == ('{"level 1": ["level 1"]}', value)
    assert round_trip(value, cls) == ('{"LOW": ["LOW"]}', value)
    assert round_trip(value, cls, isolated) == ('{"1": [1]}', value)

    codec.unregister(Level)
    assert round_trip(value, cls, codec) == ('{"LOW": ["LOW"]}', value)


def test_str_subclass_key_reaches_its_handler():
    value = {UserId("u1"): 1}
    # without a handler it is written as the text it is, and read as a str
    assert key_types(round_trip(value, dict[UserId, int])[1]) == [str]

    jserpy.register(UserId, encode=lambda user: f"user:{user}", decode=lambda data, cls: cls(data[5:]))

    text, restored = round_trip(value, dict[UserId, int])
    assert (text, restored, key_types(restored)) == ('{"user:u1": 1}', value, [UserId])


def test_sort_keys_orders_custom_keys_by_their_text():
    jserpy.register(Money, encode=encode_money_key, decode=decode_money_key)
    # a str subclass returned by `encode` is the text it is, not what its __str__ returns
    jserpy.register(Level, encode=lambda level: OddString(level.name), decode=BY_NAME["decode"])
    value = {USD: 1, "10": 2, Level.LOW: 3, EUR: 4}

    assert serialize_json(value) == '{"2 USD": 1, "10": 2, "LOW": 3, "1.50 EUR": 4}'
    assert serialize_json(value, sort_keys=True) == '{"1.50 EUR": 4, "10": 2, "2 USD": 1, "LOW": 3}'


def test_generic_key_matches_by_origin_and_decode_receives_the_text_and_the_whole_annotation():
    calls = []

    def decode_cell(data, cls):
        calls.append((data, cls))
        return Cell(deserialize_json(json.loads(data), get_args(cls)[0]))

    # nested calls: the item is written, and read, as jserpy does it
    jserpy.register(Cell, encode=lambda cell: serialize_json(cell.item), decode=decode_cell)
    value = {Cell(Level.LOW): "low"}

    assert round_trip(value, dict[Cell[Level], str]) == ('{"1": "low"}', value)
    assert calls == [("1", Cell[Level])]


def test_decode_contract_holds_for_keys():
    jserpy.register(Money, encode=encode_money_key, decode=decode_money_key)
    data = {"SECRET": 1}

    with pytest.raises(TypeError) as raised:
        deserialize_json(data, dict[Money, int])
    # the ValueError of the mismatch (here from unpacking) is chained, and the message names types only
    assert str(raised.value) == f"Invalid value for {Money}, got str"
    assert type(raised.value.__cause__) is ValueError
    # a TypeError, so a union moves on to its next member
    assert deserialize_json(data, Union[dict[Money, int], dict[str, int]]) == data


@FLOAT_NOTATIONS
def test_text_of_a_custom_key_does_not_follow_float_notation(float_notation, number):
    jserpy.register(Celsius, encode=lambda celsius: f"{float(celsius)} C", decode=lambda data, cls: cls(data[:-2]))

    text = serialize_json({Celsius(1e20): 1e20}, float_notation=float_notation)

    assert text == f'{{"1e+20 C": {number}}}'
    assert key_types(deserialize_json(json.loads(text), dict[Celsius, float])) == [Celsius]
