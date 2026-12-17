# Copyright (c) 2026 Contributors to the Eclipse Foundation
# SPDX-License-Identifier: EPL-2.0

from threading import Event

import httpx
import pytest
from client_test_support import (
    BEHAVIOR,
    CREATE,
    POLICY,
    SUBMISSION,
    TERMINAL,
    client_for,
    fixture,
    response_gateway,
)

from scintx import (
    CancelledError,
    HttpStatusError,
    PolicyVerdict,
    PollTimeoutError,
    ProtocolError,
    RequestTimeoutError,
    TransportError,
    submissions,
)


def test_assessment_policy_conflict(behavior_client):
    policy = fixture(BEHAVIOR["policyReport"])
    responses = iter(
        [
            httpx.Response(202, json=TERMINAL),
            httpx.Response(200, json={**policy, "policyVerdict": "violated"}),
            httpx.Response(202, json=TERMINAL),
            httpx.Response(200, json=dict(reversed(policy.items()))),
        ]
    )
    client, calls = behavior_client(lambda _: next(responses))
    with pytest.raises(ProtocolError) as error:
        client.assessments.evaluate(BEHAVIOR["artifact"], on_complete=pytest.fail)
    assert error.value.submission_id == TERMINAL["id"]
    assert error.value.submission == TERMINAL
    assert client.assessments.evaluate(BEHAVIOR["artifact"]).policy_report == policy
    assert calls == [CREATE, POLICY] * 2


def test_assessment_policy_deadline(behavior_client):
    scenario = BEHAVIOR["assessment-policy-deadline"]

    def respond(request):
        if request.method == "POST":
            return httpx.Response(202, json=TERMINAL)
        budget = request.extensions["timeout"]["read"] * 1000
        assert 0 < budget <= scenario["deadlineMs"]
        if budget < scenario["policyDelayMs"]:
            raise httpx.ReadTimeout(
                "Policy response exceeded read budget", request=request
            )
        return httpx.Response(200, json=fixture(BEHAVIOR["policyReport"]))

    client, calls = behavior_client(respond)
    with pytest.raises(PollTimeoutError) as error:
        client.assessments.evaluate(
            BEHAVIOR["artifact"],
            deadline_seconds=scenario["deadlineMs"] / 1000,
            on_complete=pytest.fail,
        )
    assert error.value.submission == TERMINAL
    assert error.value.submission_id == TERMINAL["id"]
    assert isinstance(error.value.__cause__, httpx.ReadTimeout)
    assert calls == [CREATE, POLICY]


def test_assessment_policy_failure(behavior_client):
    scenario = BEHAVIOR["assessment-policy-failure"]

    def respond(request):
        if request.method == "POST":
            return httpx.Response(202, json=TERMINAL)
        return httpx.Response(scenario["status"], json={"title": "policy_failed"})

    client, calls = behavior_client(respond)
    notified = []
    with pytest.raises(HttpStatusError) as error:
        client.assessments.evaluate(BEHAVIOR["artifact"], on_complete=notified.append)
    assert error.value.status == scenario["status"]
    assert error.value.submission == TERMINAL
    assert error.value.submission_id == TERMINAL["id"]
    assert calls == [CREATE, POLICY]
    assert len(notified) == scenario["callbackCount"]


def test_validated_receipt_finishes_the_request(behavior_client, monkeypatch):
    now = 100.0
    monkeypatch.setattr("scintx._gateway_http.time.monotonic", lambda: now)
    client, calls = behavior_client(lambda _: httpx.Response(202, json=TERMINAL))
    validate = client._validate_snapshot
    request_end = now + client.timeout

    def finish_at_request_timeout(value):
        nonlocal now
        snapshot = validate(value)
        now = request_end
        return snapshot

    monkeypatch.setattr(client, "_validate_snapshot", finish_at_request_timeout)
    seen = []
    result = client.assessments.run(
        BEHAVIOR["artifact"],
        deadline_seconds=client.timeout + 10,
        on_complete=seen.append,
    )
    assert result == TERMINAL
    assert seen == [TERMINAL]
    assert calls == [CREATE]


def test_assessment_receipt_preserved(behavior_client):
    receipt = fixture(BEHAVIOR["polling-resume"]["receipt"])
    running = {**receipt, "status": "running"}
    for operation in ("run", "evaluate"):
        for failure, error in (
            (httpx.Response(500, json={"title": "failed"}), HttpStatusError),
            (httpx.Response(200, content=b"{"), ProtocolError),
            (httpx.ReadError("lost"), TransportError),
        ):
            responses = iter(
                [
                    httpx.Response(202, json=receipt),
                    httpx.Response(200, json=running),
                    failure,
                ]
            )

            def send(_, queue=responses):
                response = next(queue)
                if isinstance(response, Exception):
                    raise response
                return response

            client, calls = behavior_client(send)
            with pytest.raises(error) as caught:
                getattr(client.assessments, operation)(
                    BEHAVIOR["artifact"], poll_seconds=0.001, on_complete=pytest.fail
                )
            assert caught.value.submission_id == receipt["id"]
            assert caught.value.submission == running
            if isinstance(failure, Exception):
                assert caught.value.__cause__ is failure
            elif failure.status_code == 500:
                assert caught.value.status == 500
            assert calls == [CREATE, "GET " + SUBMISSION, "GET " + SUBMISSION]


def test_assessment_summary_conflict():
    receipt = fixture("cases/02-clean-package.receipt.json")
    terminal = fixture("cases/02-clean-package.terminal.json")
    del terminal["policyReport"]
    report = fixture("cases/02-clean-package.policy-report.json")
    for conflict in (
        {"policyVerdict": "violated"},
        {"evidenceStatus": "unavailable"},
        {"aggregateReportId": "different"},
    ):
        with response_gateway(
            httpx.Response(202, json=receipt),
            httpx.Response(200, json=terminal),
            httpx.Response(200, json={**report, **conflict}),
        ) as (client, requests):
            with pytest.raises(ProtocolError) as error:
                client.assessments.evaluate(
                    BEHAVIOR["artifact"], poll_seconds=0.001, on_complete=pytest.fail
                )
            assert error.value.submission_id == receipt["id"]
            assert error.value.submission == terminal
            assert [r.method for r in requests] == ["POST", "GET", "GET"]
    with response_gateway(
        httpx.Response(202, json=terminal),
        httpx.Response(200, json=report),
    ) as (client, _):
        assert client.assessments.evaluate(BEHAVIOR["artifact"]).policy_report == report


@pytest.mark.parametrize(
    ("timeout", "workflow", "failure"),
    [
        (2, 1, CancelledError),
        (2, 1, PollTimeoutError),
        (1, 1, PollTimeoutError),
        (1, 2, RequestTimeoutError),
    ],
)
def test_policy_validation_can_exhaust_the_workflow(
    timeout, workflow, failure, monkeypatch
):
    now = 100.0
    cancel = Event()
    seen = []
    validate = submissions.validate_fetched_policy

    def finish_validation(submission, report):
        nonlocal now
        validate(submission, report)
        if failure is CancelledError:
            cancel.set()
        else:
            now += 2

    monkeypatch.setattr("scintx._gateway_http.time.monotonic", lambda: now)
    monkeypatch.setattr(submissions, "validate_fetched_policy", finish_validation)
    with response_gateway(
        httpx.Response(202, json=TERMINAL),
        httpx.Response(200, json=fixture(BEHAVIOR["policyReport"])),
    ) as (client, requests):
        client.timeout = timeout
        with pytest.raises(failure) as caught:
            client.assessments.evaluate(
                BEHAVIOR["artifact"],
                deadline_seconds=workflow,
                cancel=cancel,
                on_complete=seen.append,
            )
        assert caught.value.submission_id == TERMINAL["id"]
        assert caught.value.submission == TERMINAL
        assert seen == []
        assert [r.method for r in requests] == ["POST", "GET"]


def test_evaluate_notifies_with_the_full_assessment_and_preserves_unknown_verdicts():
    terminal = fixture("cases/02-clean-package.terminal.json")
    report = dict(
        fixture("cases/02-clean-package.policy-report.json"),
        policyVerdict="waived",
        evidenceStatus="sparse",
        extra=1,
    )
    terminal.update(
        policyReport=report, policyVerdict="waived", evidenceStatus="sparse"
    )
    client, calls = client_for(
        httpx.Response(
            202,
            json=terminal,
            headers={"Location": "/v1/submissions/" + terminal["id"]},
        ),
        httpx.Response(200, json=report),
    )
    notified = []

    def on_complete(assessment):
        assert calls[-1] == f"GET /v1/submissions/{terminal['id']}/policy-report"
        notified.append(assessment)

    result = client.assessments.evaluate(
        {"purl": "pkg:npm/left-pad@1.3.0"}, on_complete=on_complete
    )
    assert len(notified) == 1 and notified[0] is result
    assert result.submission.status == "completed"
    assert (
        result.verdict == "waived" and result.policy_report.evidence_status == "sparse"
    )
    assert result.policy_report["extra"] == 1
    assert calls == [
        "POST /v1/submissions",
        f"GET /v1/submissions/{terminal['id']}/policy-report",
    ]


def test_assessment_exposes_its_verdict():
    terminal = fixture("cases/02-clean-package.terminal.json")
    client, _ = client_for(
        httpx.Response(
            202,
            json=terminal,
            headers={"Location": "/v1/submissions/" + terminal["id"]},
        ),
        httpx.Response(200, json=fixture("cases/02-clean-package.policy-report.json")),
    )
    assessment = client.assessments.evaluate({"purl": "pkg:npm/left-pad@1.3.0"})
    assert assessment.verdict is PolicyVerdict.SATISFIED
