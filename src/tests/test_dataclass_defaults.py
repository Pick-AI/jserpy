"""A dataclass field that is absent from the JSON takes its declared default, as in a constructor call without it.

JSON written before a field was added to a dataclass is read with that field's `default` or `default_factory`. Only an
absent key takes the default: an explicit null is deserialized as the annotation, like any other value. A field without
a default that is absent is passed as None, as before (the ``*_limitation`` tests in test_objects_dataclasses.py).
"""

import json
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from decimal import Decimal
from enum import Enum
from typing import Generic, Literal, Optional, TypeVar, Union

import pytest

from jserpy import deserialize_json, serialize_json
from objects_support import assert_round_trip, assert_strictly_equal

T = TypeVar("T")
EPOCH = datetime(2026, 1, 1, tzinfo=timezone.utc)
NIL_UUID = uuid.UUID(int=0)


class Status(Enum):
    DRAFT = "draft"
    SENT = "sent"


@dataclass
class Example:
    version: int = 1
    metadata: dict[str, str] = field(default_factory=dict)


@dataclass
class Typed:
    """Defaults that are no JSON values: they are used as they are, not read from JSON."""

    status: Status = Status.DRAFT
    amount: Decimal = Decimal("0.00")
    created_at: datetime = EPOCH
    owner: uuid.UUID = NIL_UUID
    kind: Literal["a", "b"] = "a"
    tags: tuple[str, ...] = ()
    scores: list[float] = field(default_factory=lambda: [1.0])
    limit: Optional[int] = 10


@dataclass
class Required:
    name: str
    count: int = 3
    note: Optional[str] = None


@dataclass
class Inner:
    depth: int = 2
    labels: list[str] = field(default_factory=list)


@dataclass
class Outer:
    name: str
    inner: Inner = field(default_factory=Inner)
    maybe: Optional[Inner] = None
    items: list[Inner] = field(default_factory=list)


@dataclass(frozen=True)
class Frozen:
    version: int = 1
    labels: list[str] = field(default_factory=list)


@dataclass(slots=True)
class Slotted:
    version: int = 1
    labels: list[str] = field(default_factory=list)


@dataclass(kw_only=True)
class KeywordOnly:
    name: str
    version: int = 1
    labels: list[str] = field(default_factory=list)


@dataclass
class Base:
    version: int = 1
    labels: list[str] = field(default_factory=list)


@dataclass
class Derived(Base):
    version: int = 2
    extra: dict[str, int] = field(default_factory=dict)


@dataclass
class Checked:
    size: int = 5
    doubled: int = field(init=False)

    def __post_init__(self):
        self.doubled = self.size * 2


@dataclass
class Box(Generic[T]):
    value: Optional[T] = None
    items: list[T] = field(default_factory=list)


@dataclass
class TextBlock:
    text: str
    kind: Literal["text"] = "text"


@dataclass
class ImageBlock:
    url: str
    kind: Literal["image"] = "image"


class CountingFactory:
    def __init__(self):
        self.calls = 0

    def __call__(self) -> list:
        self.calls += 1
        return []


COUNTING_FACTORY = CountingFactory()


@dataclass
class Counted:
    first: list[int] = field(default_factory=COUNTING_FACTORY)
    second: list[int] = field(default_factory=COUNTING_FACTORY)


def test_absent_fields_take_the_default_and_the_default_factory():
    first = deserialize_json({}, Example)
    second = deserialize_json({}, Example)

    assert first.version == 1
    assert first.metadata == {}
    assert first.metadata is not second.metadata


@pytest.mark.parametrize(
    ("data", "expected"),
    [
        pytest.param({}, Example(), id="both-absent"),
        pytest.param({"version": 7}, Example(version=7), id="factory-field-absent"),
        pytest.param({"metadata": {"a": "b"}}, Example(metadata={"a": "b"}), id="default-field-absent"),
        pytest.param({"version": 7, "metadata": {"a": "b"}}, Example(7, {"a": "b"}), id="none-absent"),
        pytest.param({"version": 0, "metadata": {}}, Example(0, {}), id="falsy-values-are-values"),
        pytest.param({"unknown": 1}, Example(), id="unknown-key-next-to-absent-fields"),
    ],
)
def test_only_absent_fields_take_their_default(data, expected):
    assert_strictly_equal(deserialize_json(data, Example), expected)


def test_defaults_that_are_no_json_values_are_used_as_they_are():
    restored = deserialize_json({}, Typed)

    assert_strictly_equal(restored, Typed())
    assert restored.created_at is EPOCH
    assert restored.owner is NIL_UUID
    assert_round_trip(restored, Typed)


@pytest.mark.parametrize(
    ("data", "expected"),
    [
        pytest.param({"version": None}, Example(version=None), id="scalar-is-not-checked"),
        pytest.param({"metadata": None}, Example(metadata=None), id="dict-takes-null"),
    ],
)
def test_explicit_null_is_kept_and_not_replaced_by_the_default(data, expected):
    assert_strictly_equal(deserialize_json(data, Example), expected)


@pytest.mark.parametrize("name", ["status", "amount", "created_at", "owner", "kind", "tags", "scores"])
def test_explicit_null_is_rejected_where_the_annotation_does_not_take_it(name):
    with pytest.raises(TypeError):
        deserialize_json({name: None}, Typed)
    assert deserialize_json({"limit": None}, Typed).limit is None


def test_absent_field_without_a_default_is_still_passed_as_none_limitation():
    # Documents current behavior, not a promise: a missing required field is not an error
    assert_strictly_equal(deserialize_json({}, Required), Required(None))
    assert_strictly_equal(deserialize_json({"name": "n"}, Required), Required("n", 3, None))


def test_default_factory_runs_once_for_each_absent_field_only():
    calls = COUNTING_FACTORY.calls

    restored = deserialize_json({"first": [1]}, Counted)

    assert COUNTING_FACTORY.calls == calls + 1
    assert_strictly_equal(restored, Counted(first=[1], second=[]))


def test_values_of_a_default_factory_are_not_shared_between_restored_objects():
    first, second = deserialize_json([{}, {}], list[Example])
    first.metadata["a"] = "b"

    assert second.metadata == {}
    assert Example().metadata == {}


def test_absent_nested_dataclass_takes_its_default_at_every_level():
    restored = deserialize_json({"name": "n", "items": [{}, {"depth": 9}]}, Outer)

    assert_strictly_equal(restored, Outer("n", Inner(), None, [Inner(), Inner(depth=9)]))
    assert restored.inner.labels is not restored.items[0].labels


def test_json_written_before_fields_were_added_is_read_with_their_defaults():
    old_data = {"documents": [{"name": "a"}, {"name": "b", "inner": {"depth": 4}}]}

    restored = deserialize_json(old_data, dict[str, list[Outer]])

    assert_strictly_equal(restored, {"documents": [Outer("a"), Outer("b", inner=Inner(depth=4))]})
    # written again, the defaults are part of the JSON
    assert json.loads(serialize_json(restored))["documents"][0] == {
        "name": "a", "inner": {"depth": 2, "labels": []}, "maybe": None, "items": [],
    }
    assert_round_trip(restored, dict[str, list[Outer]])


@pytest.mark.parametrize(
    ("cls", "data", "expected"),
    [
        pytest.param(Frozen, {}, Frozen(), id="frozen"),
        pytest.param(Slotted, {}, Slotted(), id="slots"),
        pytest.param(KeywordOnly, {"name": "n"}, KeywordOnly(name="n"), id="keyword-only"),
        pytest.param(Base, {}, Base(), id="base-class"),
        pytest.param(Derived, {}, Derived(), id="inherited-and-overridden"),
        pytest.param(Derived, {"labels": ["a"]}, Derived(labels=["a"]), id="inherited-field-present"),
        pytest.param(Box[int], {}, Box(), id="parameterized-generic"),
        pytest.param(Box[int], {"items": [1]}, Box(items=[1]), id="parameterized-generic-with-a-value"),
        pytest.param(Box, {}, Box(), id="unparameterized-generic"),
    ],
)
def test_absent_fields_take_their_default_in_every_kind_of_dataclass(cls, data, expected):
    assert_strictly_equal(deserialize_json(data, cls), expected)


def test_post_init_sees_the_default_of_an_absent_field():
    assert deserialize_json({}, Checked) == Checked()
    assert deserialize_json({}, Checked).doubled == 10
    assert deserialize_json({"size": 2}, Checked).doubled == 4


def test_union_member_with_a_defaulted_discriminator_takes_data_without_it():
    # the default of an absent discriminator matches its own member, so the first member that the other fields fit wins
    blocks = Union[TextBlock, ImageBlock]

    assert_strictly_equal(deserialize_json({"text": "t", "kind": "text"}, blocks), TextBlock("t"))
    assert_strictly_equal(deserialize_json({"url": "u", "kind": "image"}, blocks), ImageBlock("u"))
    assert_strictly_equal(deserialize_json({"text": "t"}, blocks), TextBlock("t"))
    assert_strictly_equal(deserialize_json({"url": "u"}, blocks), TextBlock(None))
