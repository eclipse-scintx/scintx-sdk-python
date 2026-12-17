# Copyright (c) 2026 Contributors to the Eclipse Foundation
# SPDX-License-Identifier: EPL-2.0
"""The gateway's stored policy report for one terminal submission.

The gateway reports a verdict and its supporting evidence. At the integration
baseline, restarts and exhausted attempts may change which rules run. Each
registry maps the verdict, evidence status and rule IDs to its own procedure.
"""

from __future__ import annotations

from enum import StrEnum
from typing import Any

from ._policy_validation import validate_policy
from ._wire_model import member, snapshot_copy
from .artifact import Artifact


class PolicyVerdict(StrEnum):
    SATISFIED = "satisfied"
    VIOLATED = "violated"
    UNDETERMINED = "undetermined"


class EvidenceStatus(StrEnum):
    """How much provider evidence the evaluation had.

    ``unavailable`` means no check was evaluated, so the verdict does not rest
    on scan results.
    """

    COMPLETE = "complete"
    PARTIAL = "partial"
    UNAVAILABLE = "unavailable"


class EvaluationStatus(StrEnum):
    COMPLETED = "completed"
    FAILED = "failed"


class RuleEvidenceType(StrEnum):
    FINDING = "finding"
    PROVIDER_RUN = "providerRun"
    PROVIDER = "provider"


class PolicyRef(dict[str, Any]):
    """The policy ID and version pinned on the submission."""

    @property
    def id(self) -> str:
        return self["id"]

    @property
    def version(self) -> str:
        return self["version"]


class RuleEvidence(dict[str, Any]):
    """One provider finding, run or provider that a rule match cites."""

    @property
    def type(self) -> RuleEvidenceType | str:
        return member(RuleEvidenceType, self["type"])

    @property
    def provider(self) -> str:
        return self["provider"]

    @property
    def capability(self) -> str | None:
        return self.get("capability")

    @property
    def check(self) -> str | None:
        return self.get("check")

    @property
    def provider_run_id(self) -> str | None:
        return self.get("providerRunId")

    @property
    def provider_report_id(self) -> str | None:
        return self.get("providerReportId")

    @property
    def finding_id(self) -> str | None:
        return self.get("findingId")

    @property
    def status(self) -> str | None:
        """The cited capability status, for provider-run evidence."""
        return self.get("status")

    @property
    def error_code(self) -> str | None:
        return self.get("errorCode")


class RuleMatch(dict[str, Any]):
    @property
    def artifact(self) -> Artifact:
        return Artifact(self["artifact"])

    @property
    def dependency_path(self) -> tuple[str, ...]:
        return tuple(self.get("dependencyPath", ()))

    @property
    def evidence(self) -> tuple[RuleEvidence, ...]:
        return tuple(RuleEvidence(e) for e in self["evidence"])


class TriggeredRule(dict[str, Any]):
    """A violation or annotation rule from the policy, with what triggered it."""

    @property
    def id(self) -> str:
        """The rule ID from the policy, such as ``known-malware`` or ``needs-review``."""
        return self["id"]

    @property
    def description(self) -> str | None:
        return self.get("description")

    @property
    def matches(self) -> tuple[RuleMatch, ...]:
        return tuple(RuleMatch(m) for m in self["matches"])


class PolicyReport(dict[str, Any]):
    """The complete JSON document, with typed accessors. Unfamiliar values are kept as ``str``."""

    @classmethod
    def parse(cls, value: Any, submission_id: str) -> PolicyReport:
        return snapshot_copy(cls._from_wire(value, submission_id))

    @classmethod
    def _from_wire(cls, value: Any, submission_id: str) -> PolicyReport:
        """Validate a document already owned by the client."""
        validate_policy(value, submission_id)
        return cls(value)

    @property
    def schema_version(self) -> str:
        return self["schemaVersion"]

    @property
    def id(self) -> str:
        return self["id"]

    @property
    def submission_id(self) -> str:
        return self["submissionId"]

    @property
    def aggregate_report_id(self) -> str | None:
        return self.get("aggregateReportId")

    @property
    def policy(self) -> PolicyRef:
        return PolicyRef(self["policy"])

    @property
    def artifact(self) -> Artifact:
        return Artifact(self["artifact"])

    @property
    def evaluation_status(self) -> EvaluationStatus | str:
        return member(EvaluationStatus, self["evaluationStatus"])

    @property
    def evidence_status(self) -> EvidenceStatus | str:
        return member(EvidenceStatus, self["evidenceStatus"])

    @property
    def policy_verdict(self) -> PolicyVerdict | str:
        return member(PolicyVerdict, self["policyVerdict"])

    @property
    def unresolved_rules(self) -> tuple[str, ...]:
        """Violation rules the available evidence could not decide."""
        return tuple(self.get("unresolvedRules", ()))

    @property
    def violations(self) -> tuple[TriggeredRule, ...]:
        return tuple(TriggeredRule(v) for v in self["violations"])

    @property
    def annotations(self) -> tuple[TriggeredRule, ...]:
        return tuple(TriggeredRule(a) for a in self["annotations"])

    def has_violation(self, rule_id: str) -> bool:
        return any(v["id"] == rule_id for v in self["violations"])

    def has_annotation(self, rule_id: str) -> bool:
        return any(a["id"] == rule_id for a in self["annotations"])
