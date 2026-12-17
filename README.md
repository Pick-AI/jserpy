# JSerPy

JSerPy serializes and deserializes complex Python objects while preserving the
standard JSON data model.

## Installation

Install the core package without NumPy:

```bash
pip install jserpy
```

Install the NumPy integration when array and scalar support is needed:

```bash
pip install "jserpy[numpy]"
```

If NumPy is already installed, JSerPy detects it automatically; the extra only
controls installation.

PyPI has JSerPy up to 0.3.0. Later versions are not uploaded there for now; install
them from their git tag, for example:

```bash
pip install "jserpy @ git+https://github.com/Pick-AI/jserpy.git@v0.3.2"
pip install "jserpy[numpy] @ git+https://github.com/Pick-AI/jserpy.git@v0.3.2"
```

## Usage

```python
import json
from dataclasses import dataclass

from jserpy import deserialize_json, serialize_json


@dataclass
class Person:
    name: str
    age: int


person = Person(name="John", age=30)
json_str = serialize_json(person)
restored_person = deserialize_json(json.loads(json_str), Person)

assert person == restored_person
```

Calling `serialize_json(value)` without options retains the default JSON output
format. Keyword-only encoding controls can customize the text representation:

```python
document = serialize_json(
    person,
    ensure_ascii=False,
    allow_nan=False,
    indent=2,
    separators=None,
    sort_keys=True,
)
```

The available controls are:

- `ensure_ascii: bool = True`
- `allow_nan: bool = True`
- `indent: int | str | None = None`
- `separators: tuple[str, str] | None = None`
- `sort_keys: bool = False`
- `fallback: Callable[[Any], Any] | None = None`
- `float_notation: Literal["repr", "plain"] = "repr"` (see [Float notation](#float-notation))

A fallback handles values for which JSerPy has no registered handler. Registered
handlers always take precedence, and a fallback result is processed recursively:

```python
json_str = serialize_json(
    {"value": object()},
    fallback=lambda value: {"unsupported_type": type(value).__name__},
)
```

`serialize_json()` returns a string and does not append a trailing newline.

## Float notation

By default a float is written as the `json` module writes it, with an exponent
when it is large or small. Some systems read JSON numbers and write them again
in their own way: PostgreSQL `jsonb` stores `1e+30` as
`1000000000000000000000000000000`, which Python then reads as an `int`. With
`float_notation="plain"` every finite float is written without an exponent and
with a decimal point, so it is still a float after such a round trip:

```python
value = {"mass": 1e30, "ratio": 1e-05, "price": 1.25, "count": 42}

serialize_json(value)
# {"mass": 1e+30, "ratio": 1e-05, "price": 1.25, "count": 42}
serialize_json(value, float_notation="plain")
# {"mass": 1000000000000000000000000000000.0, "ratio": 0.00001, "price": 1.25, "count": 42}
```

Only the notation changes: the digits are the same, and the text reads back as
the same float. It applies to every float in the document, also in the result
of a handler or `fallback` and in NumPy values, and works with every other
control. Any other value of `float_notation` raises `ValueError`.

Limits:

- It helps with systems that keep the decimal point. A system that drops `.0`
  (JavaScript writes `1.0` as `1`) still turns such a float into an integer.
- Mapping keys are JSON strings and do not change (a float key stays
  `"1e+30"`), and neither does the order of set items.
- NaN and infinity are not affected: `allow_nan` decides, as before.
- `-0.0` is written as `-0.0`, but PostgreSQL `jsonb` gives back `0.0`.
- Very large and very small floats get long: more than 300 characters at the
  ends of the float range.
- `serialize_json_as_obj()` returns Python floats and has no such option; pass
  its result to `serialize_json(..., float_notation="plain")`.

## Intermediate JSON values

Use `serialize_json_as_obj()` when a detached JSON-compatible value is needed
before text encoding. Returned containers are mutable:

```python
from jserpy import serialize_json_as_obj

json_value = serialize_json_as_obj(person)
json_value["name"] = "Jane"
```

The result may be a dictionary, list, string, number, boolean, or `None`.

`serialize_json_as_obj()` accepts `allow_nan` and `fallback`, with the same
defaults and meaning as in `serialize_json()`. By default a NaN or infinite
float stays a float in the result. Pass `allow_nan=False` to raise `ValueError`
for one anywhere in the value, for example before storing the result in a
database that requires standard JSON:

```python
serialize_json_as_obj({"score": float("nan")})  # {"score": nan}
serialize_json_as_obj({"score": float("nan")}, allow_nan=False)  # raises ValueError
```

`serialize_json_as_dict()` remains available as a compatibility name and accepts
the same arguments and root values despite its historical name.

## Supported values

JSerPy supports JSON primitives and containers together with:

- dataclasses (including parameterized generic ones such as `Box[int]`, whose
  type arguments replace the type variables of the fields) and `Jsonable`
  implementations
- enums
- lists and tuples; a `NamedTuple` annotation restores the named tuple, each
  field read by its own annotation
- `bytes` encoded as Base64
- `datetime.datetime`, `datetime.date`, and `datetime.time` as ISO-8601 strings
- `Decimal` as a string, preserving precision and trailing zeroes
- `uuid.UUID` as its canonical text (`"0b7f1f6e-3c1c-4b7a-9d2e-5f6a7b8c9d0e"`); any
  text that `uuid.UUID()` reads is restored
- `Path` and `PurePath`; the annotation decides the class that is restored
  (`PureWindowsPath` stays one)
- general `Mapping` implementations
- sets and frozensets as deterministically ordered arrays
- NumPy arrays and scalars when NumPy is installed

Subclasses of `datetime`, `date`, `time`, `Decimal`, `UUID` and `bytes` are
written like their base class, and restored as the class in the annotation.

The target annotation decides how a JSON value is read, and a value of the wrong
shape raises `TypeError` (so that a `Union` tries its next member). `NewType`,
`Annotated[X, ...]` and `Final[X]` stand for the type they wrap. A `dict`
annotation takes only a JSON object (or `null`), and `str`, `int`, `float` and
`bool` annotations never take an object. A JSON scalar of another kind than a
`str`, `int`, `float` or `bool` annotation (a text for `int`) is not checked.

A dataclass field that is missing from the data takes its declared `default` or
`default_factory`, so JSON written before a field was added can still be read.
An explicit `null` is not replaced by the default: it is read as the annotation,
like any other value. A missing field without a default is passed as `None`.

Type aliases may refer to themselves, also through each other:

```python
Json = Union[None, bool, int, float, str, list["Json"], dict[str, "Json"]]


@dataclass
class Document:
    metadata: dict[str, Json] = field(default_factory=dict)
```

A name inside an alias is looked up in the module of the dataclass (or
`NamedTuple`) whose field uses the alias, so the alias has to be available there
under that name. Aliases that know where they were defined work anywhere, also
as the annotation passed to `deserialize_json()` itself: `type Json = ...`
statements (Python 3.12), `TypeAliasType("Json", ...)`, and
`jserpy.json_typing.JSON`.

NumPy notes: `null` is never read as a NumPy value (`Optional[np.ndarray]` and
`Optional[np.float64]` give `None`), `np.bytes_` is Base64 like `bytes`, and
`np.longdouble` is written as a JSON number rounded to double precision.
`np.clongdouble` and `np.complex128` have no JSON form.

Enum, tuple and UUID dictionary keys are supported: an Enum key is written as the
text of its value (`"2"` for a member with the value `2`) and restored as the
member with that text. Serialization raises an error
rather than silently losing data when distinct keys produce the same JSON key.
Cyclic references, and structures nested more deeply than the `json` module can
encode, raise `ValueError` as well.

`deserialize_json()` walks nested values without recursion, so recursive
dataclasses and containers deserialize as deeply as `json.loads()` parses.
`Jsonable.from_json()` implementations that call `deserialize_json()` themselves
still recurse: beyond the Python recursion limit, the outermost call raises
`ValueError`, as it does for input that never stops nesting (cyclic input).

## Contributing

Contributions are welcome. Run the test suite with:

```bash
python -m pytest src/tests
```

## License

This project is licensed under the MIT License. See `LICENSE` for details.
