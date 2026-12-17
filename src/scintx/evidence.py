# Copyright (c) 2026 Contributors to the Eclipse Foundation
# SPDX-License-Identifier: EPL-2.0
"""Attribute evaluated evidence without changing the raw provider findings."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from typing import Any

from ._wire_model import member
from .artifact import Artifact
from .reports import CapabilityStatus, CheckError, CheckStatus, ProviderReport


class Severity(StrEnum):
    """Ordered finding severity. ``unknown`` and unfamiliar values never compare as low."""

    INFO = "info"
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"
    UNKNOWN = "unknown"


_SEVERITY = {"info": 0, "low": 1, "medium": 2, "high": 3, "critical": 4}


def severity_at_least(severity: str, threshold: str) -> bool:
    """Known severities only. An unknown or unfamiliar value is never "at least" anything."""
    return (
        severity in _SEVERITY
        and threshold in _SEVERITY
        and _SEVERITY[severity] >= _SEVERITY[threshold]
    )


class Finding(dict[str, Any]):
    @property
    def id(self) -> str:
        return self["id"]

    @property
    def type(self) -> str:
        return self["type"]

    @property
    def severity(self) -> Severity | str:
        return member(Severity, self["severity"])

    @property
    def has_known_severity(self) -> bool:
        return self.severity in _SEVERITY

    def severity_at_least(self, severity: str) -> bool:
        """Unranked severities and thresholds never match."""
        return severity_at_least(self.severity, severity)

    @property
    def title(self) -> str:
        return self["title"]

    @property
    def description(self) -> str | None:
        return self.get("description")

    @property
    def artifact(self) -> Artifact | None:
        return Artifact(self["artifact"]) if "artifact" in self else None

    @property
    def identifiers(self) -> tuple[str, ...]:
        return tuple(self.get("identifiers", ()))

    @property
    def metadata(self) -> dict[str, Any] | None:
        return self.get("metadata")


@dataclass(frozen=True)
class AttributedCheck:
    provider: str
    provider_run_id: str
    capability: str
    capability_status: CapabilityStatus | str
    name: str
    status: CheckStatus | str
    findings: tuple[Finding, ...]
    error: CheckError | None

    @property
    def is_evaluated(self) -> bool:
        return self.status == "evaluated"


@dataclass(frozen=True)
class AttributedFinding:
    check: AttributedCheck
    finding: Finding


def _checks(reports: tuple[ProviderReport, ...]) -> tuple[AttributedCheck, ...]:
    return tuple(
        AttributedCheck(
            report.provider,
            report.provider_run_id,
            capability,
            coverage.status,
            name,
            check.status,
            check.findings,
            check.error,
        )
        for report in reports
        for capability, coverage in report.capabilities.items()
        for name, check in coverage.checks.items()
    )


def _findings(checks: tuple[AttributedCheck, ...]) -> tuple[AttributedFinding, ...]:
    return tuple(
        AttributedFinding(check, finding)
        for check in checks
        if check.is_evaluated
        for finding in check.findings
    )


def _has_complete_coverage(report: ProviderReport) -> bool:
    capabilities = report["capabilities"]
    return bool(capabilities) and all(
        cap["status"] == "completed"
        and cap["checks"]
        and all(check["status"] == "evaluated" for check in cap["checks"].values())
        for cap in capabilities.values()
    )


def _highest_severity(findings: tuple[AttributedFinding, ...]) -> Severity | None:
    known = [
        item.finding["severity"]
        for item in findings
        if item.finding["severity"] in _SEVERITY
    ]
    return Severity(max(known, key=_SEVERITY.__getitem__)) if known else None
