# Copyright (c) 2026 Contributors to the Eclipse Foundation
# SPDX-License-Identifier: EPL-2.0
"""Call options and the synchronous completion callback contract."""

from __future__ import annotations

import inspect
from collections.abc import Callable
from threading import Event
from typing import TypedDict, TypeVar, cast

from .submission import Submission


class CallOptions(TypedDict, total=False):
    cancel: Event | None


class WaitOptions(TypedDict, total=False):
    cancel: Event | None
    deadline_seconds: float
    poll_seconds: float


CompletionHandler = Callable[[Submission], None]
_CompletionResult = TypeVar("_CompletionResult")


def _validate_completion_handler(handler: Callable[..., None] | None) -> None:
    if handler is None:
        return
    if callable(handler) and not inspect.iscoroutinefunction(handler):
        try:
            call = handler.__call__
        except AttributeError:
            return
        if not inspect.iscoroutinefunction(call):
            return
    raise TypeError("on_complete must be a synchronous callable")


def _invoke_completion(
    value: _CompletionResult, handler: Callable[[_CompletionResult], None] | None
) -> None:
    if handler is not None:
        # An untyped decorator can wrap an async handler in a regular function.
        result = cast(Callable[[_CompletionResult], object], handler)(value)
        if inspect.isawaitable(result):
            if inspect.iscoroutine(result):
                result.close()
            raise TypeError("on_complete must be synchronous; it returned an awaitable")


def _notify_completion(snapshot: Submission, handler: CompletionHandler | None) -> None:
    if snapshot.is_terminal:
        _invoke_completion(snapshot, handler)
