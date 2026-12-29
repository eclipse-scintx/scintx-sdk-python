# Copyright (c) 2026 Contributors to the Eclipse Foundation
# SPDX-License-Identifier: EPL-2.0
import json
from contextlib import contextmanager
from functools import partial
from inspect import signature
from threading import Event
from urllib.parse import quote

import httpx
import pytest
from client_test_support import (
    ART,
    BEHAVIOR,
    CREATE,
    POLICY,
    SID,
    SUBMISSION,
    TERMINAL,
    fixture,
    record,
    response_gateway,
)

from scintx import (
    AmbiguousSubmissionError,
    CancelledError,
    HttpStatusError,
    PollTimeoutError,
    RequestTimeoutError,
    ScintxClient,
    TransportError,
    submissions,
)

RECEIPT_ID = "submission-" + "a" * 32


def snapshot(status, id="submission-demo"):
    record = {
        "schemaVersion": "1",
        "id": id,
        "status": status,
        "acceptedAt": "2026-11-30T10:00:00Z",
        "artifact": {"purl": "pkg:npm/lodash@4.17.20"},
        "reports": [],
        "futureField": "kept",
    }
    reasons = {
        "completed": "all_providers_completed",
        "partial": "partial_provider_failure",
        "failed": "all_providers_failed",
    }
    if status in reasons:
        record.update(reason=reasons[status], completedAt="2026-11-30T10:00:01Z")
    if status == "failed":
        record["error"] = "submission execution failed"
    return record


@contextmanager
def gateway(*responses):
    scripted = iter(responses)
    calls = []

    def send(request):
        calls.append((request.method, request.url.path))
        item = next(scripted)
        if isinstance(item, Exception):
            raise item
        if callable(item):
            item = item()
        if isinstance(item, httpx.Response):
            return item
        return httpx.Response(202 if request.method == "POST" else 200, json=item)

    with httpx.Client(transport=httpx.MockTransport(send)) as http:
        with ScintxClient("http://gateway", http_client=http, max_retries=0) as client:
            yield client, calls


def test_polling_resume(behavior_client):
    scenario = BEHAVIOR["polling-resume"]
    receipt = fixture(scenario["receipt"])
    creator, sent = behavior_client(lambda _: httpx.Response(202, json=receipt))
    with creator:
        saved_id = creator.submissions.create(BEHAVIOR["artifact"]).id
    assert sent == [CREATE] * scenario["createCount"]
    assert saved_id == receipt["id"]

    missing = fixture("cases/policy-report-not-found.problem.json")
    responses = iter(
        [
            httpx.Response(200, json={**receipt, "status": "running"}),
            httpx.Response(200, json=TERMINAL),
            httpx.Response(200, json=fixture(BEHAVIOR["policyReport"])),
            httpx.Response(missing["status"], json=missing),
        ]
    )
    resumed, calls = behavior_client(lambda _: next(responses))
    seen = []
    with resumed:
        job = resumed.submissions.get(saved_id)
        assert not calls
        result = job.wait_for_completion(poll_seconds=0.001, on_complete=seen.append)
        assert seen == [result] and seen[0] is result
        assert result.status == scenario["expectedStatus"]
        report = job.fetch_policy_report()
        assert report == result.policy_report
        assert report.policy_verdict == scenario["expectedVerdict"]
        assert calls == ["GET " + SUBMISSION, "GET " + SUBMISSION, POLICY]

        unknown = "submission-" + "b" * 32
        with pytest.raises(HttpStatusError) as error:
            resumed.submissions.get(unknown).wait_for_completion(
                on_complete=seen.append
            )
        assert error.value.status == missing["status"]
        assert error.value.problem == missing
        assert error.value.submission_id == unknown
        assert error.value.submission is None
        cancelled = Event()
        cancelled.set()
        with pytest.raises(CancelledError) as cancelled_error:
            resumed.submissions.get(unknown).wait_for_completion(
                cancel=cancelled, on_complete=seen.append
            )
        assert cancelled_error.value.submission_id == unknown
        assert cancelled_error.value.submission is None
        assert seen == [result]
        assert calls[3:] == ["GET /v1/submissions/" + unknown]


def test_resumed_deadline(monkeypatch):
    now = 100.0
    monkeypatch.setattr("scintx._gateway_http.time.monotonic", lambda: now)
    calls = []
    seen = []

    def delayed(request):
        nonlocal now
        calls.append(request.method + " " + request.url.path)
        assert request.extensions["timeout"]["read"] == pytest.approx(0.1)
        now += 0.5
        return httpx.Response(200, json=TERMINAL)

    with httpx.Client(transport=httpx.MockTransport(delayed)) as http:
        client = ScintxClient(
            "https://gateway", http_client=http, timeout=2, max_retries=0
        )
        job = client.submissions.get(TERMINAL["id"])
        with pytest.raises(PollTimeoutError) as error:
            job.wait_for_completion(deadline_seconds=0.1, on_complete=seen.append)
        assert error.value.submission_id == TERMINAL["id"]
        assert error.value.submission is None
        assert seen == []
        assert calls == ["GET " + SUBMISSION]


def test_invalid_polling_bounds():
    seen = []
    with gateway() as (client, calls):
        job = client.submissions.get("submission-" + "1" * 32)
        for operation in (
            job.wait_for_completion,
            client.assessments.run,
            client.assessments.evaluate,
        ):
            parameters = signature(operation).parameters
            assert parameters["deadline_seconds"].default == 30
            assert parameters["poll_seconds"].default == 0.15
        for deadline, poll in ((0, 0.001), (0.1, 0), (True, 0.1), (1, True)):
            with pytest.raises(ValueError):
                job.wait_for_completion(
                    deadline_seconds=deadline,
                    poll_seconds=poll,
                    on_complete=seen.append,
                )
        assert calls == []
        assert seen == []


def test_receipt_isolation():
    receipt = fixture("cases/02-clean-package.receipt.json")
    terminal = fixture("cases/02-clean-package.terminal.json")
    with response_gateway(
        httpx.Response(202, json=receipt),
        httpx.Response(500),
        httpx.Response(200, json=terminal),
    ) as (client, requests):
        job = client.submissions.create(BEHAVIOR["artifact"])
        for key in ("status", "reason", "completedAt"):
            job.accepted_snapshot[key] = terminal[key]
        job.accepted_snapshot["artifact"]["purl"] = "changed"
        with pytest.raises(HttpStatusError) as error:
            job.wait_for_completion(poll_seconds=0.001, on_complete=pytest.fail)
        assert error.value.submission == receipt
        error.value.submission["id"] = "changed"
        seen = []
        result = job.wait_for_completion(poll_seconds=0.001, on_complete=seen.append)
        assert result == terminal and seen == [terminal]
        assert [r.method for r in requests] == ["POST", "GET", "GET"]
        assert all(r.url.path.endswith(job.id) for r in requests[1:])

    with response_gateway(httpx.Response(202, json=terminal)) as (client, requests):
        job = client.submissions.create(BEHAVIOR["artifact"])
        job.accepted_snapshot["status"] = "failed"
        job.wait_for_completion()["reports"].clear()
        assert job.wait_for_completion() == terminal
        assert [r.method for r in requests] == ["POST"]


def test_terminal_deadline(monkeypatch):
    now = 100.0
    monkeypatch.setattr("scintx._gateway_http.time.monotonic", lambda: now)
    with gateway(TERMINAL) as (client, calls):
        validate = client._validate_snapshot

        def finish_at_deadline(value):
            nonlocal now
            snapshot = validate(value)
            now += 1
            return snapshot

        monkeypatch.setattr(client, "_validate_snapshot", finish_at_deadline)
        job = client.submissions.get(TERMINAL["id"])
        seen = []
        with pytest.raises(PollTimeoutError) as caught:
            job.wait_for_completion(deadline_seconds=1, on_complete=seen.append)
        assert caught.value.submission_id == job.id
        assert caught.value.submission == TERMINAL
        assert seen == []
        assert calls == [("GET", SUBMISSION)]


def test_timeout_precedence(monkeypatch):
    now = 100.0
    cancel = Event()
    monkeypatch.setattr("scintx._gateway_http.time.monotonic", lambda: now)

    def delayed(prepare):
        def wrapper(*args, **kwargs):
            nonlocal now
            result = prepare(*args, **kwargs)
            now += 3
            if interrupt:
                cancel.set()
            return result

        return wrapper

    monkeypatch.setattr(
        submissions, "json_artifact", delayed(submissions.json_artifact)
    )
    monkeypatch.setattr(
        submissions, "multipart_file", delayed(submissions.multipart_file)
    )
    monkeypatch.setattr("scintx._generated_operations.quote", delayed(quote))
    for request, workflow, expected in (
        (1, 2, RequestTimeoutError),
        (2, 1, PollTimeoutError),
        (1, 1, PollTimeoutError),
        (1, 2, CancelledError),
    ):
        interrupt = expected is CancelledError
        with httpx.Client(transport=httpx.MockTransport(pytest.fail)) as http:
            client = ScintxClient("https://gateway", timeout=request, http_client=http)
            for artifact in (ART, {"content": b"artifact"}):
                cancel.clear()
                with pytest.raises(expected) as error:
                    client.assessments.run(
                        artifact,
                        deadline_seconds=workflow,
                        cancel=cancel,
                        on_complete=pytest.fail,
                    )
                assert error.value.submission_id is None
                assert error.value.submission is None
            cancel.clear()
            with pytest.raises(expected) as error:
                client.submissions.get(SID).wait_for_completion(
                    deadline_seconds=workflow, cancel=cancel, on_complete=pytest.fail
                )
            assert error.value.submission_id == SID
            assert error.value.submission is None

    monkeypatch.undo()
    for failure, expected in (
        (httpx.ConnectTimeout("connect"), CancelledError),
        (httpx.ReadTimeout("lost receipt"), AmbiguousSubmissionError),
    ):
        cancel.clear()

        def interrupted(cause=failure):
            cancel.set()
            raise cause

        with gateway(interrupted) as (client, calls):
            with pytest.raises(expected) as error:
                client.assessments.run(ART, cancel=cancel, on_complete=pytest.fail)
            assert error.value.__cause__ is failure
            assert calls == [("POST", "/v1/submissions")]


@pytest.mark.parametrize(
    "artifact", [ART, {"digest": {"algorithm": "sha256", "value": "1" * 64}}]
)
def test_create_wait_one_post_embedded_evidence(artifact):
    calls = []

    def respond(req):
        calls.append(req)
        assert (
            req.headers["Authorization"] == "Bearer demo"
            and "idempotency-key" not in req.headers
        )
        if req.method == "POST":
            assert json.loads(req.content) == {"artifact": artifact}
            return httpx.Response(
                202, json=record(), headers={"Location": "/v1/submissions/" + SID}
            )
        return httpx.Response(
            200, json={**record("partial"), "reports": [], "future": 3}
        )

    with httpx.Client(transport=httpx.MockTransport(respond)) as http:
        with ScintxClient(
            "http://gateway/proxy",
            token="demo",
            allow_insecure_http=True,
            http_client=http,
        ) as client:
            seen = []
            handle = client.submissions.create(artifact)
            assert handle.location == "/v1/submissions/" + SID
            result = handle.wait_for_completion(
                poll_seconds=0.001, on_complete=seen.append
            )
            assert result is seen[0] and result["future"] == 3
            assert (
                client.assessments.run(
                    artifact, poll_seconds=0.001, on_complete=seen.append
                )
                == result
            )
        assert not http.is_closed
    assert [r.url.path for r in calls] == [
        "/proxy/v1/submissions",
        "/proxy/v1/submissions/" + SID,
    ] * 2


@pytest.mark.parametrize("status", ["completed", "partial", "failed"])
def test_bound_wait_and_fetch_share_the_terminal_callback(status):
    record = snapshot(status)
    record["reports"] = [
        {
            "schemaVersion": "1",
            "id": "report-r1",
            "providerRunId": "r1",
            "provider": "osv",
            "adapterVersion": "1",
            "providerVerdict": None,
            "capabilities": {"custom": {"status": "completed", "checks": {}}},
        }
    ]
    seen = []
    with gateway(snapshot("accepted"), snapshot("running"), record, record) as (
        client,
        calls,
    ):
        handle = client.submissions.get(record["id"])
        assert not calls
        waited = handle.wait_for_completion(poll_seconds=0.001, on_complete=seen.append)
        fetched = handle.fetch(on_complete=seen.append)
    assert seen == [record, record]
    assert seen[0] is waited and seen[1] is fetched
    assert calls == [("GET", "/v1/submissions/submission-demo")] * 4


def test_create_receipt_is_the_initial_observation(monkeypatch):
    with gateway(
        snapshot("accepted", RECEIPT_ID), snapshot("completed", RECEIPT_ID)
    ) as (client, calls):
        handle = client.submissions.create({"purl": "pkg:npm/lodash@4.17.20"})
        sleeps = []
        monkeypatch.setattr(
            client, "_wait", lambda *args: sleeps.append((args[0], len(calls)))
        )
        seen = []
        assert handle.wait_for_completion(on_complete=seen.append) is seen[0]
        assert sleeps == [(0.15, 1)]
        assert calls == [
            ("POST", "/v1/submissions"),
            ("GET", "/v1/submissions/" + RECEIPT_ID),
        ]


@pytest.mark.parametrize("status", ["accepted", "running", "deferred", "future"])
def test_fetch_returns_nonterminal_or_unknown_state_without_notification(status):
    with gateway(snapshot(status)) as (client, calls):
        result = client.submissions.get("submission-demo").fetch(
            on_complete=pytest.fail
        )
    assert result["status"] == status
    assert len(calls) == 1


@pytest.mark.parametrize("status", ["deferred", "future"])
def test_completion_wait_rejects_unknown_states(status):
    with gateway(snapshot(status)) as (client, calls):
        with pytest.raises(ValueError, match="Unknown submission state"):
            client.submissions.get("submission-demo").wait_for_completion(
                on_complete=pytest.fail
            )
    assert len(calls) == 1


@pytest.mark.parametrize("method", ["fetch", "wait_for_completion"])
def test_callback_errors_propagate_unchanged(method):
    failure = PollTimeoutError(None)
    seen = []

    def raises(snapshot):
        seen.append(snapshot)
        raise failure

    with gateway(snapshot("completed")) as (client, calls):
        with pytest.raises(PollTimeoutError) as caught:
            getattr(client.submissions.get("submission-demo"), method)(
                on_complete=raises
            )
    assert caught.value is failure
    assert len(calls) == len(seen) == 1


@pytest.mark.parametrize("method", ["fetch", "wait_for_completion"])
@pytest.mark.parametrize(
    ("response", "error"),
    [
        (snapshot("completed", id="other-job"), ValueError),
        (httpx.ConnectError("offline"), TransportError),
        (httpx.Response(401, json={"title": "unauthorized"}), HttpStatusError),
    ],
)
def test_failed_read_never_dispatches(response, error, method):
    with gateway(response) as (client, calls):
        with pytest.raises(error):
            getattr(client.submissions.get("submission-demo"), method)(
                on_complete=pytest.fail
            )
    assert calls == [("GET", "/v1/submissions/submission-demo")]


def test_wait_validates_id_at_every_poll():
    with gateway(snapshot("running"), snapshot("completed", id="other-job")) as (
        client,
        calls,
    ):
        with pytest.raises(ValueError, match="submission ID"):
            client.submissions.get("submission-demo").wait_for_completion(
                poll_seconds=0.001, on_complete=pytest.fail
            )
    assert calls == [("GET", "/v1/submissions/submission-demo")] * 2


@pytest.mark.parametrize("method", ["fetch", "wait_for_completion"])
def test_cancellation_during_read_does_not_dispatch(method):
    cancel = Event()

    def finish():
        cancel.set()
        return snapshot("completed")

    with gateway(finish) as (client, calls):
        with pytest.raises(CancelledError):
            getattr(client.submissions.get("submission-demo"), method)(
                cancel=cancel, on_complete=pytest.fail
            )
    assert len(calls) == 1


def test_wait_deadline_returns_latest_running_snapshot_without_dispatch(monkeypatch):
    now = 100.0
    sleeps = []

    def sleep(seconds):
        nonlocal now
        sleeps.append(seconds)
        now += seconds / 2 if len(sleeps) == 1 else seconds

    monkeypatch.setattr("scintx._gateway_http.time.monotonic", lambda: now)
    monkeypatch.setattr("scintx._gateway_http.time.sleep", sleep)
    with gateway(snapshot("running")) as (client, calls):
        with pytest.raises(PollTimeoutError) as caught:
            client.submissions.get("submission-demo").wait_for_completion(
                deadline_seconds=0.02, on_complete=pytest.fail
            )
    assert caught.value.submission == snapshot("running")
    assert len(calls) == 1
    assert len(sleeps) == 2


def test_poll_interval_grows_to_the_cap_within_one_deadline(recorded_waits):
    intervals = [0.15, 0.21, 0.294, 0.4116, 0.57624, 0.806736]
    intervals += [1.1294304, 1.58120256, 2, 2]
    timeouts = []

    def running(request):
        timeouts.append(request.extensions["timeout"]["read"])
        finished = len(timeouts) == len(intervals) + 1
        return httpx.Response(
            200, json=snapshot("completed" if finished else "running")
        )

    with httpx.Client(transport=httpx.MockTransport(running)) as http:
        # The request timeout is longer, so each read shows the deadline it got.
        client = ScintxClient("http://gateway", http_client=http, timeout=60)
        job = client.submissions.get("submission-demo")
        assert job.wait_for_completion(deadline_seconds=12).status == "completed"
        assert recorded_waits == pytest.approx(intervals)
        assert timeouts == pytest.approx(
            [12 - sum(intervals[:reads]) for reads in range(len(intervals) + 1)]
        )

        timeouts.clear()
        recorded_waits.clear()
        job.wait_for_completion(deadline_seconds=60, poll_seconds=5)
        assert recorded_waits == pytest.approx([2] * len(intervals))


def test_cancellation_reaches_later_reads():
    cancel = Event()
    calls = []

    def respond(request):
        calls.append(request.method)
        if len(calls) == 1:
            return httpx.Response(200, json=snapshot("running"))
        cancel.set()
        return httpx.Response(503)

    with httpx.Client(transport=httpx.MockTransport(respond)) as http:
        client = ScintxClient("http://gateway", http_client=http)
        # Skip the interval and retry waits. Only the reads matter here.
        client._wait = lambda *args, **kwargs: None
        with pytest.raises(CancelledError) as caught:
            client.submissions.get("submission-demo").wait_for_completion(cancel=cancel)
    assert caught.value.submission == snapshot("running")
    # A read that missed the cancellation would retry the 503.
    assert calls == ["GET", "GET"]


def test_cancelled_create_exposes_delivered_receipt_without_callback():
    cancel = Event()
    receipt = snapshot("accepted", RECEIPT_ID)

    def delivered():
        cancel.set()
        return receipt

    with gateway(delivered) as (client, calls):
        with pytest.raises(CancelledError) as caught:
            client.assessments.run(
                {"purl": "pkg:npm/lodash@4.17.20"},
                cancel=cancel,
                on_complete=pytest.fail,
            )
    assert caught.value.submission == receipt
    assert caught.value.submission_id == receipt["id"]
    assert len(calls) == 1


def test_bound_id_survives_cancellation_before_first_read():
    cancel = Event()
    cancel.set()
    with gateway() as (client, calls):
        with pytest.raises(CancelledError) as caught:
            client.submissions.get("submission-demo").wait_for_completion(cancel=cancel)
    assert caught.value.submission_id == "submission-demo"
    assert caught.value.submission is None and not calls


def test_non_callable_handlers_fail_before_any_request():
    with gateway() as (client, calls):
        job = client.submissions.get("submission-demo")
        for handler in (False, "notify", {}):
            for operation in (
                job.fetch,
                job.wait_for_completion,
                partial(client.assessments.run, ART),
                partial(client.assessments.evaluate, ART),
            ):
                with pytest.raises(TypeError, match="synchronous callable"):
                    operation(on_complete=handler)
        assert not calls


def test_async_handlers_are_rejected():
    async def handler(snapshot):
        pass

    with gateway(snapshot("completed")) as (client, calls):
        job = client.submissions.get("submission-demo")
        with pytest.raises(TypeError, match="synchronous"):
            job.fetch(on_complete=handler)
        assert not calls
        with pytest.raises(TypeError, match="awaitable"):
            job.wait_for_completion(on_complete=lambda s: handler(s))
        assert len(calls) == 1
