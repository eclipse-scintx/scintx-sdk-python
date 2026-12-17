# Copyright (c) 2026 Contributors to the Eclipse Foundation
# SPDX-License-Identifier: EPL-2.0
"""Synchronous Python client for the Eclipse SCINTX gateway."""

from ._gateway_http import VERSION
from .artifact import (
    Artifact,
    ArtifactInput,
    ContentArtifact,
    ContentMetadata,
    Digest,
    DigestArtifact,
    PurlArtifact,
)
from .assessments import Assessment, Assessments
from .errors import (
    AmbiguousSubmissionError,
    CancelledError,
    GatewayError,
    HttpStatusError,
    PolicyReportPendingError,
    PollTimeoutError,
    ProtocolError,
    RequestTimeoutError,
    TransportError,
    UnsupportedStateError,
    UploadSourceError,
)
from .evidence import (
    AttributedCheck,
    AttributedFinding,
    Finding,
    Severity,
    severity_at_least,
)
from .options import CompletionHandler
from .policy import (
    EvaluationStatus,
    EvidenceStatus,
    PolicyRef,
    PolicyReport,
    PolicyVerdict,
    RuleEvidence,
    RuleEvidenceType,
    RuleMatch,
    TriggeredRule,
)
from .reports import (
    AggregateReport,
    CapabilityReport,
    CapabilityStatus,
    CheckError,
    CheckReport,
    CheckStatus,
    ProviderReport,
    ProviderSummary,
)
from .scintx_client import ScintxClient
from .submission import Submission, SubmissionStatus
from .submissions import SubmissionHandle, Submissions

__version__ = VERSION
__all__ = [
    "VERSION",
    "AggregateReport",
    "AmbiguousSubmissionError",
    "Artifact",
    "ArtifactInput",
    "Assessment",
    "Assessments",
    "AttributedCheck",
    "AttributedFinding",
    "CancelledError",
    "CapabilityReport",
    "CapabilityStatus",
    "CheckError",
    "CheckReport",
    "CheckStatus",
    "CompletionHandler",
    "ContentArtifact",
    "ContentMetadata",
    "Digest",
    "DigestArtifact",
    "EvaluationStatus",
    "EvidenceStatus",
    "Finding",
    "GatewayError",
    "HttpStatusError",
    "PolicyRef",
    "PolicyReport",
    "PolicyReportPendingError",
    "PolicyVerdict",
    "PollTimeoutError",
    "ProtocolError",
    "ProviderReport",
    "ProviderSummary",
    "PurlArtifact",
    "RequestTimeoutError",
    "RuleEvidence",
    "RuleEvidenceType",
    "RuleMatch",
    "ScintxClient",
    "Severity",
    "Submission",
    "SubmissionHandle",
    "SubmissionStatus",
    "Submissions",
    "TransportError",
    "TriggeredRule",
    "UnsupportedStateError",
    "UploadSourceError",
    "severity_at_least",
]
