# Copyright (c) 2026 Contributors to the Eclipse Foundation
# SPDX-License-Identifier: EPL-2.0
"""Exercise the installed client against the gateway with recorded provider responses."""

import base64
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.request import urlopen

from scintx import HttpStatusError, ScintxClient

FIXTURES = Path(__file__).parent / "fixtures" / "m2"


def fixture(name):
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


def counts():
    mock = os.getenv("SCINTX_REFERENCE_MOCK_URL")
    if not mock:
        return None
    with urlopen(mock + "/counts", timeout=5) as response:
        return json.load(response)


def check_calls(before, expected):
    if before is None:
        return
    after = counts()
    for provider, quantity in expected.items():
        assert after[provider] - before[provider] == quantity
    assert after["unmatched"] == before["unmatched"]


def check_case(client, case):
    wire = case["input"]
    artifact = wire.get("artifact")
    if case["httpStatus"] != 202:
        try:
            client.submissions.create(artifact)
        except HttpStatusError as exc:
            assert exc.status == case["httpStatus"]
        else:
            raise AssertionError("expected a gateway validation error")
        return None

    if artifact is None:
        with TemporaryDirectory() as directory:
            path = Path(directory) / "upload.bin"
            path.write_bytes(base64.b64decode(wire["contentBase64"]))
            job = client.submissions.create(
                {
                    "content": path,
                    "filename": wire["filename"],
                    "media_type": wire["mediaType"],
                }
            )
    else:
        job = client.submissions.create(artifact)
    assert job.accepted_snapshot.id == job.id
    records = []
    result = job.wait_for_completion(
        on_complete=records.append, deadline_seconds=60, poll_seconds=0.1
    )
    assert records == [result] and result is records[0]
    assert result.id == job.id
    assert client.submissions.get(job.id).fetch() == result
    expected = fixture(case["terminal"])
    assert result["status"] == case["status"] == expected["status"]
    assert result["artifact"] == expected["artifact"]
    reports = {r["provider"]: r for r in result["reports"]}
    assert set(reports) == {"osv", "ossindex"}
    assert len(result["reports"]) == len(expected["reports"])
    for reference in expected["reports"]:
        report = reports[reference["provider"]]
        for key in ("capabilities", "adapterVersion", "providerVerdict"):
            assert report.get(key) == reference.get(key)
        assert job.id in report["providerRunId"]

    aggregate = job.fetch_aggregate_report()
    assert aggregate == result.aggregate_report
    assert aggregate.submission_id == job.id
    policy = job.fetch_policy_report()
    assert policy.submission_id == job.id
    assert policy.aggregate_report_id == aggregate.id
    assert policy == result.policy_report
    assert (
        policy.policy_verdict
        == result["policyVerdict"]
        == case["expectedPolicyVerdict"]
    )
    assert (
        policy.evidence_status
        == result["evidenceStatus"]
        == case["expectedEvidenceStatus"]
    )
    print(
        "observation",
        json.dumps(
            {
                "case": case["name"],
                "id": result.id,
                "status": result.status,
                "policyVerdict": policy.policy_verdict,
                "evidenceStatus": policy.evidence_status,
                "aggregateReportId": aggregate.id,
                "providerReportCount": len(aggregate.provider_reports),
            }
        ),
    )
    return job.id


def main():
    with ScintxClient(
        os.environ["SCINTX_BASE_URL"],
        token=os.getenv("SCINTX_TOKEN"),
        allow_insecure_http=os.getenv("SCINTX_ALLOW_INSECURE_HTTP") == "true",
    ) as client:
        assert client.health()["status"] == "ok"
        assert client.ready()["status"] == "ready"
        for scenario in fixture("manifest.json")["cases"]:
            before = counts()
            submission_id = check_case(client, scenario)
            check_calls(before, scenario["providerCalls"])
            print(
                scenario["name"],
                scenario["httpStatus"],
                scenario.get("status", "rejected"),
                *([submission_id] if submission_id else []),
            )

        clean = fixture("sdk-behavior.json")["artifact"]
        first = client.submissions.create(clean)
        duplicate = client.submissions.create(clean)
        assert first.id != duplicate.id
        for job in (first, duplicate):
            assert job.wait_for_completion(deadline_seconds=60).status == "completed"
        print("duplicate-create completed")


if __name__ == "__main__":
    main()
