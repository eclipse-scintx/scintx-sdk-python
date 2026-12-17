# Copyright (c) 2026 Contributors to the Eclipse Foundation
# SPDX-License-Identifier: EPL-2.0
"""Validate submission state and consistency between linked gateway reports."""

from typing import Any

from . import _generated_models as wire
from ._policy_validation import validate_policy_summary
from ._wire_model import matches, timestamp

_REASON_STATUS = {
    "all_providers_completed": "completed",
    "partial_provider_failure": "partial",
    "all_providers_failed": "failed",
    "unsupported_artifact": "failed",
    "no_providers_configured": "failed",
    "execution_timeout": "failed",
    "max_attempts_exceeded": "failed",
    "internal_error": "failed",
}
_TERMINAL_FIELDS = {
    "reason",
    "completedAt",
    "providerSummary",
    "evidenceStatus",
    "policyVerdict",
    "aggregateReport",
    "policyReport",
    "error",
}


def validate_aggregate(value: Any, submission_id: str) -> None:
    from .errors import ProtocolError

    if not matches(value, wire.AggregateReport) or not value["id"].strip():
        raise ProtocolError("Invalid gateway aggregate report")
    if value["submission"]["id"] != submission_id:
        raise ProtocolError("Aggregate report belongs to another submission")


def _validate_terminal(value: dict) -> None:
    from .errors import ProtocolError
    from .submission import _TERMINAL_STATES

    status = value["status"]
    if status in ("accepted", "running") and not _TERMINAL_FIELDS.isdisjoint(value):
        raise ProtocolError("Unexpected terminal fields on an active submission")
    if status not in _TERMINAL_STATES:
        return
    reason = value.get("reason", "")
    if "completedAt" not in value or not reason.strip():
        raise ProtocolError("Missing terminal submission reason or completedAt")
    # Preserve future reasons while rejecting contradictory known states.
    if _REASON_STATUS.get(reason, status) != status:
        raise ProtocolError("Submission reason disagrees with terminal status")
    if status == "failed":
        if not value.get("error", "").strip():
            raise ProtocolError("Missing failed submission error")
    elif "error" in value:
        raise ProtocolError("Unexpected error on a non-failed terminal submission")


def validate_submission(value: Any) -> None:
    from .errors import ProtocolError

    if (
        not matches(value, wire.Submission)
        or not value["status"].strip()
        or not value["id"].strip()
        or value["id"] in (".", "..")
    ):
        raise ProtocolError("Invalid gateway submission fields")
    _validate_terminal(value)
    for field in ("acceptedAt", "completedAt"):
        if field in value:
            try:
                timestamp(value[field])
            except ValueError as exc:
                raise ProtocolError(f"Invalid submission {field}") from exc
    if any(report["schemaVersion"] != "1" for report in value.get("reports", ())):
        raise ProtocolError("Expected provider report schemaVersion '1'")
    if "aggregateReport" in value:
        validate_aggregate(value["aggregateReport"], value["id"])
    if "policyReport" in value:
        validate_policy_summary(value, value["policyReport"])
