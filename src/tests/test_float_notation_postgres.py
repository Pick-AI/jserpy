"""Optional: floats written with `float_notation="plain"` are still floats after a PostgreSQL `jsonb` round trip.

Skipped unless JSERPY_TEST_POSTGRES_DSN names a database (a throwaway one) and psycopg is installed. Nothing is
created in the database: the text is only cast to jsonb and back.
"""
import json
import math
import os
import random
import struct

import pytest

from jserpy import serialize_json

DSN = os.environ.get("JSERPY_TEST_POSTGRES_DSN")
if not DSN:
    pytest.skip("JSERPY_TEST_POSTGRES_DSN is not set", allow_module_level=True)
psycopg = pytest.importorskip("psycopg")


def numbers():
    rng = random.Random(7)
    values = [1.25, 1.0, 0.0, 1e16, 1e22, 1e23, 1e30, -1e30, 1.7976931348623157e308, 2.0**53, 1e-5, 5e-324, 42, 10**40]
    bit_patterns = (struct.unpack("<d", rng.randbytes(8))[0] for _ in range(3000))
    values += [value for value in bit_patterns if math.isfinite(value)]
    return values + [rng.uniform(-1, 1) * 10.0 ** rng.randint(-30, 30) for _ in range(2000)]


def through_jsonb(text):
    with psycopg.connect(DSN) as connection:
        return json.loads(connection.execute("select %s::jsonb::text", (text,)).fetchone()[0])


def test_plain_floats_keep_type_and_value_through_jsonb():
    values = numbers()

    restored = through_jsonb(serialize_json({"values": values, "text": "1e+30"}, float_notation="plain"))

    assert restored["text"] == "1e+30"
    assert restored["values"] == values
    assert [type(value) for value in restored["values"]] == [type(value) for value in values]


def test_repr_floats_change_type_through_jsonb():
    # The reason for the option: jsonb writes 1e+30 back without an exponent and without a decimal point
    assert type(through_jsonb(serialize_json([1e30]))[0]) is int
    assert type(through_jsonb(serialize_json([1e30], float_notation="plain"))[0]) is float
