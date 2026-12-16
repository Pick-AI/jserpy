import asyncio
import json
import pickle
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest

import jserpy
from jserpy import Codec, _registry, deserialize_json, serialize_json
from jserpy.jsonable import Jsonable
# `restore_global_registry` is an autouse fixture: importing it makes it restore the global registry and the "in use"
# flag after each test of this module too
from test_custom_handlers import (  # noqa: F401
    EUR, EUR_JSON, Box, Level, Money, Point, Point3D, decode_money, encode_money, restore_global_registry,
)

P = Point(1, 2)
P_JSON = '{"x": 1, "y": 2}'


def tagged(tag):
    """A handler of a dataclass that writes the fields under `tag`, which tells the registration that served a value."""
    return {"encode": lambda value: {tag: dict(vars(value))}, "decode": lambda data, cls: cls(**data[tag])}


def under(tag, fields=P_JSON):
    return f'{{"{tag}": {fields}}}'


def round_trip(value, cls, via=jserpy):
    """Through the module functions, or through the codec `via`."""
    text = via.serialize_json(value)
    return text, via.deserialize_json(json.loads(text), cls)


class Holder:
    def __init__(self, point):
        self.point = point

    def __eq__(self, other):
        return type(other) is type(self) and self.point == other.point


def encode_holder(holder):
    # the module function: during a call through a codec, it is a nested call
    return {"text": serialize_json(holder.point)}


def decode_holder(data, cls):
    return cls(deserialize_json(json.loads(data["text"]), Point))


class JsonableHolder(Holder, Jsonable):
    def to_json(self):
        return encode_holder(self)

    @classmethod
    def from_json(cls, data):
        return decode_holder(data, cls)


def held(point_text):
    """The JSON of a holder whose nested call wrote the point as `point_text`."""
    return json.dumps({"text": point_text})


def holder_codecs(wrap=lambda function: function):
    """Two codecs that write a point under their own tag, and a holder through nested calls of the module functions."""
    codecs = {tag: Codec() for tag in ("first", "second")}
    encode, decode = wrap(encode_holder), wrap(decode_holder)
    for tag, codec in codecs.items():
        codec.register(Point, **tagged(tag))
        codec.register(Holder, encode=encode, decode=decode)
    return codecs


def at_the_same_time(function):
    """`function` for two threads: when it starts and when it ends, both are inside their call through a codec."""
    both_inside = Barrier(2, timeout=10)

    def wrapper(*args):
        both_inside.wait()
        result = function(*args)
        both_inside.wait()
        return result

    return wrapper


def test_codec_handler_is_used_only_through_that_codec():
    codec = Codec()
    codec.register(Point, **tagged("codec"))
    codec.register(Money, encode=encode_money, decode=decode_money)

    assert round_trip((P, EUR), tuple[Point, Money], codec) == (f'[{under("codec")}, {EUR_JSON}]', (P, EUR))

    # the module functions are what they are without the codec: the built-in handler, and none for Money
    assert round_trip(P, Point) == (P_JSON, P)
    with pytest.raises(TypeError):
        serialize_json(EUR)
    assert not isinstance(deserialize_json(json.loads(EUR_JSON), Money), Money)


def test_handler_is_looked_for_in_the_codec_then_globally_then_built_in_then_fallback():
    codec = Codec()
    codec.register(Point, **tagged("codec"))
    jserpy.register(Point, **tagged("global"))
    jserpy.register(Money, encode=encode_money, decode=decode_money)
    value, cls = (P, EUR, Level.LOW), tuple[Point, Money, Level]

    assert round_trip(value, cls, codec) == (f'[{under("codec")}, {EUR_JSON}, 1]', value)
    assert round_trip(value, cls) == (f'[{under("global")}, {EUR_JSON}, 1]', value)
    # the fallback is called for the box only, and what it returns goes through the same layers
    assert codec.serialize_json([P, Box(P)], fallback=lambda box: box.item) == f'[{under("codec")}, {under("codec")}]'

    codec.unregister(Point)
    assert round_trip(value, cls, codec) == (f'[{under("global")}, {EUR_JSON}, 1]', value)
    jserpy.unregister(Point)
    assert round_trip(value, cls, codec) == (f'[{P_JSON}, {EUR_JSON}, 1]', value)


def test_layer_beats_specificity():
    value, fields = Point3D(1, 2, 3), '{"x": 1, "y": 2, "z": 3}'
    codec = Codec()
    codec.register(Point, subclasses=True, **tagged("codec base"))
    jserpy.register(Point3D, **tagged("global exact"))

    assert round_trip(value, Point3D, codec) == (under("codec base", fields), value)
    assert round_trip(value, Point3D) == (under("global exact", fields), value)

    # inside one layer, the exact registration wins
    codec.register(Point3D, **tagged("codec exact"))
    assert round_trip(value, Point3D, codec) == (under("codec exact", fields), value)


def test_codec_registration_follows_the_rules_of_the_global_one_inside_its_layer():
    codec = Codec()
    jserpy.register(Point, **tagged("global"))
    codec.register(Point, **tagged("codec"))  # another layer: not a duplicate

    with pytest.raises(ValueError, match="already registered"):
        codec.register(Point, **tagged("again"))
    codec.register(Point, replace=True, **tagged("replaced"))
    assert round_trip(P, Point, codec) == (under("replaced"), P)
    with pytest.raises(TypeError, match="cannot be registered for str"):
        codec.register(str, **tagged("str"))

    codec.unregister(Point)
    with pytest.raises(KeyError):
        codec.unregister(Point)
    assert round_trip(P, Point, codec) == (under("global"), P)


def test_global_registry_is_read_at_the_time_of_the_call():
    codec = Codec()
    assert round_trip(P, Point, codec) == (P_JSON, P)

    jserpy.register(Point, **tagged("global"))  # after the codec was created
    assert round_trip(P, Point, codec) == (under("global"), P)

    jserpy.unregister(Point)
    assert round_trip(P, Point, codec) == (P_JSON, P)


def test_codec_without_use_global_ignores_the_global_registry():
    jserpy.register(Point, **tagged("global"))
    jserpy.register(Money, encode=encode_money, decode=decode_money)
    codec = Codec(use_global=False)

    assert round_trip(P, Point, codec) == (P_JSON, P)
    with pytest.raises(TypeError):
        codec.serialize_json(EUR)

    # nor do the module functions called during its calls
    assert round_trip(JsonableHolder(P), JsonableHolder, codec) == (held(P_JSON), JsonableHolder(P))
    assert round_trip(JsonableHolder(P), JsonableHolder) == (held(under("global")), JsonableHolder(P))

    codec.register(Point, **tagged("codec"))
    assert round_trip(P, Point, codec) == (under("codec"), P)


def test_two_codecs_with_different_handlers_for_one_type_used_alternately():
    codecs = holder_codecs()

    for _ in range(2):
        for tag, codec in codecs.items():
            assert round_trip([P], list[Point], codec) == (f"[{under(tag)}]", [P])
        assert round_trip([P], list[Point]) == (f"[{P_JSON}]", [P])


@pytest.mark.parametrize("holder_cls", [Holder, JsonableHolder], ids=["encode-decode", "to_json-from_json"])
def test_module_function_called_during_a_codec_call_uses_the_codec(holder_cls):
    codec = Codec()
    codec.register(Point, **tagged("codec"))
    if holder_cls is Holder:
        codec.register(Holder, encode=encode_holder, decode=decode_holder)
    value = holder_cls(P)

    assert round_trip(value, holder_cls, codec) == (held(under("codec")), value)
    assert codec.serialize_json(Box(value), fallback=lambda box: serialize_json(box.item)) == json.dumps(
        held(under("codec"))
    )


def test_nested_call_through_another_codec_switches_to_it_and_back():
    outer, inner = Codec(), Codec()
    outer.register(Point, **tagged("outer"))
    inner.register(Point, **tagged("inner"))

    def encode(holder):
        # through `inner`, then the module function, which is in `outer` again, as is the point that is returned
        return [inner.serialize_json(holder.point), serialize_json(holder.point), holder.point]

    def decode(data, cls):
        first = inner.deserialize_json(json.loads(data[0]), Point)
        return cls((first, deserialize_json(json.loads(data[1]), Point), deserialize_json(data[2], Point)))

    outer.register(Holder, encode=encode, decode=decode)

    text = json.dumps([under("inner"), under("outer"), {"outer": {"x": 1, "y": 2}}])
    assert round_trip(Holder(P), Holder, outer) == (text, Holder((P, P, P)))


def test_codec_in_use_is_restored_after_an_exception():
    def fail(*args):
        raise RuntimeError("bug")

    codec = Codec()
    codec.register(Point, encode=fail, decode=fail)

    for call in (codec.serialize_json, codec.serialize_json_as_obj, lambda point: codec.deserialize_json({}, Point)):
        with pytest.raises(RuntimeError, match="bug"):
            call(P)
        # the module functions do not use the codec
        assert round_trip(P, Point) == (P_JSON, P)


def test_threads_run_different_codecs_at_the_same_time():
    codecs = holder_codecs(at_the_same_time)

    with ThreadPoolExecutor(2) as pool:
        results = list(pool.map(lambda codec: round_trip(Holder(P), Holder, codec), codecs.values()))

    assert results == [(held(under(tag)), Holder(P)) for tag in codecs]


def test_asyncio_tasks_run_different_codecs_at_the_same_time():
    # a call through a codec does not await: two tasks are inside one at the same time only through threads, which
    # run in a copy of the context of their task
    codecs = holder_codecs(at_the_same_time)

    async def run_all():
        calls = (asyncio.to_thread(round_trip, Holder(P), Holder, codec) for codec in codecs.values())
        return await asyncio.gather(*calls)

    assert asyncio.run(run_all()) == [(held(under(tag)), Holder(P)) for tag in codecs]


def test_every_serialize_option_is_forwarded():
    codec = Codec()
    value = {"b": "é", "a": Box(1e30)}
    options = {
        "ensure_ascii": False,
        "indent": 1,
        "separators": (",", ":"),
        "sort_keys": True,
        "fallback": lambda box: box.item,
        "float_notation": "plain",
    }
    plain = "1" + "0" * 30 + ".0"

    text = codec.serialize_json(value, **options)
    assert text == f'{{\n "a":{plain},\n "b":"é"\n}}' == serialize_json(value, **options)
    assert codec.serialize_json(float("nan")) == "NaN"
    with pytest.raises(ValueError):
        codec.serialize_json(float("nan"), allow_nan=False)

    # a float that an `encode` of the codec returns is written in the notation asked for, as any float is
    codec.register(Point, encode=lambda point: point.x * 1e30, decode=lambda data, cls: cls(1, 2))
    assert codec.serialize_json([P], float_notation="plain") == f"[{plain}]"


def test_serialize_json_as_obj_uses_the_codec_and_forwards_its_options():
    codec = Codec()
    codec.register(Point, **tagged("codec"))

    assert codec.serialize_json_as_obj([P, Box(P)], fallback=lambda box: box.item) == [{"codec": {"x": 1, "y": 2}}] * 2
    assert jserpy.serialize_json_as_obj(P) == {"x": 1, "y": 2}

    assert codec.serialize_json_as_obj([float("inf")]) == [float("inf")]
    with pytest.raises(ValueError):
        codec.serialize_json_as_obj([float("inf")], allow_nan=False)


def test_codec_of_module_level_functions_survives_pickle():
    jserpy.register(Point, **tagged("global"))
    codec = Codec(use_global=False)
    codec.register(Money, encode=encode_money, decode=decode_money)
    payload = pickle.dumps(codec)

    # as in a worker process, where nothing was registered before the codec arrives
    _registry.in_use = False
    restored = pickle.loads(payload)

    # its handlers, and `use_global=False`
    assert round_trip((EUR, P), tuple[Money, Point], restored) == (f"[{EUR_JSON}, {P_JSON}]", (EUR, P))

    # a codec of its own: registering in it does not change the first one
    restored.register(Point, **tagged("restored"))
    restored.unregister(Money)
    assert round_trip((EUR, P), tuple[Money, Point], codec) == (f"[{EUR_JSON}, {P_JSON}]", (EUR, P))
    with pytest.raises(TypeError):
        restored.serialize_json(EUR)
