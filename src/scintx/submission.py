# Copyright (c) 2026 Contributors to the Eclipse Foundation
# SPDX-License-Identifier: EPL-2.0
"""A single, locally inspectable submission and its lifecycle."""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from typing import Any

from ._submission_validation import validate_submission
from ._wire_model import member, snapshot_copy, timestamp
from .artifact import Artifact
from .evidence import (
    AttributedCheck,
    AttributedFinding,
    Severity,
    _checks,
    _findings,
    _has_complete_coverage,
    _highest_severity,
    severity_at_least,
)
from .policy import EvidenceStatus, PolicyRef, PolicyReport, PolicyVerdict
from .reports import AggregateReport, ProviderReport, ProviderSummary

_TERMINAL_STATES = ("completed", "partial", "failed")


class SubmissionStatus(StrEnum):
    """Lifecycle states on the pinned gateway. Unfamiliar values are returned as ``str``."""

    ACCEPTED = "accepted"
    RUNNING = "running"
    COMPLETED = "completed"
    PARTIAL = "partial"
    FAILED = "failed"

    @property
    def is_terminal(self) -> bool:
        return self in _TERMINAL_STATES


class Submission(dict[str, Any]):
    """An observed submission with the complete, JSON-serializable gateway document."""

    @classmethod
    def parse(cls, value: Any) -> Submission:
        """Validate a saved gateway snapshot with the same rules used for HTTP responses."""
        return snapshot_copy(cls._from_wire(value))

    @classmethod
    def _from_wire(cls, value: Any) -> Submission:
        """Validate a document already owned by the client."""
        validate_submission(value)
        return cls(value)

    @property
    def schema_version(self) -> str:
        return self["schemaVersion"]

    @property
    def id(self) -> str:
        return self["id"]

    @property
    def status(self) -> SubmissionStatus | str:
        return member(SubmissionStatus, self["status"])

    @property
    def is_terminal(self) -> bool:
        return self["status"] in _TERMINAL_STATES

    @property
    def reason(self) -> str | None:
        return self.get("reason")

    @property
    def policy(self) -> PolicyRef | None:
        return PolicyRef(self["policy"]) if "policy" in self else None

    @property
    def provider_summary(self) -> ProviderSummary | None:
        if "providerSummary" in self:
            return ProviderSummary(self["providerSummary"])
        return None

    @property
    def policy_verdict(self) -> PolicyVerdict | str | None:
        if "policyVerdict" in self:
            return member(PolicyVerdict, self["policyVerdict"])
        return None

    @property
    def evidence_status(self) -> EvidenceStatus | str | None:
        if "evidenceStatus" in self:
            return member(EvidenceStatus, self["evidenceStatus"])
        return None

    @property
    def accepted_at(self) -> datetime:
        return timestamp(self["acceptedAt"])

    @property
    def artifact(self) -> Artifact:
        return Artifact(self["artifact"])

    @property
    def attempts(self) -> int | None:
        return self.get("attempts")

    @property
    def interruptions(self) -> int | None:
        return self.get("interruptions")

    @property
    def completed_at(self) -> datetime | None:
        value = self.get("completedAt")
        return timestamp(value) if value else None

    @property
    def reports(self) -> tuple[ProviderReport, ...]:
        return tuple(ProviderReport(report) for report in self.get("reports", ()))

    def reports_for(self, provider: str) -> tuple[ProviderReport, ...]:
        return tuple(report for report in self.reports if report.provider == provider)

    @property
    def aggregate_report(self) -> AggregateReport | None:
        """The stored provider selection and runs when included in the snapshot."""
        value = self.get("aggregateReport")
        return AggregateReport(value) if value is not None else None

    @property
    def policy_report(self) -> PolicyReport | None:
        """The stored policy report a terminal submission embeds, or ``None``."""
        value = self.get("policyReport")
        return PolicyReport(value) if value is not None else None

    @property
    def error(self) -> str | None:
        return self.get("error")

    def checks(self) -> tuple[AttributedCheck, ...]:
        return _checks(self.reports)

    def findings(self) -> tuple[AttributedFinding, ...]:
        """Findings from evaluated checks, retaining attribution even on partial submissions."""
        return _findings(self.checks())

    def has_evaluated_check(self, provider: str, capability: str, name: str) -> bool:
        return any(
            check.is_evaluated and check.capability == capability and check.name == name
            for check in _checks(self.reports_for(provider))
        )

    def has_complete_coverage(self) -> bool:
        """Whether all reported coverage is complete. Required providers are registry-specific."""
        reports = self.reports
        return (
            self.status == "completed"
            and bool(reports)
            and all(_has_complete_coverage(report) for report in reports)
        )

    def has_finding_at_least(self, threshold: str) -> bool:
        """Whether any evaluated finding has a known severity at or above ``threshold``."""
        return any(
            severity_at_least(f.finding["severity"], threshold) for f in self.findings()
        )

    def highest_severity(self) -> Severity | None:
        """The highest known severity among evaluated findings, or ``None``."""
        return _highest_severity(self.findings())
