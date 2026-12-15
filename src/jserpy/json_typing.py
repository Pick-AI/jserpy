from typing import TYPE_CHECKING, Dict, ForwardRef, List, TypeAlias, Union

# https://github.com/python/typing/issues/182#issuecomment-1320974824
# All major type checkers now support recursive type aliases by default, so this should largely work:
# JSON: TypeAlias = Union[Dict[str, "JSON"], List["JSON"], str, int, float, bool, None]
if TYPE_CHECKING:
    JSON: TypeAlias = Union[
        Dict[str, "JSON"],
        List["JSON"],
        str,
        int,
        float,
        bool,
        None,
    ]
else:
    # The same alias, with references that name this module: `deserialize_json` can then evaluate them wherever the
    # alias is used, also in a module that imports it under another name (a plain "JSON" is looked up in the module
    # of the dataclass that uses it)
    _JSON = ForwardRef("JSON", module=__name__)
    JSON = Union[
        Dict[str, _JSON],
        List[_JSON],
        str,
        int,
        float,
        bool,
        None,
    ]
