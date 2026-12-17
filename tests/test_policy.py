# Copyright (c) 2026 Contributors to the Eclipse Foundation
# SPDX-License-Identifier: EPL-2.0
import httpx
import pytest
from client_test_support import BEHAVIOR, POLICY, TERMINAL, client_for, fixture

from scintx import (
    Artifact,
    EvidenceStatus,
    HttpStatusError,
    PolicyReport,
    PolicyReportPendingError,
    PolicyVerdict,
    ProtocolError,
    RuleEvidenceType,
)


def problem(status, title, **headers):
    return httpx.Response(
        status, json={"title": title, "status": status}, headers=headers
    )


def test_pending_policy_retry_default(behavior_client):
    scenario = BEHAVIOR["pending-policy-retry-default"]
    client, calls = behavior_client(
        lambda _: httpx.Response(scenario["status"], json={"title": "report_not_ready"})
    )
    with pytest.raises(PolicyReportPendingError) as error:
        client.submissions.get(TERMINAL["id"]).fetch_policy_report()
    assert error.value.retry_after_seconds * 1000 == scenario["retryAfterMs"]
    assert calls == [POLICY]


def test_policy_report_not_ready():
    sid = "submission-0123456789abcdef0123456789abcdef"
    problem_document = fixture("cases/policy-report-not-ready.problem.json")
    client, calls = client_for(
        httpx.Response(problem_document["status"], json=problem_document)
    )
    with pytest.raises(PolicyReportPendingError) as pending:
        client.submissions.get(sid).fetch_policy_report()
    assert pending.value.retry_after_seconds == 1 and pending.value.submission_id == sid
    assert pending.value.__cause__.problem["title"] == "report_not_ready"
    assert calls == [f"GET /v1/submissions/{sid}/policy-report"]
    client, _ = client_for(
        httpx.Response(
            problem_document["status"],
            json=problem_document,
            headers={"Retry-After": "3"},
        )
    )
    with pytest.raises(PolicyReportPendingError) as pending:
        client.submissions.get(sid).fetch_policy_report()
    assert pending.value.retry_after_seconds == 3


def test_policy_report_not_found():
    sid = "submission-0123456789abcdef0123456789abcdef"
    problem_document = fixture("cases/policy-report-not-found.problem.json")
    client, _ = client_for(
        httpx.Response(problem_document["status"], json=problem_document)
    )
    with pytest.raises(HttpStatusError) as missing:
        client.submissions.get(sid).fetch_policy_report()
    assert not isinstance(missing.value, PolicyReportPendingError)
    assert missing.value.status == 404 and missing.value.problem["title"] == "not_found"
    client, _ = client_for(
        httpx.Response(200, json=fixture("cases/02-clean-package.policy-report.json"))
    )
    with pytest.raises(ProtocolError):
        client.submissions.get(sid).fetch_policy_report()


def test_clean_result_is_distinct_from_missing_evidence():
    def report(name):
        raw = fixture(f"cases/{name}.policy-report.json")
        return PolicyReport.parse(raw, raw["submissionId"])

    clean = report("02-clean-package")
    assert clean.policy_verdict is PolicyVerdict.SATISFIED
    assert clean.evidence_status is EvidenceStatus.COMPLETE
    assert not clean.unresolved_rules and not clean.violations
    for missing in ("09-digest-sha256", "11-content-upload"):
        unscanned = report(missing)
        assert unscanned.policy_verdict is PolicyVerdict.UNDETERMINED
        assert unscanned.evidence_status is EvidenceStatus.UNAVAILABLE
        assert unscanned.unresolved_rules
    failed = report("63-both-500-failed")
    assert failed.policy_verdict is PolicyVerdict.VIOLATED
    assert failed.evidence_status is EvidenceStatus.UNAVAILABLE
    assert failed.has_violation("provider-run-incomplete") and failed.unresolved_rules


def test_policy_evidence_status_matches_the_other_sdks():
    raw = fixture("cases/50-oss-401-partial.policy-report.json")
    report = PolicyReport.parse(raw, raw["submissionId"])
    assert report.schema_version == raw["schemaVersion"]
    assert isinstance(report.artifact, Artifact)
    assert isinstance(report.violations[0].matches[0].artifact, Artifact)
    evidence = [e for v in report.violations for m in v.matches for e in m.evidence]
    assert evidence and all(e.status == e.get("status") for e in evidence)
    assert all(
        e.type is RuleEvidenceType.PROVIDER_RUN and e.error_code for e in evidence
    )
    assert evidence[0].capability is None and evidence[0].finding_id is None
