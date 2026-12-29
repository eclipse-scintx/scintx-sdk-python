# Copyright (c) 2026 Contributors to the Eclipse Foundation
# SPDX-License-Identifier: EPL-2.0
import json

import httpx
import pytest
from client_test_support import (
    BEHAVIOR,
    CREATE,
    POLICY,
    SID,
    SUBMISSION,
    TERMINAL,
    fixture,
    record,
)

from scintx import (
    AggregateReport,
    Artifact,
    AttributedCheck,
    AttributedFinding,
    CapabilityReport,
    CheckReport,
    Finding,
    HttpStatusError,
    ProtocolError,
    ProviderReport,
    ScintxClient,
    Severity,
    Submission,
    SubmissionStatus,
    severity_at_least,
)

RANKED = ("info", "low", "medium", "high", "critical")


def test_aggregate_report(behavior_client):
    expected = TERMINAL["aggregateReport"]
    other = {
        **expected,
        "submission": {**expected["submission"], "id": "submission-" + "b" * 32},
    }
    invalid_reports = (
        other,
        {**expected, "id": "  "},
        {k: v for k, v in expected.items() if k != "providerRuns"},
    )
    pending = fixture("cases/policy-report-not-ready.problem.json")
    pending["detail"] = "aggregate report is not ready yet"
    problems = [fixture("cases/policy-report-not-found.problem.json"), pending]
    responses = iter(
        [
            httpx.Response(200, json=expected),
            *(httpx.Response(200, json=invalid) for invalid in invalid_reports),
            *(httpx.Response(p["status"], json=p) for p in problems),
        ]
    )
    client, calls = behavior_client(lambda _: next(responses))
    job = client.submissions.get(TERMINAL["id"])
    assert not calls
    report = job.fetch_aggregate_report()
    assert isinstance(report, AggregateReport)
    assert report == expected == Submission.parse(TERMINAL).aggregate_report
    assert AggregateReport.parse(expected, job.id) == report
    assert report.schema_version == expected["schemaVersion"]
    assert isinstance(report.artifact, Artifact)
    assert report.artifact == expected["artifact"]
    assert report.submission == expected["submission"]
    assert report.policy == expected["policy"]
    assert report.gateway == expected["gateway"]
    assert report.submission_id == job.id
    assert report.id == TERMINAL["policyReport"]["aggregateReportId"]
    assert list(report.providers) == expected["providers"]
    assert list(report.provider_runs) == expected["providerRuns"]
    assert list(report.provider_reports) == expected["providerReports"]
    for invalid in invalid_reports:
        with pytest.raises(ProtocolError):
            job.fetch_aggregate_report()
        with pytest.raises(ProtocolError):
            Submission.parse({**TERMINAL, "aggregateReport": invalid})
    with pytest.raises(ProtocolError):
        Submission.parse({**TERMINAL, "aggregateReport": {**expected, "id": "another"}})
    for problem in problems:
        with pytest.raises(HttpStatusError) as error:
            job.fetch_aggregate_report()
        assert error.value.status == problem["status"]
        assert error.value.problem == problem
    assert calls == ["GET " + SUBMISSION + "/aggregate-report"] * (
        1 + len(invalid_reports) + len(problems)
    )


def test_embedded_policy_mismatch(behavior_client):
    terminal = fixture("cases/02-clean-package.terminal.json")
    for key, other in (
        ("submissionId", "submission-" + "b" * 32),
        ("policyVerdict", "violated"),
        ("evidenceStatus", "unavailable"),
    ):
        policy = {**terminal["policyReport"], key: other}
        with pytest.raises(ProtocolError):
            Submission.parse({**terminal, "policyReport": policy})

    expected = terminal["policyReport"]
    responses = iter(
        [
            httpx.Response(202, json=terminal),
            httpx.Response(200, json={**expected, "policyVerdict": "violated"}),
            httpx.Response(200, json={**expected, "id": "other"}),
            httpx.Response(200, json=expected),
        ]
    )
    client, calls = behavior_client(lambda _: next(responses))
    job = client.submissions.create(BEHAVIOR["artifact"])
    job.accepted_snapshot["policyVerdict"] = "violated"
    job.accepted_snapshot["policyReport"]["id"] = "other"
    for _ in range(2):
        with pytest.raises(ProtocolError) as error:
            job.fetch_policy_report()
        assert error.value.submission_id == terminal["id"]
        assert error.value.submission == terminal
    assert job.fetch_policy_report() == expected
    assert calls == [CREATE, POLICY, POLICY, POLICY]

    for flag, number in ((True, 1), (False, 0)):
        embedded = {**expected, "extension": {"nested": [flag]}}
        receipt = {**terminal, "policyReport": embedded}
        changed = {**expected, "extension": {"nested": [number]}}
        responses = iter(
            [
                httpx.Response(202, json=receipt),
                httpx.Response(200, json=changed),
                httpx.Response(200, json=dict(reversed(embedded.items()))),
            ]
        )
        client, calls = behavior_client(lambda _, queue=responses: next(queue))
        job = client.submissions.create(BEHAVIOR["artifact"])
        with pytest.raises(ProtocolError) as error:
            job.fetch_policy_report()
        assert error.value.submission_id == receipt["id"]
        assert error.value.submission == receipt
        assert job.fetch_policy_report()["extension"]["nested"][0] is flag
        assert calls == [CREATE, POLICY, POLICY]


def test_nested_report_field_types():
    snapshot = fixture(BEHAVIOR["terminal"])
    aggregate = snapshot["aggregateReport"]
    run = aggregate["providerRuns"][0]
    run.update(completedAt=None, reportId=None)
    assert Submission.parse(snapshot).aggregate_report == aggregate
    del run["reportId"]
    with pytest.raises(ProtocolError):
        Submission.parse(snapshot)
    run["reportId"] = None
    run["durationMs"] = True
    with pytest.raises(ProtocolError):
        Submission.parse(snapshot)
    run["durationMs"] = 1
    aggregate["providerReports"][0]["schemaVersion"] = "2"
    with pytest.raises(ProtocolError):
        Submission.parse(snapshot)

    snapshot = fixture("cases/01-readme-lodash.terminal.json")
    report = snapshot["reports"][0]
    check = report["capabilities"]["vulnerabilities"]["checks"]["known-vulnerabilities"]
    for status in ("not_evaluated", "errored", "future", "evaluated"):
        check["status"] = status
        parsed = Submission.parse(snapshot)
        selected = next(
            c
            for c in parsed.checks()
            if c.provider_run_id == report["providerRunId"]
            and c.name == "known-vulnerabilities"
        )
        assert selected.status == status
        assert [finding.id for finding in selected.findings] == ["GHSA-mock-0001"]
        assert ("GHSA-mock-0001" in [f.finding.id for f in parsed.findings()]) == (
            status == "evaluated"
        )
    del report["id"]
    with pytest.raises(ProtocolError):
        Submission.parse(snapshot)


def test_optional_provider_verdict():
    snapshot = fixture(BEHAVIOR["terminal"])
    report = snapshot["reports"][0]
    del report["providerVerdict"]
    parsed = Submission.parse(snapshot)
    assert parsed.reports[0].provider_verdict is None
    assert "providerVerdict" not in parsed["reports"][0]
    for verdict in (None, "custom"):
        report["providerVerdict"] = verdict
        assert Submission.parse(snapshot).reports[0].provider_verdict == verdict
    report["providerVerdict"] = 2
    with pytest.raises(ProtocolError):
        Submission.parse(snapshot)


def test_fetch_returns_attributed_objects_to_the_same_callback_and_preserves_wire_json():
    wire = fixture("cases/01-readme-lodash.terminal.json")
    wire["extension"] = {"future": True}
    # The capture has no interruptions, and None would match a missing accessor.
    wire.update(attempts=3, interruptions=2)
    with httpx.Client(
        transport=httpx.MockTransport(lambda _: httpx.Response(200, json=wire))
    ) as http:
        client = ScintxClient("http://test", http_client=http)
        completed = []
        result = client.submissions.get(wire["id"]).fetch(on_complete=completed.append)
    assert completed[0] is result and isinstance(result, Submission)
    assert result.is_terminal and result.has_complete_coverage()
    assert result.schema_version == wire["schemaVersion"]
    assert result.attempts == 3
    assert result.interruptions == 2
    assert result.error is None
    assert isinstance(result.artifact, Artifact)
    assert result.artifact.purl == wire["artifact"]["purl"]
    assert result.has_evaluated_check("osv", "threats", "malware")
    assert not result.has_evaluated_check("absent", "threats", "malware")
    (report,) = result.reports_for("osv")
    assert isinstance(report, ProviderReport) and report.provider_verdict is None
    assert report.schema_version == report["schemaVersion"]
    assert report.id == report["id"]
    assert report.adapter_version == report["adapterVersion"]
    assert report.response_metadata == report["responseMetadata"]
    assert report.raw_evidence_ref is None
    capability = report.capabilities["threats"]
    assert isinstance(capability, CapabilityReport)
    check = capability.checks["malware"]
    assert isinstance(check, CheckReport)
    assert check.is_evaluated and check.error is None
    finding = next(
        x
        for x in result.findings()
        if x.check.name == "malware" and x.check.provider == "osv"
    )
    assert finding.finding.type == "malware" and finding.finding.severity_at_least(
        "high"
    )
    assert isinstance(finding, AttributedFinding)
    assert isinstance(finding.check, AttributedCheck)
    assert finding.check.status == check.status
    assert finding.check.capability_status == capability.status
    assert finding.check.findings == check.findings
    assert finding.finding.artifact == result.artifact
    assert finding.finding.description == finding.finding["description"]
    assert finding.finding.identifiers == tuple(finding.finding["identifiers"])
    assert finding.finding.metadata == finding.finding["metadata"]
    assert (
        finding.check.provider_run_id == report.provider_run_id
        and finding.check.capability == "threats"
    )
    assert json.loads(json.dumps(result)) == wire
    assert (
        Submission.parse(json.loads(json.dumps(result))).findings() == result.findings()
    )


def test_failed_checks_and_empty_coverage_cannot_be_confused_with_clean_evidence():
    wire = fixture("cases/50-oss-401-partial.terminal.json")
    snapshot = Submission.parse(wire)
    assert snapshot.is_terminal and not snapshot.has_complete_coverage()
    (failed,) = (c for c in snapshot.checks() if c.provider == "ossindex")
    assert failed.error.code == "authentication_failed" and not failed.error.retryable
    assert failed.findings == () and not failed.is_evaluated
    assert not snapshot.has_evaluated_check(
        "ossindex", "vulnerabilities", "known-vulnerabilities"
    )
    for reports in (
        [],
        [{**wire["reports"][0], "capabilities": {}}],
        [
            {
                **wire["reports"][0],
                "capabilities": {"future": {"status": "completed", "checks": {}}},
            }
        ],
    ):
        assert not Submission.parse(
            {
                **wire,
                "status": "completed",
                "reason": "all_providers_completed",
                "reports": reports,
            }
        ).has_complete_coverage()


def test_future_severity_and_duplicate_provider_runs_survive_inspection():
    wire = fixture("cases/01-readme-lodash.terminal.json")
    report = wire["reports"][0]
    report["capabilities"]["threats"]["checks"]["malware"]["findings"][0][
        "severity"
    ] = "future"
    wire["reports"].append({**report, "providerRunId": "another-run"})
    result = Submission.parse(wire)
    assert len(result.reports_for("osv")) == 2
    unknown = next(
        item.finding for item in result.findings() if item.finding.severity == "future"
    )
    assert not unknown.has_known_severity and not unknown.severity_at_least("info")
    known = next(
        item.finding for item in result.findings() if item.finding.has_known_severity
    )
    assert known.severity_at_least("info")
    for threshold in (Severity.UNKNOWN, "unrecognized"):
        assert not unknown.severity_at_least(threshold)
        assert not known.severity_at_least(threshold)
        assert not result.has_finding_at_least(threshold)
        assert not severity_at_least(known.severity, threshold)
    with pytest.raises(ProtocolError):
        Submission.parse({**wire, "reports": [{**report, "schemaVersion": "2"}]})


@pytest.mark.parametrize("severity", [*RANKED, "unknown", "future"])
@pytest.mark.parametrize("threshold", [*RANKED, "unknown", "future"])
def test_severity_order(severity, threshold):
    ranked = severity in RANKED and threshold in RANKED
    expected = ranked and RANKED.index(severity) >= RANKED.index(threshold)
    assert severity_at_least(severity, threshold) is expected
    assert Finding(severity=severity).severity_at_least(threshold) is expected


def test_typed_status_and_severity_keep_unfamiliar_values():
    lodash = Submission.parse(fixture("cases/01-readme-lodash.terminal.json"))
    assert lodash.status is SubmissionStatus.COMPLETED and lodash.status == "completed"
    assert lodash.highest_severity() is Severity.CRITICAL
    severities = {f.finding.severity for f in lodash.findings()}
    assert Severity.CRITICAL in severities and Severity.HIGH in severities
    future = dict(lodash, status="archived")
    assert Submission(future).status == "archived"
    assert severity_at_least("high", "medium") and not severity_at_least(
        "unknown", "info"
    )
    assert not severity_at_least("catastrophic", "info")
    clean = Submission.parse(fixture("cases/02-clean-package.terminal.json"))
    assert clean.highest_severity() is None


def test_check_and_capability_statuses_are_typed_and_keep_unknown_values():
    from scintx import CapabilityStatus, CheckStatus, Submission

    snapshot = Submission.parse(fixture("cases/50-oss-401-partial.terminal.json"))
    statuses = {(c.capability_status, c.status) for c in snapshot.checks()}
    assert all(
        isinstance(cap, CapabilityStatus) and isinstance(st, CheckStatus)
        for cap, st in statuses
    )
    assert any(st == "errored" for _, st in statuses) and any(
        st == CheckStatus.EVALUATED for _, st in statuses
    )
    future = json.loads(json.dumps(snapshot))
    report = future["reports"][0]
    capability = next(iter(report["capabilities"].values()))
    capability["status"] = "quarantined"
    next(iter(capability["checks"].values()))["status"] = "skipped"
    check = Submission(future).checks()[0]
    assert (
        check.capability_status == "quarantined"
        and check.status == "skipped"
        and not check.is_evaluated
    )


def test_invalid_report_prevents_callback():
    broken = {**record("completed"), "reports": [{"provider": "osv"}]}
    with httpx.Client(
        transport=httpx.MockTransport(lambda r: httpx.Response(200, json=broken))
    ) as http:
        with pytest.raises(ProtocolError):
            ScintxClient("http://gateway", http_client=http).submissions.get(SID).fetch(
                on_complete=pytest.fail
            )


@pytest.mark.parametrize(
    "change",
    [{"schemaVersion": "2"}, {"providerVerdict": {}}, {"rawEvidenceRef": False}],
)
def test_version_and_report_fields_must_be_supported(change):
    report = {
        "schemaVersion": "1",
        "id": "report-run",
        "providerRunId": "run",
        "provider": "osv",
        "adapterVersion": "1",
        "providerVerdict": None,
        "capabilities": {},
    }
    baseline = {**record("completed"), "reports": [report]}
    assert ScintxClient._validate_snapshot(baseline).reports[0] == report
    with pytest.raises(ProtocolError):
        ScintxClient._validate_snapshot({**baseline, "reports": [{**report, **change}]})
