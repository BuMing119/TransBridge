# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Read-only copies of explicitly requested workbench values."""

from collections.abc import Iterable, Iterator, Mapping
from dataclasses import dataclass
from types import MappingProxyType
from typing import Any


@dataclass(frozen=True, eq=False)
class Record(Mapping[str, Any]):
    """Fields are available as attributes or via record["field"]."""

    _fields: MappingProxyType

    def __init__(self, fields: dict):
        object.__setattr__(self, "_fields", MappingProxyType({key: _freeze(value) for key, value in fields.items()}))

    def __getattr__(self, name: str) -> Any:
        try:
            return self._fields[name]
        except KeyError:
            raise AttributeError(name) from None

    def __getitem__(self, key: str) -> Any:
        return self._fields[key]

    def __iter__(self) -> Iterator[str]:
        return iter(self._fields)

    def __len__(self) -> int:
        return len(self._fields)

    def __repr__(self) -> str:
        return repr(dict(self._fields))


def _freeze(value):
    if isinstance(value, dict):
        return Record(value)
    if isinstance(value, list):
        return tuple(_freeze(item) for item in value)
    return value


def iter_values[T](values: Iterable[T]) -> Iterator[T]:
    if isinstance(values, (str, bytes)):
        raise TypeError("请传入列表或迭代器，不能传入单个字符串。")
    return iter(values)


def as_list[T](values: Iterable[T]) -> list[T]:
    return list(iter_values(values))
