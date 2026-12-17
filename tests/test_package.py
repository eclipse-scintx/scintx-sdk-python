# Copyright (c) 2026 Contributors to the Eclipse Foundation
# SPDX-License-Identifier: EPL-2.0
from importlib.util import find_spec
from inspect import signature
from types import ModuleType

import scintx
from scintx import (
    artifact,
    assessments,
    errors,
    evidence,
    options,
    policy,
    reports,
    scintx_client,
    submission,
    submissions,
)


def test_public_exports_exclude_implementation_modules() -> None:
    assert set(options.CallOptions.__annotations__) == {"cancel"}
    for operation in (
        submissions.Submissions.create,
        submissions.SubmissionHandle.fetch,
        submissions.SubmissionHandle.fetch_aggregate_report,
        submissions.SubmissionHandle.fetch_policy_report,
    ):
        assert "deadline" not in signature(operation).parameters
    assert {
        "ScintxClient",
        "SubmissionHandle",
        "RequestTimeoutError",
        "VERSION",
    } <= set(scintx.__all__)
    for name in ("client", "m2", "models", "resources"):
        assert not hasattr(scintx, name)
        assert find_spec(f"scintx.{name}") is None
    for name in scintx.__all__:
        assert not isinstance(getattr(scintx, name), ModuleType)

    assert artifact.Artifact is scintx.Artifact
    assert artifact.ContentMetadata is scintx.ContentMetadata
    assert artifact.Digest is scintx.Digest
    assert assessments.Assessment is scintx.Assessment
    assert assessments.Assessments is scintx.Assessments
    assert not hasattr(scintx_client, "Assessment")
    assert not hasattr(submission, "WaitOptions")
    assert evidence.Finding is scintx.Finding
    assert options.CompletionHandler is scintx.CompletionHandler
    assert policy.PolicyReport is scintx.PolicyReport
    assert scintx_client.ScintxClient is scintx.ScintxClient
    assert submission.Submission is scintx.Submission
    assert submission.SubmissionStatus is scintx.SubmissionStatus
    assert submissions.SubmissionHandle is scintx.SubmissionHandle
    assert submissions.Submissions is scintx.Submissions
    for name in (
        "AggregateReport",
        "ProviderReport",
        "ProviderSummary",
        "CapabilityReport",
        "CheckReport",
        "CheckError",
    ):
        assert getattr(reports, name) is getattr(scintx, name)
    for name in (
        "Submission",
        "SubmissionStatus",
        "ContentMetadata",
        "AggregateReport",
        "CapabilityReport",
        "CheckReport",
        "ProviderSummary",
    ):
        assert not hasattr(evidence, name)
    for name in ("SubmissionHandle", "Submissions", "CallOptions", "CompletionHandler"):
        assert not hasattr(submission, name)


def test_exception_imports_share_class_identity() -> None:
    for name in (
        "AmbiguousSubmissionError",
        "CancelledError",
        "GatewayError",
        "PolicyReportPendingError",
        "PollTimeoutError",
        "ProtocolError",
        "RequestTimeoutError",
        "HttpStatusError",
        "TransportError",
        "UnsupportedStateError",
        "UploadSourceError",
    ):
        error = getattr(scintx, name)
        assert name in scintx.__all__
        assert error is getattr(errors, name)
    assert not hasattr(policy, "PolicyReportPendingError")
