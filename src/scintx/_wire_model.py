# Copyright (c) 2026 Contributors to the Eclipse Foundation
# SPDX-License-Identifier: EPL-2.0
"""Check generated JSON types and preserve unfamiliar values."""

import re
from copy import copy
from datetime import datetime
from enum import StrEnum
from functools import cache
from types import UnionType
from typing import NotRequired, get_args, get_origin, get_type_hints, is_typeddict

from . import _generated_models as wire
from .artifact import _valid_artifact

_NONEMPTY_FIELDS = {
    wire.ProviderReport: ("id", "provider", "providerRunId", "adapterVersion"),
    wire.CapabilityReport: ("status",),
    wire.CheckReport: ("status",),
    wire.Finding: ("id", "title", "type", "severity"),
    wire.AdapterError: ("code", "message"),
    wire.SubmissionPolicy: ("id", "version"),
    wire.PolicyReport: ("id",),
    wire.PolicyTriggeredRule: ("id",),
    wire.AggregateReportPolicy: ("id", "version"),
}

_MINIMUMS = {
    wire.Submission: {"attempts": 0, "interruptions": 0},
    wire.SubmissionProviderSummary: {
        "selected": 0,
        "completed": 0,
        "partial": 0,
        "undetermined": 0,
        "errored": 0,
    },
    wire.AggregateReportPolicy: {"evaluationDeadlineMs": 1},
    wire.AggregateReportProviderRunsInner: {"durationMs": 0},
    wire.ArtifactContentMeta: {"sizeBytes": 1},
}


def snapshot_copy(value):
    """Copy a JSON observation without a recursive call per extension level."""
    if value is None:
        return None
    # Preserve the top-level SDK model and detach all nested JSON containers.
    result = copy(value)
    copies = {id(value): result}
    pending = [result]
    while pending:
        current = pending.pop()
        items = current.items() if isinstance(current, dict) else enumerate(current)
        for key, child in items:
            if isinstance(child, (dict, list)):
                if id(child) not in copies:
                    copies[id(child)] = child.copy()
                    pending.append(copies[id(child)])
                current[key] = copies[id(child)]
    return result


@cache
def _fields(model: type):
    # Resolve forward references before checking NotRequired on deferred annotations.
    fields = []
    for name, hint in get_type_hints(model, include_extras=True).items():
        optional = get_origin(hint) is NotRequired
        fields.append((name, get_args(hint)[0] if optional else hint, optional))
    return tuple(fields)


def _matches_record(value: dict, model: type) -> bool:
    version = wire.SCHEMA_VERSIONS.get(model)
    if version is not None and value.get("schemaVersion") != version:
        return False
    for name, hint, optional in _fields(model):
        if name not in value:
            if not optional:
                return False
        elif not matches(value[name], hint):
            return False
    if model is wire.Artifact:
        return _valid_artifact(value)
    if model is wire.AggregateReportPolicy and not value["capabilities"]:
        return False
    if (
        model is wire.PolicyReport
        and "aggregateReportId" in value
        and not value["aggregateReportId"].strip()
    ):
        return False
    if model in _MINIMUMS and any(
        name in value and value[name] < minimum
        for name, minimum in _MINIMUMS[model].items()
    ):
        return False
    return all(value[name].strip() for name in _NONEMPTY_FIELDS.get(model, ()))


def matches(value: object, model: type) -> bool:
    if is_typeddict(model):
        return isinstance(value, dict) and _matches_record(value, model)

    origin = get_origin(model)
    if origin is UnionType:
        return any(matches(value, hint) for hint in get_args(model))
    if origin is list:
        item = get_args(model)[0]
        return isinstance(value, list) and all(matches(x, item) for x in value)
    if origin is dict:
        item = get_args(model)[1]
        return isinstance(value, dict) and all(matches(x, item) for x in value.values())
    if model is int:
        # A JSON boolean is never an integer.
        return type(value) is int
    return isinstance(value, model)


def member(enum: type[StrEnum], value: str):
    try:
        return enum(value)
    except ValueError:
        return value


_GATEWAY_TIMESTAMP = re.compile(
    r"[0-9]{4}-[0-9]{2}-[0-9]{2}[Tt][0-9]{2}:[0-9]{2}:[0-9]{2}"
    r"(?:\.[0-9]{1,9})?(?:[Zz]|[+-](?:(?:0[0-9]|1[0-7]):[0-5][0-9]|18:00))"
)


def timestamp(value: str) -> datetime:
    if not _GATEWAY_TIMESTAMP.fullmatch(value):
        raise ValueError("Expected a gateway timestamp with a UTC offset")
    return datetime.fromisoformat(value.upper())
