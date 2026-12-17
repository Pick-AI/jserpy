import json
from dataclasses import dataclass, field
from datetime import time
from decimal import Decimal
from enum import Enum
from pathlib import Path

import pytest

from jserpy import serialize_json, serialize_json_as_dict, serialize_json_as_obj


class State(Enum):
    READY = "ready"


class UnsupportedValue:
    pass


@dataclass
class Reading:
    label: str
    value: float
    history: list[float] = field(default_factory=list)


def assert_json_compatible_tree(value):
    if value is None or type(value) in {bool, int, float, str}:
        return

    if isinstance(value, list):
        for item in value:
            assert_json_compatible_tree(item)
        return

    if isinstance(value, dict):
        assert all(type(key) is str for key in value)
        for item in value.values():
            assert_json_compatible_tree(item)
        return

    pytest.fail(f"non-JSON intermediate type: {type(value).__name__}")


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        pytest.param({"value": 1}, {"value": 1}, id="dictionary-root"),
        pytest.param([1, "two"], [1, "two"], id="list-root"),
        pytest.param("value", "value", id="scalar-root"),
        pytest.param(None, None, id="null-root"),
    ],
)
def test_intermediate_accepts_every_json_root(value, expected):
    assert serialize_json_as_obj(value) == expected


def test_intermediate_output_is_fully_json_compatible():
    value = {
        "state": State.READY,
        "path": Path("report.json"),
        "time": time(12, 30, 15),
        "amount": Decimal("1.20"),
        "nested": ({"values": {3, 1, 2}},),
        ("tuple", 1): {"nested_key": True},
    }

    result = serialize_json_as_obj(value)

    assert_json_compatible_tree(result)


def test_intermediate_is_detached_from_mutable_source_containers():
    source = {"items": [{"value": 1}]}

    result = serialize_json_as_obj(source)
    result["items"][0]["value"] = 2
    result["items"].append({"value": 3})

    assert source == {"items": [{"value": 1}]}
    source["items"][0]["value"] = 4
    assert result == {"items": [{"value": 2}, {"value": 3}]}


def test_intermediate_matches_text_serializer_transformations():
    value = {
        "state": State.READY,
        "path": Path("report.json"),
        "amount": Decimal("1.20"),
        "values": frozenset({"z", "a"}),
    }

    assert serialize_json_as_obj(value) == json.loads(serialize_json(value))


def test_intermediate_and_text_serializers_have_fallback_parity():
    unsupported = UnsupportedValue()

    def fallback(value):
        assert value is unsupported
        return {"at": time(12, 30), "path": Path("report.json")}

    assert serialize_json_as_obj(unsupported, fallback=fallback) == json.loads(
        serialize_json(unsupported, fallback=fallback)
    )


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        pytest.param({"value": 1}, {"value": 1}, id="dictionary-root"),
        pytest.param([1, 2], [1, 2], id="list-root"),
        pytest.param("value", "value", id="scalar-root"),
        pytest.param(None, None, id="null-root"),
    ],
)
def test_serialize_json_as_dict_remains_a_compatible_alias(value, expected):
    assert serialize_json_as_dict(value) == expected


def test_compatibility_alias_accepts_fallback():
    unsupported = UnsupportedValue()

    assert serialize_json_as_dict(
        unsupported,
        fallback=lambda value: {"converted": Path("report.json")},
    ) == {"converted": "report.json"}


# --- allow_nan ------------------------------------------------------------------------------------------------------

OBJECT_SERIALIZERS = [
    pytest.param(serialize_json_as_obj, id="as-obj"),
    pytest.param(serialize_json_as_dict, id="as-dict"),
]

NON_FINITE = [
    pytest.param(float("nan"), id="nan"),
    pytest.param(float("inf"), id="inf"),
    pytest.param(float("-inf"), id="neg-inf"),
]

FINITE = [
    pytest.param(1.5, id="plain"),
    pytest.param(0.0, id="zero"),
    pytest.param(1e30, id="large"),
    pytest.param(-1e-30, id="small-negative"),
    pytest.param(1.7976931348623157e308, id="largest"),
]

# (host around a float, the tree of the host around that float): the float is the only value that can fail
FLOAT_HOSTS = [
    pytest.param(lambda number: number, lambda number: number, id="root"),
    pytest.param(
        lambda number: {"outer": {"inner": number}},
        lambda number: {"outer": {"inner": number}},
        id="nested-dict",
    ),
    pytest.param(lambda number: [[number], (number,)], lambda number: [[number], [number]], id="nested-list"),
    pytest.param(
        lambda number: Reading("probe", number),
        lambda number: {"label": "probe", "value": number, "history": []},
        id="dataclass-field",
    ),
    pytest.param(
        lambda number: {"readings": [Reading("probe", 1.5, [number])]},
        lambda number: {"readings": [{"label": "probe", "value": 1.5, "history": [number]}]},
        id="dataclass-in-containers",
    ),
    # a float key becomes the string of its JSON text
    pytest.param(lambda number: {number: 1}, lambda number: {json.dumps(number): 1}, id="mapping-key"),
]


def assert_same_tree(result, expected):
    # NaN is not equal to itself, and 1e30 is equal to an int: repr tells both apart
    assert repr(result) == repr(expected)


@pytest.mark.parametrize("serializer", OBJECT_SERIALIZERS)
@pytest.mark.parametrize(("make_host", "tree_of"), FLOAT_HOSTS)
@pytest.mark.parametrize("number", NON_FINITE)
@pytest.mark.parametrize("options", [pytest.param({}, id="default"), pytest.param({"allow_nan": True}, id="explicit")])
def test_intermediate_keeps_non_finite_floats_unless_refused(serializer, make_host, tree_of, number, options):
    assert_same_tree(serializer(make_host(number), **options), tree_of(number))


@pytest.mark.parametrize("serializer", OBJECT_SERIALIZERS)
@pytest.mark.parametrize(("make_host", "tree_of"), FLOAT_HOSTS)
@pytest.mark.parametrize("number", NON_FINITE)
def test_intermediate_allow_nan_false_rejects_non_finite_floats(serializer, make_host, tree_of, number):
    with pytest.raises(ValueError, match="not JSON compliant") as caught:
        serializer(make_host(number), allow_nan=False)

    assert type(caught.value) is ValueError


@pytest.mark.parametrize("serializer", OBJECT_SERIALIZERS)
@pytest.mark.parametrize(("make_host", "tree_of"), FLOAT_HOSTS)
@pytest.mark.parametrize("number", FINITE)
def test_intermediate_allow_nan_false_accepts_finite_floats(serializer, make_host, tree_of, number):
    assert_same_tree(serializer(make_host(number), allow_nan=False), tree_of(number))


@pytest.mark.parametrize("serializer", OBJECT_SERIALIZERS)
@pytest.mark.parametrize("number", NON_FINITE)
def test_intermediate_allow_nan_false_rejects_non_finite_fallback_results(serializer, number):
    value = {"items": [UnsupportedValue()]}

    def fallback(unsupported):
        return {"reading": Reading("probe", 1.5, [number])}

    expected = {"items": [{"reading": {"label": "probe", "value": 1.5, "history": [number]}}]}
    assert_same_tree(serializer(value, fallback=fallback), expected)
    with pytest.raises(ValueError, match="not JSON compliant"):
        serializer(value, allow_nan=False, fallback=fallback)


@pytest.mark.parametrize("serializer", OBJECT_SERIALIZERS)
def test_intermediate_allow_nan_false_keeps_strings_that_name_non_finite_floats(serializer):
    value = {"NaN": ["NaN", "Infinity", "-Infinity", "nan", "inf"], "label": Reading("Infinity", 1.5)}

    assert serializer("NaN", allow_nan=False) == "NaN"
    assert serializer(value, allow_nan=False) == {
        "NaN": ["NaN", "Infinity", "-Infinity", "nan", "inf"],
        "label": {"label": "Infinity", "value": 1.5, "history": []},
    }


def test_intermediate_and_text_serializers_have_allow_nan_parity():
    value = {
        "state": State.READY,
        "path": Path("report.json"),
        "amount": Decimal("1.20"),
        "reading": Reading("probe", 1e30, [0.5]),
        "values": frozenset({2.5, 1e30}),
    }

    assert serialize_json_as_obj(value, allow_nan=False) == json.loads(serialize_json(value, allow_nan=False))
    assert serialize_json_as_obj(value, allow_nan=False) == serialize_json_as_obj(value)


def test_intermediate_allow_nan_false_result_is_detached():
    source = {"readings": [Reading("probe", 1.5, [2.5])]}

    result = serialize_json_as_obj(source, allow_nan=False)
    result["readings"][0]["history"].append(3.5)

    assert source["readings"][0].history == [2.5]
