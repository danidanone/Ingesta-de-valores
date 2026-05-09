"""Result type helpers for explicit error handling."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, Generic, TypeVar

T = TypeVar("T")
E = TypeVar("E")
U = TypeVar("U")


@dataclass(frozen=True)
class Ok(Generic[T]):
    """Success container."""

    value: T


@dataclass(frozen=True)
class Err(Generic[E]):
    """Error container with a source tag."""

    error: E
    source: str


Result = Ok[T] | Err[E]


def is_ok(result: Result[T, E]) -> bool:
    """True if result is Ok."""

    return isinstance(result, Ok)


def is_err(result: Result[T, E]) -> bool:
    """True if result is Err."""

    return isinstance(result, Err)


def map_result(result: Result[T, E], fn: Callable[[T], U]) -> Result[U, E]:
    """Map a success value to a new value, pass through Err unchanged."""

    if isinstance(result, Ok):
        return Ok(fn(result.value))
    return result


def map_err(result: Result[T, E], fn: Callable[[E], U]) -> Result[T, U]:
    """Map an error value to a new value, pass through Ok unchanged."""

    if isinstance(result, Err):
        return Err(fn(result.error), source=result.source)
    return result
