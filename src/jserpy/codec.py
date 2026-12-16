"""`Codec`: a serializer and deserializer with custom handlers of its own."""
from collections.abc import Callable
from typing import Any, TypeVar

from jserpy import _registry, json_handler
from jserpy.json_handler import Fallback, FloatNotation
from jserpy.json_typing import JSON

T = TypeVar("T")


class Codec:
    """A serializer and deserializer with custom handlers of its own, next to the ones of `jserpy.register`.

    Its handlers are used only by the calls made through it:

        legacy = Codec()
        legacy.register(datetime, encode=to_epoch, decode=from_epoch)
        legacy.serialize_json(order)    # datetimes as epoch seconds
        jserpy.serialize_json(order)    # datetimes as ISO 8601 text, as without the codec

    For every value and annotation, a handler is looked for in the codec, then in the global registry of
    `jserpy.register` as it is at the time of the call (skipped with `use_global=False`), then among the built-in
    handlers; `fallback` comes last. A layer is searched completely before the next one: the handler that the codec
    has for a base class, registered with `subclasses=True`, is used before a global handler for the class itself.

    A `jserpy.serialize_json` or `jserpy.deserialize_json` call made during a call through the codec (by an `encode`,
    `decode` or `fallback` function, a `to_json` or `from_json` method) uses the codec as well; a call through another
    codec uses that one, until it returns. Each thread and each asyncio task has its own codec in use.

    A codec can be pickled if its `encode` and `decode` functions can (module-level functions, not lambdas).
    """

    def __init__(self, *, use_global: bool = True) -> None:
        self._handlers = _registry.HandlerRegistry()
        self._use_global = use_global

    def register(self, cls: type[T], *, encode: Callable[[T], Any], decode: Callable[[Any, Any], T],
                 subclasses: bool = False, replace: bool = False) -> None:
        """Register `encode` and `decode` as the handler of the class `cls` in this codec: see `jserpy.register`.

        A class that also has a global handler is not a duplicate: the handler of the codec is the one used.
        """
        self._handlers.register(cls, encode=encode, decode=decode, subclasses=subclasses, replace=replace)

    def unregister(self, cls: type) -> None:
        """Remove the handler that `register` added to this codec for `cls` itself. Raises KeyError if there is none."""
        self._handlers.unregister(cls)

    def _registries(self) -> tuple[_registry.HandlerRegistry, ...]:
        # built for every call and not kept, so that the codec is pickled without the global registry
        if self._use_global:
            return self._handlers, _registry._global_registry
        return (self._handlers,)

    def serialize_json(
        self,
        obj: Any,
        *,
        ensure_ascii: bool = True,
        allow_nan: bool = True,
        indent: int | str | None = None,
        separators: tuple[str, str] | None = None,
        sort_keys: bool = False,
        fallback: Fallback | None = None,
        float_notation: FloatNotation = "repr",
    ) -> str:
        """`jserpy.serialize_json` with the handlers of this codec: the same arguments, result and errors."""
        with _registry.active_registries(self._registries()):
            return json_handler.serialize_json(
                obj,
                ensure_ascii=ensure_ascii,
                allow_nan=allow_nan,
                indent=indent,
                separators=separators,
                sort_keys=sort_keys,
                fallback=fallback,
                float_notation=float_notation,
            )

    def serialize_json_as_obj(self, obj: Any, *, allow_nan: bool = True, fallback: Fallback | None = None) -> "JSON":
        """`jserpy.serialize_json_as_obj` with the handlers of this codec: the same arguments, result and errors."""
        with _registry.active_registries(self._registries()):
            return json_handler.serialize_json_as_obj(obj, allow_nan=allow_nan, fallback=fallback)

    def deserialize_json(self, data: JSON, cls: type[T]) -> T:
        """`jserpy.deserialize_json` with the handlers of this codec: the same arguments, result and errors."""
        with _registry.active_registries(self._registries()):
            return json_handler.deserialize_json(data, cls)
