"""Custom handlers: the `encode` / `decode` functions that callers register for a class.

A custom handler is looked up before the built-in handlers of `jserpy.json_handler`, so it can add a type that jserpy
does not know or replace how a known one is handled.
"""
import threading
import typing
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from types import UnionType
from typing import Any, Optional, TypeVar

T = TypeVar("T")

# What a `decode` function raises, besides TypeError, for data that is not of its type
_MISMATCH_ERRORS = (ValueError, ArithmeticError, LookupError)
# The message of the ValueError that `deserialize_json` raises for input nested too deeply. It is here because
# `CustomHandler.deserialize` tells that error by it from the ValueError of a mismatch.
NESTED_TOO_DEEPLY_TO_DESERIALIZE = "JSON structure is nested too deeply to deserialize"

# The types that JSON is made of (the stdlib encoder writes them without asking anyone), and the ones that every class
# or every union would match. Their subclasses can have a handler.
_RESERVED_TYPES = frozenset((str, int, float, bool, type(None), list, tuple, dict, object, UnionType))

# Whether a handler was ever registered in this process, in any registry. `jserpy.json_handler` checks it before every
# lookup, so that code that registers nothing pays for this check only.
in_use = False


class CustomHandler:
    """A registered `encode` / `decode` pair, with the interface of the built-in handlers (`JsonSerializingHandler`)."""

    __slots__ = ("serialize", "_decode", "subclasses")
    # not the handler of a container: `deserialize` is what runs
    deserialize_steps = None

    def __init__(self, encode: Callable[[Any], Any], decode: Callable[[Any, Any], Any], subclasses: bool):
        self.serialize = encode
        self._decode = decode
        self.subclasses = subclasses

    def deserialize(self, data: Any, cls: Any) -> Any:
        if data is None:
            # null is never passed to `decode` (so Optional[...] gets it)
            raise TypeError(f"Expected a JSON value for {cls}, got NoneType")
        try:
            return self._decode(data, cls)
        except _MISMATCH_ERRORS as error:
            if type(error) is ValueError and error.args == (NESTED_TOO_DEEPLY_TO_DESERIALIZE,):
                # not a mismatch: a `deserialize_json` call made by `decode` found the data nested too deeply, and
                # the outer call has to raise that same ValueError, not let a union try its next member
                raise
            # A TypeError, which unions need to try their next member. It names types only: the original error, which
            # may echo the data, is chained.
            raise TypeError(f"Invalid value for {cls}, got {type(data).__name__}") from error


class _Lookup(dict):
    """The lookups resolved from one set of handlers: a class -> its handler or None, filled as classes are looked up.

    It is never updated for other handlers: the registry replaces it as a whole (see `HandlerRegistry`).
    """

    __slots__ = ("handlers", "_inherited")

    def __init__(self, handlers: dict[type, CustomHandler]):
        super().__init__()
        self.handlers = handlers
        self._inherited = any(handler.subclasses for handler in handlers.values())

    def __missing__(self, cls: Any) -> Optional[CustomHandler]:
        handler = self.handlers.get(cls)
        if handler is None and self._inherited and isinstance(cls, type):
            # the nearest base class registered with subclasses=True (a virtual subclass does not have it in its MRO)
            for base in cls.__mro__[1:]:
                base_handler = self.handlers.get(base)
                if base_handler is not None and base_handler.subclasses:
                    handler = base_handler
                    break
        self[cls] = handler
        return handler


class HandlerRegistry:
    """The custom handlers of one layer of the lookup, such as the global registry.

    Registering is safe from any thread: under a lock, the handlers are copied, changed and put in place together with
    an empty cache of lookups, in one assignment. Looking up takes no lock, and never mixes two sets of handlers.
    """

    def __init__(self) -> None:
        self._lookup = _Lookup({})
        self._lock = threading.Lock()

    def register(self, cls: type[T], *, encode: Callable[[T], Any], decode: Callable[[Any, Any], T],
                 subclasses: bool = False, replace: bool = False) -> None:
        global in_use
        # `typing.Any` is a class from Python 3.11, and `isinstance(list[int], type)` is true before it
        if not isinstance(cls, type) or cls is Any or typing.get_origin(cls) is not None:
            # the type of the argument, not the argument: it may be a value passed by mistake
            raise TypeError(f"Expected a class to register a handler for, got {type(cls).__name__}")
        if cls in _RESERVED_TYPES:
            raise TypeError(f"A handler cannot be registered for {cls.__name__}")

        with self._lock:
            handlers = self._lookup.handlers
            if cls in handlers and not replace:
                raise ValueError(f"A handler is already registered for {cls} (replace=True replaces it)")
            self._lookup = _Lookup({**handlers, cls: CustomHandler(encode, decode, subclasses)})
            in_use = True

    def unregister(self, cls: type) -> None:
        with self._lock:
            handlers = dict(self._lookup.handlers)
            if cls not in handlers:
                raise KeyError(f"No handler is registered for {cls}")
            del handlers[cls]
            self._lookup = _Lookup(handlers)

    def find(self, cls: Any) -> Optional[CustomHandler]:
        """The handler registered for the class `cls`, else for its nearest base class registered with
        `subclasses=True`, else None."""
        return self._lookup[cls]

    def __getstate__(self) -> dict[str, Any]:
        # what a pickled `Codec` carries: the handlers, without the lock and the resolved lookups
        return {"handlers": self._lookup.handlers}

    def __setstate__(self, state: dict[str, Any]) -> None:
        global in_use
        self._lookup = _Lookup(state["handlers"])
        self._lock = threading.Lock()
        # in a process that registered nothing itself, such as a worker, this is how the handlers arrive
        in_use = in_use or bool(self._lookup.handlers)


_global_registry = HandlerRegistry()

# The layers of the lookup for the call in progress, first one first: the global registry alone, or, during a call
# through a `jserpy.Codec`, the registry of the codec and then the global one (unless `use_global=False`). A context
# variable, so that each thread and each asyncio task has its own.
_active: ContextVar[tuple[HandlerRegistry, ...]] = ContextVar("jserpy_registries", default=(_global_registry,))


@contextmanager
def active_registries(registries: tuple[HandlerRegistry, ...]) -> Iterator[None]:
    """Make `registries` the layers of the lookup, in that order, for the jserpy calls made inside the block."""
    token = _active.set(registries)
    try:
        yield
    finally:
        _active.reset(token)


def find_custom_handler(cls: Any) -> Optional[CustomHandler]:
    """The custom handler of `cls`, a class or the origin of a generic alias (`Box` for `Box[int]`), or None.

    A layer is searched completely before the next one: the handler that the first layer has for a base class of
    `cls` is returned even if the second layer has one for `cls` itself.
    """
    for registry in _active.get():
        # `registry.find(cls)`, without the call
        handler = registry._lookup[cls]
        if handler is not None:
            return handler
    return None


def register(cls: type[T], *, encode: Callable[[T], Any], decode: Callable[[Any, Any], T],
             subclasses: bool = False, replace: bool = False) -> None:
    """Register `encode` and `decode` as the handler of the class `cls`, for the jserpy calls of the whole process.

    The exceptions are the calls made through a `jserpy.Codec`: one that has a handler of its own for the class uses
    that one, and one created with `use_global=False` uses none of the handlers registered here.

    The handler is used before the built-in ones, so `cls` may be a class jserpy does not know or one it already
    handles (`datetime`, an `Enum`, a dataclass, ...). With `subclasses=True` it also serves the subclasses of `cls`
    that have no nearer registration. A generic class is registered itself (`Box`, not `Box[int]`).

    `encode(value)` returns anything jserpy can serialize; the result is serialized by jserpy in turn.
    `decode(data, cls)` receives the JSON value and the annotation (`Box[int]` as a whole) and returns the object. It
    is never called with null. A TypeError from it means that the data is not of that type (a union then tries its
    next member); ValueError, ArithmeticError and LookupError are turned into such a TypeError.

    An object of `cls` can be a mapping key if `encode` returns a str for it: that text is the key, and `decode`
    receives it. Any other result raises TypeError for the key.

    Raises TypeError if `cls` is not a class or is one of str, int, float, bool, NoneType, list, tuple, dict, object
    and types.UnionType (their subclasses can be registered), and ValueError if `cls` already has a handler and
    `replace` is false.
    """
    _global_registry.register(cls, encode=encode, decode=decode, subclasses=subclasses, replace=replace)


def unregister(cls: type) -> None:
    """Remove the handler that `register` added for `cls` itself. Raises KeyError if there is none."""
    _global_registry.unregister(cls)
