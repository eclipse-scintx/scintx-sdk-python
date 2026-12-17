# Copyright (c) 2026 Contributors to the Eclipse Foundation
# SPDX-License-Identifier: EPL-2.0
"""Wait for a terminal submission within one deadline."""

from __future__ import annotations

import math
from typing import TYPE_CHECKING

from . import _constants
from ._gateway_http import _deadline_after
from .errors import UnsupportedStateError, _retain_submission
from .submission import _TERMINAL_STATES

if TYPE_CHECKING:
    from .scintx_client import ScintxClient


def poll_deadline(deadline_seconds: float, poll_seconds: float) -> float:
    if (
        isinstance(deadline_seconds, bool)
        or isinstance(poll_seconds, bool)
        or not math.isfinite(deadline_seconds)
        or not math.isfinite(poll_seconds)
        or deadline_seconds <= 0
        or poll_seconds <= 0
    ):
        raise ValueError("Positive finite polling bounds required")
    return _deadline_after(deadline_seconds)


def poll_submission(
    client: ScintxClient, submission, read, poll_seconds, cancel, deadline
):
    while True:
        with _retain_submission(submission["id"], submission):
            client._check(cancel, deadline)
            status = submission["status"]
            if status in _TERMINAL_STATES:
                return submission
            if status not in ("accepted", "running"):
                raise UnsupportedStateError(submission)
            client._wait(poll_seconds, cancel, deadline)
            submission = read(submission["id"], cancel=cancel, deadline=deadline)
            poll_seconds = min(
                _constants.MAX_POLL_INTERVAL_SECONDS,
                poll_seconds * _constants.POLL_MULTIPLIER,
            )
