# Copyright (c) 2026 Contributors to the Eclipse Foundation
# SPDX-License-Identifier: EPL-2.0
"""Errors raised by the SCINTX client and its submission workflow."""

from __future__ import annotations

from contextlib import contextmanager
from typing import Any

import httpx

from .submission import Submission


class GatewayError(Exception):
    """Catch gateway failures. Handle request timeouts and caller cancellation separately."""


class HttpStatusError(GatewayError):
    """The gateway returned an unsuccessful HTTP status and optional diagnostics."""

    submission_id: str | None = None
    submission: Submission | None = None

    def __init__(
        self,
        status: int,
        problem: dict[str, Any],
        method: str,
        path: str,
        retry_after: str | None = None,
    ):
        super().__init__(f"SCINTX {method} {path.partition('?')[0]}: HTTP {status}")
        self.status, self.problem, self.method, self.path, self.retry_after = (
            status,
            problem,
            method,
            path,
            retry_after,
        )


class TransportError(GatewayError, httpx.RequestError):
    """The exchange failed. The request records its method and URL for diagnostics."""

    submission_id: str | None = None
    submission: Submission | None = None


class ProtocolError(GatewayError, ValueError):
    """A successful HTTP response cannot be interpreted as the expected resource."""

    submission_id: str | None = None
    submission: Submission | None = None


class RequestTimeoutError(TimeoutError):
    """One request, including its retries, exhausted its budget."""

    def __init__(self, submission: Submission | None = None):
        super().__init__("SCINTX request timeout exceeded")
        self.submission = submission
        self.submission_id = submission.get("id") if submission else None


class UploadSourceError(Exception):
    """The SDK could not open or read the artifact source. See the original cause."""

    def __init__(self):
        super().__init__("Could not read the upload source")


class _UploadReadError(Exception):
    """Carry the source failure across HTTPX, which can clear exception chains."""

    def __init__(self, cause: Exception):
        super().__init__("Upload source read failed")
        self.cause = cause


class AmbiguousSubmissionError(GatewayError):
    """The gateway may have accepted the request. It must not be replayed automatically."""

    def __init__(self):
        super().__init__("Submission may have been accepted without a usable receipt")


class UnsupportedStateError(GatewayError, ValueError):
    def __init__(self, submission):
        super().__init__(f"Unknown submission state: {submission['status']}")
        self.submission = submission
        self.submission_id = submission["id"]


class PollTimeoutError(GatewayError, TimeoutError):
    def __init__(self, submission: Submission | None):
        super().__init__("SCINTX assessment deadline exceeded")
        self.submission = submission
        self.submission_id = submission.get("id") if submission else None


class PolicyReportPendingError(GatewayError):
    """The submission is not terminal yet. Retry after ``retry_after_seconds``."""

    submission: Submission | None = None

    def __init__(self, submission_id: str, retry_after_seconds: float):
        super().__init__(f"Policy report for {submission_id} is not ready")
        self.submission_id = submission_id
        self.retry_after_seconds = retry_after_seconds


class CancelledError(Exception):
    def __init__(self, message="SCINTX call cancelled", submission=None):
        super().__init__(message)
        self.submission = submission
        self.submission_id = submission.get("id") if submission else None


@contextmanager
def _retain_submission(submission_id: str, snapshot: Submission | None):
    """Keep the original exception and the most recent validated observation."""
    try:
        yield
    except (
        HttpStatusError,
        ProtocolError,
        PolicyReportPendingError,
        UnsupportedStateError,
        CancelledError,
        PollTimeoutError,
        RequestTimeoutError,
        TransportError,
    ) as exc:
        exc.submission_id = submission_id
        if getattr(exc, "submission", None) is None:
            exc.submission = snapshot
        raise
