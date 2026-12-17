# Copyright (c) 2026 Contributors to the Eclipse Foundation
# SPDX-License-Identifier: EPL-2.0
"""Submit artifacts and read reports using a reusable gateway handle."""

from __future__ import annotations

import re
from contextlib import ExitStack
from dataclasses import dataclass, field
from threading import Event
from typing import TYPE_CHECKING, Any

from . import _constants
from ._gateway_http import _deadline_after, _retry_delay
from ._policy_validation import validate_fetched_policy
from ._polling import poll_deadline, poll_submission
from ._upload_source import multipart_file
from ._wire_model import snapshot_copy
from .artifact import ArtifactInput, json_artifact
from .errors import (
    AmbiguousSubmissionError,
    HttpStatusError,
    PolicyReportPendingError,
    PollTimeoutError,
    ProtocolError,
    RequestTimeoutError,
    TransportError,
    UploadSourceError,
    _retain_submission,
    _UploadReadError,
)
from .options import CompletionHandler, _notify_completion, _validate_completion_handler
from .policy import PolicyReport
from .reports import AggregateReport
from .submission import Submission

if TYPE_CHECKING:
    from .scintx_client import ScintxClient


class Submissions:
    def __init__(self, client: ScintxClient):
        self._client = client

    def create(
        self,
        artifact: ArtifactInput,
        *,
        cancel: Event | None = None,
    ) -> SubmissionHandle:
        """Submit one artifact once. A caller can persist the returned ID for later reads."""
        return self._create(artifact, cancel=cancel, deadline=None)

    def _create(
        self, artifact: ArtifactInput, *, cancel: Event | None, deadline: float | None
    ) -> SubmissionHandle:
        if not isinstance(artifact, dict):
            raise ValueError("Specify one artifact using purl, digest, or content")
        request_end = _deadline_after(
            self._client.upload_timeout
            if "content" in artifact
            else self._client.timeout
        )
        self._client._check(cancel, deadline, request_end=request_end)
        with ExitStack() as opened:
            if "content" in artifact:
                body = None
                files = multipart_file(
                    artifact,
                    opened,
                    lambda: self._client._check(
                        cancel, deadline, request_end=request_end
                    ),
                )
            else:
                body = json_artifact(artifact)
                files = None
            try:
                data, location = self._client._api.create_submission(
                    body=body,
                    files=files,
                    request_end=request_end,
                    cancel=cancel,
                    deadline=deadline,
                )
                snapshot = self._client._validate_snapshot(data)
                if not re.fullmatch(
                    rf"submission-[0-9a-f]{{{_constants.SUBMISSION_ID_HEX_LENGTH}}}",
                    snapshot["id"],
                ):
                    raise ProtocolError("Invalid submission ID in creation receipt")
            except _UploadReadError as exc:
                raise UploadSourceError() from exc.cause
            except (TransportError, PollTimeoutError, RequestTimeoutError):
                raise
            except HttpStatusError as exc:
                if exc.status in _constants.AMBIGUOUS_SUBMISSION_STATUSES:
                    raise AmbiguousSubmissionError() from exc
                raise
            except (ProtocolError, OSError) as exc:
                raise AmbiguousSubmissionError() from exc
        # A validated receipt completes a direct create. Assessments still have
        # work to do and must carry this snapshot if their budget has expired.
        if deadline is not None:
            self._client._check(cancel, deadline, snapshot)
        return SubmissionHandle(self._client, snapshot["id"], snapshot, location)

    def get(self, id: str) -> SubmissionHandle:
        return SubmissionHandle(self._client, id)


@dataclass(frozen=True)
class SubmissionHandle:
    """Reusable gateway ID with the creation receipt in ``accepted_snapshot``.

    Handles bound with ``submissions.get`` have no receipt. Live reads use the gateway.
    """

    _client: ScintxClient = field(repr=False, compare=False)
    id: str
    accepted_snapshot: Submission | None = field(default=None, compare=False)
    location: str | None = field(default=None, compare=False)
    _receipt: Submission | None = field(init=False, repr=False, compare=False)

    def __post_init__(self):
        if (
            not isinstance(self.id, str)
            or not self.id.strip()
            or self.id in (".", "..")
        ):
            raise ValueError("Submission ID is required")
        # Public snapshots are mutable, including their nested evidence.
        object.__setattr__(self, "_receipt", snapshot_copy(self.accepted_snapshot))

    def _checked_snapshot(self, value: Any) -> Submission:
        if not isinstance(value, dict) or value.get("id") != self.id:
            raise ProtocolError("Gateway returned a different or missing submission ID")
        if not isinstance(value.get("status"), str) or not value["status"]:
            raise ProtocolError("Gateway returned an invalid submission status")
        return self._client._validate_snapshot(value)

    def _read_snapshot(
        self, id: str, *, request_end: float | None = None, **options
    ) -> Submission:
        if request_end is None:
            request_end = _deadline_after(self._client.timeout)
        with _retain_submission(self.id, None):
            snapshot = self._checked_snapshot(
                self._client._api.get_submission(id, request_end=request_end, **options)
            )
        self._client._check(
            options.get("cancel"),
            options.get("deadline"),
            snapshot,
            request_end=request_end,
        )
        return snapshot

    def fetch(
        self,
        *,
        on_complete: CompletionHandler | None = None,
        cancel: Event | None = None,
    ) -> Submission:
        """Read once and synchronously notify for a terminal snapshot."""
        _validate_completion_handler(on_complete)
        request_end = _deadline_after(self._client.timeout)
        with _retain_submission(self.id, snapshot_copy(self._receipt)):
            snapshot = self._read_snapshot(
                self.id, cancel=cancel, request_end=request_end
            )
        _notify_completion(snapshot, on_complete)
        return snapshot

    def wait_for_completion(
        self,
        *,
        on_complete: CompletionHandler | None = None,
        deadline_seconds: float = _constants.DEFAULT_DEADLINE_SECONDS,
        poll_seconds: float = _constants.DEFAULT_POLL_INTERVAL_SECONDS,
        cancel: Event | None = None,
    ) -> Submission:
        """Poll the submission resource and notify once on completed, partial or failed."""
        _validate_completion_handler(on_complete)
        deadline = poll_deadline(deadline_seconds, poll_seconds)
        return self._wait_until(deadline, poll_seconds, cancel, on_complete)

    def _wait_until(self, deadline, poll_seconds, cancel, on_complete):
        snapshot = (
            self._checked_snapshot(snapshot_copy(self._receipt))
            if self._receipt is not None
            else self._read_snapshot(self.id, cancel=cancel, deadline=deadline)
        )
        snapshot = poll_submission(
            self._client,
            snapshot,
            self._read_snapshot,
            min(poll_seconds, _constants.MAX_POLL_INTERVAL_SECONDS),
            cancel,
            deadline,
        )
        _notify_completion(snapshot, on_complete)
        return snapshot

    def fetch_aggregate_report(self, *, cancel: Event | None = None) -> AggregateReport:
        """Read stored provider selection and runs. A pending report raises HttpStatusError (409)."""
        request_end = _deadline_after(self._client.timeout)
        with _retain_submission(self.id, snapshot_copy(self._receipt)):
            data = self._client._api.get_aggregate_report(
                self.id, cancel=cancel, request_end=request_end
            )
            report = AggregateReport._from_wire(data, self.id)
            self._client._check(cancel, None, request_end=request_end)
            return report

    def fetch_policy_report(self, *, cancel: Event | None = None) -> PolicyReport:
        """Read the gateway policy report for this submission.

        Raises ``PolicyReportPendingError`` before the submission is terminal.
        A terminal snapshot carries the same report as ``policy_report``.
        """
        request_end = _deadline_after(self._client.timeout)
        with _retain_submission(self.id, snapshot_copy(self._receipt)):
            return self._read_policy_report(
                self._receipt, cancel=cancel, request_end=request_end
            )

    def _read_policy_report(
        self,
        snapshot: Submission | None,
        *,
        request_end: float | None = None,
        **options,
    ) -> PolicyReport:
        if request_end is None:
            request_end = _deadline_after(self._client.timeout)
        try:
            data = self._client._api.get_policy_report(
                self.id, request_end=request_end, **options
            )
        except HttpStatusError as exc:
            if exc.status == _constants.POLICY_PENDING_STATUS:
                raise PolicyReportPendingError(
                    self.id,
                    _retry_delay(
                        exc.retry_after, _constants.DEFAULT_PENDING_RETRY_SECONDS
                    ),
                ) from exc
            raise
        report = PolicyReport._from_wire(data, self.id)
        cancel, deadline = options.get("cancel"), options.get("deadline")
        self._client._check(cancel, deadline, request_end=request_end)
        if snapshot is not None:
            validate_fetched_policy(snapshot, report)
            self._client._check(cancel, deadline, request_end=request_end)
        return report
