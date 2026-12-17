from inspect import Parameter, signature
from typing import Literal, get_type_hints

import pytest

import jserpy
from jserpy import (
    deserialize_json,
    serialize_json,
    serialize_json_as_dict,
    serialize_json_as_obj,
)
from jserpy.json_handler import (
    deserialize_json as handler_deserialize_json,
    serialize_json as handler_serialize_json,
    serialize_json_as_dict as handler_serialize_json_as_dict,
    serialize_json_as_obj as handler_serialize_json_as_obj,
)
from jserpy.json_typing import JSON


def test_required_functions_are_deliberate_root_exports():
    assert jserpy.deserialize_json is handler_deserialize_json
    assert jserpy.serialize_json is handler_serialize_json
    assert jserpy.serialize_json_as_dict is handler_serialize_json_as_dict
    assert jserpy.serialize_json_as_obj is handler_serialize_json_as_obj


def test_serialize_json_public_signature():
    parameters = signature(serialize_json).parameters

    assert tuple(parameters) == (
        "obj",
        "ensure_ascii",
        "allow_nan",
        "indent",
        "separators",
        "sort_keys",
        "fallback",
        "float_notation",
    )
    assert parameters["obj"].kind is Parameter.POSITIONAL_OR_KEYWORD
    assert parameters["obj"].default is Parameter.empty
    for name in tuple(parameters)[1:]:
        assert parameters[name].kind is Parameter.KEYWORD_ONLY
    assert parameters["ensure_ascii"].default is True
    assert parameters["allow_nan"].default is True
    assert parameters["indent"].default is None
    assert parameters["separators"].default is None
    assert parameters["sort_keys"].default is False
    assert parameters["fallback"].default is None
    assert parameters["float_notation"].default == "repr"
    assert get_type_hints(serialize_json)["float_notation"] == Literal["repr", "plain"]
    assert get_type_hints(serialize_json)["return"] is str


def test_intermediate_public_signatures_and_return_types():
    for serializer in (serialize_json_as_obj, serialize_json_as_dict):
        parameters = signature(serializer).parameters
        assert tuple(parameters) == ("obj", "allow_nan", "fallback")
        assert parameters["obj"].kind is Parameter.POSITIONAL_OR_KEYWORD
        assert parameters["obj"].default is Parameter.empty
        for name in ("allow_nan", "fallback"):
            assert parameters[name].kind is Parameter.KEYWORD_ONLY
        assert parameters["allow_nan"].default is True
        assert parameters["fallback"].default is None
        assert get_type_hints(serializer)["return"] == JSON


def test_deserialize_json_keeps_existing_public_signature():
    parameters = signature(deserialize_json).parameters

    assert tuple(parameters) == ("data", "cls")
    assert all(
        parameter.kind is Parameter.POSITIONAL_OR_KEYWORD
        for parameter in parameters.values()
    )
    assert all(parameter.default is Parameter.empty for parameter in parameters.values())


def test_registration_functions_are_deliberate_root_exports():
    from jserpy import _registry

    assert jserpy.register is _registry.register
    assert jserpy.unregister is _registry.unregister
    assert {"register", "unregister"} <= set(jserpy.__all__)


def test_register_public_signature():
    parameters = signature(jserpy.register).parameters

    assert tuple(parameters) == ("cls", "encode", "decode", "subclasses", "replace")
    assert parameters["cls"].kind is Parameter.POSITIONAL_OR_KEYWORD
    for name in tuple(parameters)[1:]:
        assert parameters[name].kind is Parameter.KEYWORD_ONLY
    for name in ("cls", "encode", "decode"):
        assert parameters[name].default is Parameter.empty
    assert parameters["subclasses"].default is False
    assert parameters["replace"].default is False
    assert signature(jserpy.register).return_annotation is None


def test_unregister_public_signature():
    parameters = signature(jserpy.unregister).parameters

    assert tuple(parameters) == ("cls",)
    assert parameters["cls"].kind is Parameter.POSITIONAL_OR_KEYWORD
    assert parameters["cls"].default is Parameter.empty
    assert signature(jserpy.unregister).return_annotation is None


def test_codec_is_a_deliberate_root_export():
    from jserpy.codec import Codec

    assert jserpy.Codec is Codec
    assert "Codec" in jserpy.__all__
    parameters = signature(Codec).parameters
    assert tuple(parameters) == ("use_global",)
    assert parameters["use_global"].kind is Parameter.KEYWORD_ONLY
    assert parameters["use_global"].default is True
    # the backward-compatible alias of the module is not repeated on the codec
    assert not hasattr(Codec, "serialize_json_as_dict")


@pytest.mark.parametrize(
    "name", ["register", "unregister", "serialize_json", "serialize_json_as_obj", "deserialize_json"]
)
def test_codec_method_has_the_parameters_and_defaults_of_the_module_function(name):
    def described(function):
        hints = get_type_hints(function)
        parameters = [
            (parameter.name, parameter.kind, parameter.default, repr(hints.get(parameter.name)))
            for parameter in signature(function).parameters.values()
        ]
        return parameters, repr(hints.get("return"))

    method_parameters, method_return = described(getattr(jserpy.Codec, name))
    function_parameters, function_return = described(getattr(jserpy, name))

    assert method_parameters[0][:2] == ("self", Parameter.POSITIONAL_OR_KEYWORD)
    assert method_parameters[1:] == function_parameters
    assert method_return == function_return
