# Copyright (c) 2026 Contributors to the Eclipse Foundation
# SPDX-License-Identifier: EPL-2.0
from collections import Counter

import httpx
import pytest
from client_test_support import client_for, fixture
from replay_conformance import replay_case

from scintx import (
    ContentMetadata,
    EvaluationStatus,
    EvidenceStatus,
    PolicyReport,
    PolicyVerdict,
    RuleEvidenceType,
    Severity,
    Submission,
)

MANIFEST = fixture("manifest.json")
TERMINAL_CASES = [c for c in MANIFEST["cases"] if c.get("terminal")]
# Violations, annotations, cited findings and cited provider runs in each case.
EXPECTED_RULES = {
    "01-readme-lodash": (["known-malware"], ["needs-review"], 2, 0),
    "02-clean-package": ([], [], 0, 0),
    "09-digest-sha256": ([], [], 0, 0),
    "11-content-upload": ([], [], 0, 0),
    "44-ossi4-pypi-dot": ([], [], 0, 0),
    "50-oss-401-partial": (["provider-run-incomplete"], [], 0, 1),
    "63-both-500-failed": (["provider-run-incomplete"], [], 0, 2),
}


@pytest.mark.parametrize("case", MANIFEST["cases"], ids=lambda c: c["name"])
def test_replay_shared_gateway_manifest(case):
    replay_case(case, fixture)


@pytest.mark.parametrize("case", TERMINAL_CASES, ids=lambda c: c["name"])
def test_policy_report_matches_manifest_and_cites_snapshot_evidence(case):
    terminal = Submission.parse(fixture(case["terminal"]))
    client, calls = client_for(httpx.Response(200, json=fixture(case["policyReport"])))
    report = client.submissions.get(terminal.id).fetch_policy_report()
    assert isinstance(report, PolicyReport)
    assert report.policy_verdict == case["expectedPolicyVerdict"]
    assert report.evidence_status == case["expectedEvidenceStatus"]
    assert isinstance(report.policy_verdict, PolicyVerdict)
    assert isinstance(report.evidence_status, EvidenceStatus)
    assert report.evaluation_status is EvaluationStatus.COMPLETED
    assert calls == [f"GET /v1/submissions/{terminal.id}/policy-report"]
    assert report == terminal.policy_report and report.policy == terminal["policy"]
    observed = {(f.check.provider, f.finding.id) for f in terminal.findings()}
    runs = {r["providerRunId"] for r in terminal["reports"]}
    violations, annotations, findings, provider_runs = EXPECTED_RULES[case["name"]]
    assert [rule.id for rule in report.violations] == violations
    assert [rule.id for rule in report.annotations] == annotations
    for rule_id in ("known-malware", "needs-review", "provider-run-incomplete"):
        assert report.has_violation(rule_id) == (rule_id in violations)
        assert report.has_annotation(rule_id) == (rule_id in annotations)
    cited = Counter()
    for rule in (*report.violations, *report.annotations):
        for match in rule.matches:
            for ref in match.evidence:
                cited[ref.type] += 1
                if ref.type is RuleEvidenceType.FINDING:
                    assert (ref.provider, ref.finding_id) in observed
                elif ref.type is RuleEvidenceType.PROVIDER_RUN:
                    assert ref.provider_run_id in runs and ref.status
    # An unrecognized evidence type would skip the checks above.
    assert cited == Counter(
        {
            RuleEvidenceType.FINDING: findings,
            RuleEvidenceType.PROVIDER_RUN: provider_runs,
        }
    )


def test_input_details_represent_the_artifact_returned_by_the_gateway():
    purl = Submission.parse(fixture("cases/44-ossi4-pypi-dot.terminal.json")).artifact
    assert purl.submitted_purl == "pkg:pypi/ruamel.yaml@0.16.0"
    assert purl.purl == "pkg:pypi/ruamel-yaml@0.16.0"
    assert purl.digest is None

    digest = Submission.parse(fixture("cases/09-digest-sha256.terminal.json")).artifact
    assert digest.digest == {"algorithm": "sha256", "value": "a" * 64}
    assert digest.content_meta is None

    upload = Submission.parse(fixture("cases/11-content-upload.terminal.json")).artifact
    assert isinstance(upload.content_meta, ContentMetadata)
    assert upload.content_meta.size_bytes == 16
    assert upload.content_meta.filename == "hello.txt"
    assert upload.content_meta.media_type == "text/plain"
    assert upload.content_meta.sha256 == upload["contentMeta"]["sha256"]
    assert len(upload.content_meta.sha256) == 64


def test_parity_helpers_for_reports_snapshots_and_assessments():
    from datetime import datetime

    from scintx import (
        PolicyRef,
        Submission,
        TriggeredRule,
    )

    snapshot = Submission.parse(fixture("cases/01-readme-lodash.terminal.json"))
    assert snapshot.has_finding_at_least(Severity.CRITICAL)
    assert snapshot.has_finding_at_least("medium")
    assert (
        isinstance(snapshot.accepted_at, datetime)
        and snapshot.accepted_at.tzinfo is not None
    )
    assert isinstance(snapshot.completed_at, datetime)

    report = PolicyReport.parse(
        fixture("cases/01-readme-lodash.policy-report.json"), snapshot.id
    )
    assert report.id and report.aggregate_report_id and report.artifact
    assert (
        isinstance(report.policy, PolicyRef)
        and report.policy.id
        and report.policy.version
    )
    assert report.has_violation("known-malware") and not report.has_violation("x")
    assert report.has_annotation("needs-review") and not report.has_annotation("x")
    assert all(isinstance(rule, TriggeredRule) for rule in report.annotations)
    assert report.violations[0].description and report.violations[0].matches
    match = report.violations[0].matches[0]
    assert match.artifact == snapshot["artifact"] and match.dependency_path == ()
