"""Type aliases that refer to themselves, such as `Json = Union[None, ..., list["Json"], dict[str, "Json"]]`.

A name inside an alias is looked up in the module of the dataclass (or NamedTuple) whose field uses the alias. One that
the alias reaches again while it is evaluated is not evaluated without end: it is evaluated when a value is deserialized
as it. Aliases that know where they were defined are evaluated wherever they are used, also as the root annotation:
`type X = ...` statements (PEP 695), `TypeAliasType(...)` calls, and references that name their module, which is what
`jserpy.json_typing.JSON` is made of.

Deep values are never compared with == (it recurses).
"""

import copy
import sys
import textwrap
from dataclasses import dataclass, field, make_dataclass
from datetime import date
from typing import Annotated, Any, Dict, List, NamedTuple, Optional, Union

import pytest

from jserpy import deserialize_json, serialize_json
from jserpy.json_typing import JSON
from objects_support import assert_round_trip, assert_strictly_equal

try:
    from typing import TypeAliasType
except ImportError:  # before Python 3.12: the backport, which is installed along with typing_inspect
    try:
        from typing_extensions import TypeAliasType
    except ImportError:
        TypeAliasType = None

requires_type_statement = pytest.mark.skipif(sys.version_info < (3, 12), reason="the type statement is new in 3.12")
requires_type_alias_type = pytest.mark.skipif(TypeAliasType is None, reason="TypeAliasType is not available")

# Depth of the deep values: far beyond the recursion limit
DEPTH = 5000


# --- aliases -------------------------------------------------------------------------------------------------------

# builtin generics keep the name as a plain string, typing generics and Union make a ForwardRef of it
Json = Union[None, bool, int, float, str, list["Json"], dict[str, "Json"]]
TypingJson = Union[None, bool, int, float, str, List["TypingJson"], Dict[str, "TypingJson"]]

# three aliases that reach each other by name
MutualArray = list["MutualValue"]
MutualObject = dict[str, "MutualValue"]
MutualValue = Union[None, bool, int, float, str, "MutualArray", "MutualObject"]

# typed members: the text of a date is restored as a date, at any depth
DateTree = Union[date, list["DateTree"], dict[str, "DateTree"]]
# a linked list of nested pairs: [1, [2, null]]
Chain = Optional[tuple[int, "Chain"]]

# two aliases that reach each other, with typed members
Outline = list["Section"]
Section = Union[date, "Outline"]

# an alias of nothing but itself
Endless = Annotated["Endless", "metadata"]

if TypeAliasType is not None:
    NamedJson = TypeAliasType(
        "NamedJson", Union[None, bool, int, float, str, list["NamedJson"], dict[str, "NamedJson"]]
    )


@dataclass
class Example:
    metadata: dict[str, Json] = field(default_factory=dict)


@dataclass
class JsonHolder:
    value: Json


@dataclass
class TypingJsonHolder:
    value: TypingJson


@dataclass
class MutualHolder:
    value: MutualValue


@dataclass
class LibraryJsonHolder:
    value: JSON


@dataclass
class Document:
    root: Json
    maybe: Optional[Json]
    items: list[Json]
    pairs: tuple[Json, TypingJson]
    by_name: Dict[str, JSON]
    array: MutualArray
    mapping: MutualObject


@dataclass
class DateTreeHolder:
    tree: DateTree


@dataclass
class ChainHolder:
    chain: Chain


@dataclass
class OutlineHolder:
    outline: Outline
    section: Section


@dataclass
class EndlessHolder:
    value: Endless


class Entry(NamedTuple):
    name: str
    extra: Json


JSON_HOLDERS = [
    pytest.param(JsonHolder, id="builtin-generics"),
    pytest.param(TypingJsonHolder, id="typing-generics"),
    pytest.param(MutualHolder, id="mutually-recursive"),
    pytest.param(LibraryJsonHolder, id="jserpy-json"),
]

JSON_VALUES = [
    pytest.param(None, id="null"),
    pytest.param(True, id="true"),
    pytest.param(False, id="false"),
    pytest.param(0, id="int-zero"),
    pytest.param(-7, id="int"),
    pytest.param(1.5, id="float"),
    pytest.param(1.0, id="whole-float"),
    pytest.param("", id="empty-text"),
    pytest.param("text", id="text"),
    pytest.param([], id="empty-array"),
    pytest.param({}, id="empty-object"),
    pytest.param([[]], id="array-of-an-empty-array"),
    pytest.param([{}], id="array-of-an-empty-object"),
    pytest.param({"a": {}}, id="object-of-an-empty-object"),
    pytest.param({"a": []}, id="object-of-an-empty-array"),
    pytest.param([None, True, False, 1, 1.0, 1.5, "s"], id="mixed-primitives-in-an-array"),
    pytest.param({"n": None, "t": True, "i": 1, "w": 1.0, "f": 0.5, "s": "x"}, id="mixed-primitives-in-an-object"),
    pytest.param(
        {"a": [1, {"b": [None, {"c": []}]}], "d": {"e": {"f": [[], {}, [[{"g": "h"}]]]}}},
        id="nested",
    ),
]


def nested_arrays(depth: int) -> list:
    value: list = []
    for _ in range(depth):
        value = [value]
    return value


def nested_objects(depth: int) -> dict:
    value: dict = {}
    for _ in range(depth):
        value = {"k": value}
    return value


def count_levels(value: Any) -> int:
    levels = 0
    while value:
        value = value[0] if type(value) is list else value["k"]
        levels += 1
    return levels


def type_statements(source: str) -> dict:
    """The names that `source` defines. `type` statements are a syntax error before Python 3.12, so they are compiled
    only where the test runs."""
    namespace = {"__name__": __name__, "date": date}
    exec(textwrap.dedent(source), namespace)
    return namespace


# --- recursive aliases in dataclass fields ---------------------------------------------------------------------------


def test_dataclass_with_a_recursive_alias_and_empty_metadata_deserializes():
    assert_strictly_equal(deserialize_json({"metadata": {}}, Example), Example(metadata={}))
    assert_strictly_equal(deserialize_json({}, Example), Example())


@pytest.mark.parametrize("value", JSON_VALUES)
@pytest.mark.parametrize("holder", JSON_HOLDERS)
def test_any_json_value_round_trips_through_a_recursive_alias(holder, value):
    assert_strictly_equal(deserialize_json({"value": value}, holder), holder(copy.deepcopy(value)))
    assert_round_trip(holder(value), holder)


@pytest.mark.parametrize("value", JSON_VALUES)
def test_recursive_alias_inside_other_annotations(value):
    document = Document(
        root=value,
        maybe=value,
        items=[value, value],
        pairs=(value, value),
        by_name={"k": value},
        array=[value],
        mapping={"k": value},
    )

    assert_round_trip(document, Document)
    assert_round_trip(Example(metadata={"k": value}), Example)


def test_recursive_alias_in_a_named_tuple_field():
    restored = deserialize_json(["n", {"a": [1, {"b": None}]}], Entry)

    assert_strictly_equal(restored, Entry("n", {"a": [1, {"b": None}]}))


def test_typed_members_of_a_recursive_alias_are_restored_at_any_depth():
    data = {"tree": {"a": "2024-02-29", "b": ["2024-03-01", {"c": [], "d": "2023-12-31"}]}}
    expected = {"a": date(2024, 2, 29), "b": [date(2024, 3, 1), {"c": [], "d": date(2023, 12, 31)}]}

    assert_strictly_equal(deserialize_json(data, DateTreeHolder), DateTreeHolder(expected))
    assert_round_trip(DateTreeHolder(expected), DateTreeHolder)


def test_recursive_alias_of_tuples_restores_nested_tuples():
    restored = deserialize_json({"chain": [1, [2, [3, None]]]}, ChainHolder)

    assert_strictly_equal(restored, ChainHolder((1, (2, (3, None)))))
    assert_strictly_equal(deserialize_json({"chain": None}, ChainHolder), ChainHolder(None))
    assert_round_trip(ChainHolder((1, (2, None))), ChainHolder)


def test_mutually_recursive_aliases_with_typed_members():
    data = {"outline": ["2024-02-29", ["2024-03-01", []]], "section": [["2023-12-31"]]}
    expected = OutlineHolder(outline=[date(2024, 2, 29), [date(2024, 3, 1), []]], section=[[date(2023, 12, 31)]])

    assert_strictly_equal(deserialize_json(data, OutlineHolder), expected)
    assert_round_trip(expected, OutlineHolder)


@pytest.mark.parametrize(
    ("data", "holder"),
    [
        pytest.param({"tree": 5}, DateTreeHolder, id="scalar-that-is-no-member"),
        pytest.param({"tree": ["2024-02-29", ["not a date"]]}, DateTreeHolder, id="text-that-is-no-date-at-depth"),
        pytest.param({"tree": {"a": {"b": [5]}}}, DateTreeHolder, id="scalar-that-is-no-member-at-depth"),
        pytest.param({"chain": [1, [2, [3]]]}, ChainHolder, id="pair-of-the-wrong-length-at-depth"),
        pytest.param({"chain": {"a": 1}}, ChainHolder, id="object-for-a-pair"),
        pytest.param({"outline": "2024-02-29", "section": []}, OutlineHolder, id="text-for-an-array"),
    ],
)
def test_value_that_fits_no_member_of_a_recursive_alias_is_rejected(data, holder):
    with pytest.raises(TypeError):
        deserialize_json(data, holder)


# --- independent copies, deep nesting ------------------------------------------------------------------------------


@pytest.mark.parametrize("holder", JSON_HOLDERS)
def test_restored_containers_are_independent_copies(holder):
    data = {"value": {"array": [1, [2]], "object": {"k": {"n": []}}, "empty": {}}}
    snapshot = copy.deepcopy(data)

    first = deserialize_json(data, holder).value
    second = deserialize_json(data, holder).value
    first["array"][1].append(3)
    first["object"]["k"]["n"].append("x")
    first["empty"]["new"] = 1
    del first["array"][0]

    assert data == snapshot
    assert second == snapshot["value"]
    assert first["object"] is not data["value"]["object"]
    assert second["array"][1] is not data["value"]["array"][1]


def test_default_metadata_is_a_new_object_for_each_restored_value():
    first = deserialize_json({}, Example)
    second = deserialize_json({}, Example)

    assert first.metadata == {} and first.metadata is not second.metadata


@pytest.mark.parametrize("make_data", [nested_arrays, nested_objects], ids=["arrays", "objects"])
@pytest.mark.parametrize("holder", JSON_HOLDERS)
def test_deeply_nested_value_deserializes_through_a_recursive_alias(holder, make_data):
    data = make_data(DEPTH)

    restored = deserialize_json({"value": data}, holder).value

    assert restored is not data
    assert count_levels(restored) == DEPTH


def test_deeply_nested_typed_value_deserializes_through_a_recursive_alias():
    chain: Any = None
    for number in range(DEPTH):
        chain = [number, chain]

    restored = deserialize_json({"chain": chain}, ChainHolder).chain

    levels = 0
    while restored is not None:
        assert type(restored) is tuple
        restored = restored[1]
        levels += 1
    assert levels == DEPTH


# --- aliases that are evaluated wherever they are used -----------------------------------------------------------------


@pytest.mark.parametrize("value", JSON_VALUES)
def test_jserpy_json_alias_is_a_root_annotation(value):
    assert_strictly_equal(deserialize_json(value, JSON), copy.deepcopy(value))
    assert_strictly_equal(deserialize_json([value], list[JSON]), [copy.deepcopy(value)])
    assert_strictly_equal(deserialize_json({"k": value}, Dict[str, JSON]), {"k": copy.deepcopy(value)})
    assert_strictly_equal(deserialize_json(value, Optional[JSON]), copy.deepcopy(value))


def test_jserpy_json_alias_does_not_depend_on_the_name_it_is_imported_under():
    # a class of a module that has no `JSON` name at all
    renamed_holder = make_dataclass("RenamedHolder", [("value", JSON)], namespace={"__module__": "json"})

    restored = deserialize_json({"value": {"a": [1, {"b": []}]}}, renamed_holder)

    assert restored.value == {"a": [1, {"b": []}]}


def test_jserpy_json_alias_rejects_what_is_no_json_value():
    with pytest.raises(TypeError):
        deserialize_json({"a": [1, {2, 3}]}, JSON)
    with pytest.raises(TypeError):
        deserialize_json({"value": {"a": [object()]}}, LibraryJsonHolder)


def test_plain_names_in_a_root_annotation_are_not_evaluated_limitation():
    # Documents current behavior, not a promise: a name in an alias is looked up in the module of the class whose field
    # uses the alias, and a root annotation has none. Nothing can be deserialized as such a name.
    assert deserialize_json({}, Json) == {}
    with pytest.raises(TypeError, match="Unsupported type"):
        deserialize_json({"a": [1]}, Json)
    assert deserialize_json({"value": {"a": [1]}}, JsonHolder) == JsonHolder({"a": [1]})


@requires_type_alias_type
@pytest.mark.parametrize("value", JSON_VALUES)
def test_type_alias_type_with_names_is_evaluated_in_its_own_module(value):
    holder = make_dataclass("NamedHolder", [("value", NamedJson)], namespace={"__module__": "json"})

    assert_strictly_equal(deserialize_json(value, NamedJson), copy.deepcopy(value))
    assert_strictly_equal(deserialize_json({"k": [value]}, dict[str, list[NamedJson]]), {"k": [copy.deepcopy(value)]})
    assert_round_trip(holder(value), holder)


@requires_type_alias_type
@pytest.mark.parametrize("make_data", [nested_arrays, nested_objects], ids=["arrays", "objects"])
def test_deeply_nested_value_deserializes_through_a_type_alias_type(make_data):
    restored = deserialize_json(make_data(DEPTH), NamedJson)

    assert count_levels(restored) == DEPTH


@requires_type_statement
@pytest.mark.parametrize("value", JSON_VALUES)
def test_recursive_type_statement(value):
    names = type_statements("type Json = None | bool | int | float | str | list[Json] | dict[str, Json]")
    alias = names["Json"]
    holder = make_dataclass("StatementHolder", [("value", alias), ("values", dict[str, alias])])

    assert_strictly_equal(deserialize_json(value, alias), copy.deepcopy(value))
    assert_round_trip(holder(value, {"k": value}), holder)


@requires_type_statement
def test_mutually_recursive_type_statements_with_typed_members():
    names = type_statements(
        """
        type Outline = list[Section]
        type Section = date | Outline
        """
    )

    restored = deserialize_json(["2024-02-29", ["2024-03-01", []]], names["Outline"])

    assert_strictly_equal(restored, [date(2024, 2, 29), [date(2024, 3, 1), []]])
    with pytest.raises(TypeError):
        deserialize_json(["2024-02-29", ["not a date"]], names["Outline"])


@requires_type_statement
def test_generic_recursive_type_statement_takes_its_type_arguments():
    names = type_statements("type Nested[T] = T | list[Nested[T]]")
    nested = names["Nested"]

    restored = deserialize_json(["2024-02-29", ["2024-03-01", []]], nested[date])

    assert_strictly_equal(restored, [date(2024, 2, 29), [date(2024, 3, 1), []]])
    assert_strictly_equal(deserialize_json([1, [2, [3]]], nested[int]), [1, [2, [3]]])
    with pytest.raises(TypeError):
        deserialize_json([{"a": 1}], nested[date])


@requires_type_statement
def test_type_statement_wrapped_in_other_annotations():
    names = type_statements("type Day = date")
    day = names["Day"]

    assert deserialize_json("2024-02-29", day) == date(2024, 2, 29)
    assert deserialize_json(None, Optional[day]) is None
    assert deserialize_json({"2024-02-29": ["2024-03-01"]}, dict[str, list[Annotated[day, "m"]]]) == {
        "2024-02-29": [date(2024, 3, 1)]
    }
    assert serialize_json(deserialize_json(["2024-02-29"], list[day])) == '["2024-02-29"]'


# --- aliases of nothing but themselves ---------------------------------------------------------------------------------


def test_alias_of_nothing_but_itself_fails_instead_of_never_ending():
    with pytest.raises(ValueError):
        deserialize_json({"value": [1]}, EndlessHolder)


@requires_type_statement
def test_type_statement_of_nothing_but_itself_fails_instead_of_never_ending():
    names = type_statements(
        """
        type Endless = Endless | None
        type Same = Same
        """
    )

    with pytest.raises(ValueError):
        deserialize_json([1], names["Endless"])
    with pytest.raises(TypeError):
        deserialize_json([1], names["Same"])
