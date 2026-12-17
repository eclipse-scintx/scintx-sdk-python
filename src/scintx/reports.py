# Copyright (c) 2026 Contributors to the Eclipse Foundation
# SPDX-License-Identifier: EPL-2.0
"""Provider coverage, raw check results and aggregate reports."""

from __future__ import annotations

from enum import StrEnum
from typing import TYPE_CHECKING, Any

from ._submission_validation import validate_aggregate
from ._wire_model import member, snapshot_copy
from .artifact import Artifact

if TYPE_CHECKING:
    from .evidence import Finding


class CapabilityStatus(StrEnum):
    COMPLETED = "completed"
    PARTIAL = "partial"
    UNDETERMINED = "undetermined"
    ERRORED = "errored"


class CheckStatus(StrEnum):
    EVALUATED = "evaluated"
    NOT_EVALUATED = "not_evaluated"
    ERRORED = "errored"


class CheckError(dict[str, Any]):
    @property
    def code(self) -> str:
        return self["code"]

    @property
    def message(self) -> str:
        return self["message"]

    @property
    def retryable(self) -> bool:
        return self["retryable"]


class CheckReport(dict[str, Any]):
    @property
    def status(self) -> CheckStatus | str:
        return member(CheckStatus, self["status"])

    @property
    def findings(self) -> tuple[Finding, ...]:
        from .evidence import Finding

        return tuple(Finding(f) for f in self["findings"])

    @property
    def error(self) -> CheckError | None:
        return CheckError(self["error"]) if "error" in self else None

    @property
    def is_evaluated(self) -> bool:
        return self.status == "evaluated"


class CapabilityReport(dict[str, Any]):
    @property
    def status(self) -> CapabilityStatus | str:
        return member(CapabilityStatus, self["status"])

    @property
    def checks(self) -> dict[str, CheckReport]:
        return {name: CheckReport(check) for name, check in self["checks"].items()}


class ProviderReport(dict[str, Any]):
    @property
    def schema_version(self) -> str:
        return self["schemaVersion"]

    @property
    def id(self) -> str:
        return self["id"]

    @property
    def provider(self) -> str:
        return self["provider"]

    @property
    def provider_run_id(self) -> str:
        return self["providerRunId"]

    @property
    def adapter_version(self) -> str:
        return self["adapterVersion"]

    @property
    def provider_verdict(self) -> str | None:
        return self.get("providerVerdict")

    @property
    def response_metadata(self) -> dict[str, Any] | None:
        return self.get("responseMetadata")

    @property
    def raw_evidence_ref(self) -> str | None:
        return self.get("rawEvidenceRef")

    @property
    def capabilities(self) -> dict[str, CapabilityReport]:
        return {
            name: CapabilityReport(capability)
            for name, capability in self["capabilities"].items()
        }


class AggregateReport(dict[str, Any]):
    """The gateway's complete record of provider selection, runs and evidence."""

    @classmethod
    def parse(cls, value: Any, submission_id: str) -> AggregateReport:
        return snapshot_copy(cls._from_wire(value, submission_id))

    @classmethod
    def _from_wire(cls, value: Any, submission_id: str) -> AggregateReport:
        """Validate a document already owned by the client."""
        validate_aggregate(value, submission_id)
        return cls(value)

    @property
    def schema_version(self) -> str:
        return self["schemaVersion"]

    @property
    def id(self) -> str:
        return self["id"]

    @property
    def submission(self) -> dict[str, Any]:
        return self["submission"]

    @property
    def submission_id(self) -> str:
        return self["submission"]["id"]

    @property
    def artifact(self) -> Artifact:
        return Artifact(self["artifact"])

    @property
    def gateway(self) -> dict[str, Any]:
        return self["gateway"]

    @property
    def policy(self) -> dict[str, Any]:
        return self["policy"]

    @property
    def providers(self) -> tuple[dict[str, Any], ...]:
        return tuple(self["providers"])

    @property
    def provider_runs(self) -> tuple[dict[str, Any], ...]:
        return tuple(self["providerRuns"])

    @property
    def provider_reports(self) -> tuple[ProviderReport, ...]:
        return tuple(ProviderReport(report) for report in self["providerReports"])


class ProviderSummary(dict[str, Any]):
    """Provider counts reported by the gateway, including any extension fields."""

    @property
    def selected(self) -> int:
        return self["selected"]

    @property
    def completed(self) -> int:
        return self["completed"]

    @property
    def partial(self) -> int:
        return self["partial"]

    @property
    def undetermined(self) -> int:
        return self["undetermined"]

    @property
    def errored(self) -> int:
        return self["errored"]
