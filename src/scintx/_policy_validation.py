# Copyright (c) 2026 Contributors to the Eclipse Foundation
# SPDX-License-Identifier: EPL-2.0
"""Validate policy reports and their links to the submission."""

from __future__ import annotations

from typing import Any

from . import _generated_models as wire
from ._wire_model import matches


def validate_policy(value: Any, submission_id: str) -> None:
    from .errors import ProtocolError

    if not isinstance(value, dict) or value.get("submissionId") != submission_id:
        raise ProtocolError(
            "Gateway returned a policy report for a different submission"
        )
    if value.get("schemaVersion") != "1":
        raise ProtocolError(
            f"Unsupported policy report schemaVersion: {value.get('schemaVersion')!r}"
        )
    if not matches(value, wire.PolicyReport):
        raise ProtocolError("Invalid gateway policy report fields")


def validate_policy_summary(submission: dict, policy: dict) -> None:
    from .errors import ProtocolError

    if policy["submissionId"] != submission["id"]:
        raise ProtocolError("Policy report belongs to another submission")
    if (
        "aggregateReport" in submission
        and "aggregateReportId" in policy
        and policy["aggregateReportId"] != submission["aggregateReport"]["id"]
    ):
        raise ProtocolError("Policy report references a different aggregate report")
    for field in ("policyVerdict", "evidenceStatus"):
        if field in submission and submission[field] != policy[field]:
            raise ProtocolError(f"Policy report disagrees with {field}")


def _same_json(left: Any, right: Any) -> bool:
    """Compare JSON without treating true as 1 or false as 0."""
    pending = [(left, right)]
    while pending:
        a, b = pending.pop()
        if isinstance(a, dict) and isinstance(b, dict):
            if a.keys() != b.keys():
                return False
            pending.extend((value, b[key]) for key, value in a.items())
        elif isinstance(a, list) and isinstance(b, list):
            if len(a) != len(b):
                return False
            pending.extend(zip(a, b, strict=True))
        elif isinstance(a, bool) != isinstance(b, bool) or a != b:
            return False
    return True


def validate_fetched_policy(submission: dict, policy: dict) -> None:
    from .errors import ProtocolError

    validate_policy_summary(submission, policy)
    if "policyReport" in submission and not _same_json(
        submission["policyReport"], policy
    ):
        raise ProtocolError("Fetched policy report differs from the terminal snapshot")
