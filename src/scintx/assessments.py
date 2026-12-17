# Copyright (c) 2026 Contributors to the Eclipse Foundation
# SPDX-License-Identifier: EPL-2.0
"""Submit, wait and optionally evaluate policy within one deadline."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from threading import Event
from typing import TYPE_CHECKING

from . import _constants
from ._polling import poll_deadline
from .artifact import ArtifactInput
from .errors import _retain_submission
from .options import CompletionHandler, _invoke_completion, _validate_completion_handler
from .policy import PolicyReport, PolicyVerdict
from .submission import Submission

if TYPE_CHECKING:
    from .scintx_client import ScintxClient


@dataclass(frozen=True)
class Assessment:
    """A terminal snapshot and the gateway policy report for it."""

    submission: Submission
    policy_report: PolicyReport

    @property
    def verdict(self) -> PolicyVerdict | str:
        """The report's ``PolicyVerdict``, or the raw string for an unfamiliar value."""
        return self.policy_report.policy_verdict


class Assessments:
    def __init__(self, client: ScintxClient):
        self._client = client

    def run(
        self,
        artifact: ArtifactInput,
        *,
        deadline_seconds: float = _constants.DEFAULT_DEADLINE_SECONDS,
        poll_seconds: float = _constants.DEFAULT_POLL_INTERVAL_SECONDS,
        cancel: Event | None = None,
        on_complete: CompletionHandler | None = None,
    ) -> Submission:
        _validate_completion_handler(on_complete)
        deadline = poll_deadline(deadline_seconds, poll_seconds)
        handle = self._client.submissions._create(
            artifact, cancel=cancel, deadline=deadline
        )
        return handle._wait_until(deadline, poll_seconds, cancel, on_complete)

    def evaluate(
        self,
        artifact: ArtifactInput,
        *,
        deadline_seconds: float = _constants.DEFAULT_DEADLINE_SECONDS,
        poll_seconds: float = _constants.DEFAULT_POLL_INTERVAL_SECONDS,
        cancel: Event | None = None,
        on_complete: Callable[[Assessment], None] | None = None,
    ) -> Assessment:
        """Create, wait and read policy within one deadline, then notify with the assessment."""
        _validate_completion_handler(on_complete)
        deadline = poll_deadline(deadline_seconds, poll_seconds)
        handle = self._client.submissions._create(
            artifact, cancel=cancel, deadline=deadline
        )
        submission = handle._wait_until(deadline, poll_seconds, cancel, None)
        with _retain_submission(handle.id, submission):
            report = handle._read_policy_report(
                submission, cancel=cancel, deadline=deadline
            )
            self._client._check(cancel, deadline, submission)
        assessment = Assessment(submission, report)
        _invoke_completion(assessment, on_complete)
        return assessment
