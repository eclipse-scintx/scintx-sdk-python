# Copyright (c) 2026 Contributors to the Eclipse Foundation
# SPDX-License-Identifier: EPL-2.0
import json
from threading import Event

import httpx
import pytest
from client_test_support import (
    ART,
    BEHAVIOR,
    CREATE,
    PURL,
    SID,
    SUBMISSION,
    TERMINAL,
    client_for,
    fixture,
    record,
    response_gateway,
)

from scintx import (
    AggregateReport,
    AmbiguousSubmissionError,
    CancelledError,
    HttpStatusError,
    PolicyReport,
    ProtocolError,
    ScintxClient,
    Submission,
    TransportError,
)


def invalid_snapshots():
    completed = fixture("cases/02-clean-package.terminal.json")
    partial = fixture("cases/50-oss-401-partial.terminal.json")
    failed = fixture("cases/63-both-500-failed.terminal.json")
    for terminal in (completed, partial, failed):
        for field in ("completedAt", "reason"):
            yield {k: v for k, v in terminal.items() if k != field}
        yield {**terminal, "reason": ""}
    yield {**completed, "reason": "partial_provider_failure"}
    yield {**partial, "reason": "all_providers_failed"}
    yield {**failed, "reason": "all_providers_completed"}
    yield {k: v for k, v in failed.items() if k != "error"}
    yield {**failed, "error": ""}
    yield {**completed, "error": "unexpected"}
    yield {**partial, "error": "unexpected"}

    for field in ("id", "title", "type", "severity"):
        snapshot = fixture("cases/01-readme-lodash.terminal.json")
        checks = snapshot["reports"][0]["capabilities"]["threats"]["checks"]
        checks["malware"]["findings"][0][field] = ""
        yield snapshot
    for field in ("code", "message"):
        snapshot = fixture("cases/50-oss-401-partial.terminal.json")
        checks = snapshot["reports"][1]["capabilities"]["vulnerabilities"]["checks"]
        checks["known-vulnerabilities"]["error"][field] = ""
        yield snapshot
    for field in ("id", "provider", "providerRunId", "adapterVersion"):
        snapshot = fixture("cases/02-clean-package.terminal.json")
        snapshot["reports"][0][field] = ""
        yield snapshot
    completed["reports"][0]["capabilities"]["threats"]["status"] = ""
    yield completed
    capability = partial["reports"][0]["capabilities"]["threats"]
    capability["checks"]["malware"]["status"] = ""
    yield partial


def test_receipt_id_format():
    receipt = fixture("cases/02-clean-package.receipt.json")
    for identifier in (
        "submission-demo",
        "submission-" + "A" * 32,
        "submission-" + "g" * 32,
        "submission-" + "a" * 31,
        "submission-" + "a" * 33,
        "a" * 32,
    ):
        with response_gateway(
            httpx.Response(202, json={**receipt, "id": identifier})
        ) as (
            client,
            requests,
        ):
            with pytest.raises(AmbiguousSubmissionError) as error:
                client.assessments.run(BEHAVIOR["artifact"], on_complete=pytest.fail)
            assert isinstance(error.value.__cause__, ProtocolError)
            assert [r.method for r in requests] == ["POST"]

    saved = {**receipt, "id": "submission-demo"}
    with response_gateway(httpx.Response(200, json=saved)) as (client, _):
        assert client.submissions.get(saved["id"]).fetch() == saved


def test_submission_location_conflict(behavior_client):
    scenario = BEHAVIOR["submission-location-conflict"]
    receipt = fixture(BEHAVIOR["polling-resume"]["receipt"])
    for location in (
        scenario["location"],
        "https://example.invalid" + SUBMISSION,
        "/proxy" + SUBMISSION,
        "unexpected",
        None,
    ):
        headers = {} if location is None else {"Location": location}

        def send(request, metadata=headers):
            if request.method == "POST":
                return httpx.Response(202, json=receipt, headers=metadata)
            assert request.url.host == "gateway"
            return httpx.Response(200, json=TERMINAL)

        client, calls = behavior_client(send)
        job = client.submissions.create(BEHAVIOR["artifact"])
        assert job.id == receipt["id"]
        assert job.accepted_snapshot == receipt
        assert client.submissions.get(job.id).accepted_snapshot is None
        assert not hasattr(job, "snapshot")
        assert job.location == location
        assert job.fetch().id == receipt["id"]
        assert calls == [CREATE, "GET " + SUBMISSION]


def test_submission_outcomes(behavior_client):
    digest = {"algorithm": "sha256", "value": "a" * 64}
    future = {"digest": {**digest, "algorithm": "future"}}
    receipt = fixture(BEHAVIOR["polling-resume"]["receipt"])
    response = Submission.parse({**receipt, "artifact": future})
    assert response.artifact.digest == future["digest"]
    with response_gateway(httpx.Response(202, json=receipt)) as (client, requests):
        for invalid in (
            {"purl": None},
            {"purl": 42},
            {"purl": PURL, "extra": True},
            {"digest": None},
            {"digest": {"algorithm": "sha256"}},
            future,
            {"digest": {**digest, "algorithm": 42}},
            {"digest": {**digest, "value": None}},
            {"digest": {**digest, "extra": True}},
            {"artifact": ART},
            {"artifact": {"digest": digest}},
            {"artifact": {"content": b"data"}},
            {"artifact": ART, "digest": digest},
            {"artifact": {"artifact": ART}},
        ):
            with pytest.raises(ValueError):
                client.submissions.create(invalid)
        assert not requests
        envelope = {"artifact": ART}
        assert client.submissions.create(ART).id == receipt["id"]
        assert len(requests) == 1 and json.loads(requests[0].content) == envelope

    for status, title in ((500, "storage_error"), (502, "proxy"), (504, "timeout")):
        response = httpx.Response(status, json={"title": title})
        client, calls = behavior_client(lambda _, reply=response: reply)
        with pytest.raises(AmbiguousSubmissionError) as error:
            client.submissions.create(BEHAVIOR["artifact"])
        assert not hasattr(error.value, "submission_id")
        assert isinstance(error.value.__cause__, HttpStatusError)
        assert error.value.__cause__.status == status
        assert error.value.__cause__.problem["title"] == title
        assert calls == [CREATE]

    for failure in (
        httpx.WriteError("lost"),
        InterruptedError(),
        httpx.ReadTimeout("lost"),
    ):

        def fail(_, cause=failure):
            raise cause

        client, calls = behavior_client(fail)
        with pytest.raises(AmbiguousSubmissionError) as error:
            client.submissions.create(BEHAVIOR["artifact"])
        assert error.value.__cause__ is failure
        assert calls == [CREATE]

    def refused(_):
        raise httpx.ConnectError("refused")

    client, calls = behavior_client(refused)
    with pytest.raises(TransportError) as failure:
        client.submissions.create(BEHAVIOR["artifact"])
    assert isinstance(failure.value.__cause__, httpx.ConnectError)
    assert failure.value.submission_id is None
    assert calls == [CREATE]
    client, calls = behavior_client(
        lambda _: httpx.Response(422, json={"title": "invalid"})
    )
    with pytest.raises(HttpStatusError) as error:
        client.submissions.create(BEHAVIOR["artifact"])
    assert error.value.status == 422
    assert calls == [CREATE]


def test_submission_uncertain_server_error():
    for body in (b"", b"{", b"x" * 8193, b'{"title":"internal_error"}'):
        with response_gateway(httpx.Response(500, content=body)) as (client, requests):
            with pytest.raises(AmbiguousSubmissionError) as error:
                client.assessments.run(BEHAVIOR["artifact"], on_complete=pytest.fail)
            assert isinstance(error.value.__cause__, HttpStatusError)
            assert error.value.__cause__.status == 500
            assert [r.method for r in requests] == ["POST"]


def test_submission_unusable_receipt(behavior_client):
    receipt = fixture(BEHAVIOR["polling-resume"]["receipt"])
    encoded = json.dumps(receipt).encode()
    for status, location, body in (
        (202, SUBMISSION, b"{"),
        (202, SUBMISSION, b"{}"),
        (202, SUBMISSION, json.dumps({"id": receipt["id"]}).encode()),
        (201, SUBMISSION, encoded),
        (201, BEHAVIOR["submission-location-conflict"]["location"], encoded),
    ):
        response = httpx.Response(status, content=body, headers={"Location": location})
        client, calls = behavior_client(lambda _, reply=response: reply)
        with pytest.raises(AmbiguousSubmissionError) as error:
            client.assessments.run(BEHAVIOR["artifact"], on_complete=pytest.fail)
        assert not hasattr(error.value, "submission_id")
        assert isinstance(error.value.__cause__, ProtocolError)
        assert calls == [CREATE]


def test_terminal_contract():
    for snapshot in invalid_snapshots():
        with response_gateway(httpx.Response(200, json=snapshot)) as (client, requests):
            with pytest.raises(ProtocolError) as error:
                client.submissions.get(snapshot["id"]).fetch(on_complete=pytest.fail)
            assert error.value.submission_id == snapshot["id"]
            assert [r.method for r in requests] == ["GET"]

    terminal = fixture("cases/02-clean-package.terminal.json")
    terminal["reason"] = "future_reason"
    with response_gateway(httpx.Response(200, json=terminal)) as (client, _):
        assert client.submissions.get(terminal["id"]).fetch() == terminal

    aggregate = terminal["aggregateReport"]
    aggregate["providerReports"][0]["providerRunId"] = ""
    with response_gateway(
        httpx.Response(200, json=terminal),
        httpx.Response(200, json=aggregate),
    ) as (client, _):
        job = client.submissions.get(terminal["id"])
        with pytest.raises(ProtocolError):
            job.fetch(on_complete=pytest.fail)
        with pytest.raises(ProtocolError):
            job.fetch_aggregate_report()


def test_parser_ownership():
    sid = TERMINAL["id"]
    for model, field, context in (
        (Submission, None, ()),
        (AggregateReport, "aggregateReport", (sid,)),
        (PolicyReport, "policyReport", (sid,)),
    ):
        source = fixture(BEHAVIOR["terminal"])
        document = source[field] if field else source
        document["extension"] = {"values": [["original"]]}
        parsed = model.parse(document, *context)
        copied = model.parse(parsed, *context)
        document["artifact"]["purl"] = "changed"
        document["extension"]["values"][0].append("changed")
        assert parsed.artifact.purl == BEHAVIOR["artifact"]["purl"]
        assert parsed["extension"]["values"] == [["original"]]
        parsed["artifact"].clear()
        parsed["extension"]["values"].clear()
        assert copied.artifact.purl == BEHAVIOR["artifact"]["purl"]
        assert copied["extension"]["values"] == [["original"]]
        copied["extension"]["values"].clear()
        assert document["extension"]["values"] == [["original", "changed"]]


def test_deep_extensions_are_independent():
    document = fixture(BEHAVIOR["terminal"])
    leaf = [1]
    value = leaf
    for _ in range(520):
        value = [value]
    document["extension"] = value
    parsed = Submission.parse(document)
    leaf.clear()
    copy = parsed["extension"]
    for _ in range(520):
        copy = copy[0]
    assert copy == [1]


def test_submission_dot_segments_are_unusable(behavior_client):
    receipt = fixture(BEHAVIOR["polling-resume"]["receipt"])
    for value in (".", ".."):
        client, calls = behavior_client(
            lambda _, sid=value: httpx.Response(202, json={**receipt, "id": sid})
        )
        with pytest.raises(ValueError):
            client.submissions.get(value)
        with pytest.raises(AmbiguousSubmissionError) as error:
            client.submissions.create(BEHAVIOR["artifact"])
        assert not hasattr(error.value, "submission_id")
        assert calls == [CREATE]


def test_submission_details():
    terminal = Submission.parse(TERMINAL)
    assert terminal.policy.id == "baseline-security"
    assert (
        terminal.provider_summary.selected == terminal.provider_summary.completed == 2
    )
    assert terminal.reason == "all_providers_completed"
    assert terminal.policy_verdict == "satisfied"
    assert terminal.evidence_status == "complete"
    receipt = fixture(BEHAVIOR["polling-resume"]["receipt"])
    accepted = Submission.parse(receipt)
    assert accepted.provider_summary is accepted.reason is None
    assert accepted.policy_verdict is accepted.evidence_status is None
    future = Submission.parse(
        dict(
            receipt,
            status="future_state",
            policyVerdict="future",
            evidenceStatus="unfamiliar",
        )
    )
    assert future.policy_verdict == "future" and future.evidence_status == "unfamiliar"


@pytest.mark.parametrize(
    "artifact",
    [
        {},
        {"purl": " "},
        {"purl": PURL, "digest": {}},
        {"content": b"x", "purl": PURL},
        {"contentMeta": {}},
        {"digest": {"value": "abcd", "algorithm": "md5"}},
    ],
)
def test_invalid_submission_is_local(artifact):
    with httpx.Client(transport=httpx.MockTransport(pytest.fail)) as http:
        with pytest.raises(ValueError):
            ScintxClient("http://gateway", http_client=http).submissions.create(
                artifact
            )


@pytest.mark.parametrize(
    "response",
    [
        httpx.ReadError("lost response"),
        httpx.Response(200, json=record()),
        httpx.Response(202, content=b"bad"),
        httpx.Response(202, json={"id": SID}),
    ],
)
def test_ambiguous_create_is_not_replayed(response):
    calls = []

    def respond(req):
        calls.append(req)
        if isinstance(response, Exception):
            raise response
        return response

    with httpx.Client(transport=httpx.MockTransport(respond)) as http:
        with pytest.raises(AmbiguousSubmissionError):
            ScintxClient("http://gateway", http_client=http).submissions.create(ART)
    assert len(calls) == 1


def test_create_can_return_a_terminal_receipt():
    terminal = fixture("cases/02-clean-package.terminal.json")
    client, _ = client_for(
        httpx.Response(
            202,
            json=terminal,
            headers={"Location": "/v1/submissions/" + terminal["id"]},
        ),
    )
    job = client.submissions.create({"purl": "pkg:npm/left-pad@1.3.0"})
    assert job.accepted_snapshot == terminal
    assert job.accepted_snapshot.id == terminal["id"]
    assert not hasattr(job, "snapshot")
    assert client.submissions.get(terminal["id"]).accepted_snapshot is None


def test_streamed_receipt_cancellation():
    receipt = fixture("cases/02-clean-package.receipt.json")
    body = json.dumps(receipt).encode()
    cancel = Event()

    class Delivery(httpx.SyncByteStream):
        def __iter__(self):
            yield body[:10]
            cancel.set()
            yield body[10:]

    length = {"Content-Length": str(len(body))}
    response = httpx.Response(202, headers=length, stream=Delivery())
    with response_gateway(response) as (client, requests):
        with pytest.raises(CancelledError) as error:
            client.assessments.run(
                BEHAVIOR["artifact"], cancel=cancel, on_complete=pytest.fail
            )
        assert error.value.submission_id == receipt["id"]
        assert error.value.submission == receipt
        assert [r.method for r in requests] == ["POST"]

    for headers in (
        {},
        {"Content-Length": str(len(body) + 1)},
        {**length, "Transfer-Encoding": "chunked"},
    ):
        cancel.clear()
        response = httpx.Response(202, headers=headers, stream=Delivery())
        with response_gateway(response) as (client, requests):
            with pytest.raises(AmbiguousSubmissionError) as ambiguous:
                client.assessments.run(
                    BEHAVIOR["artifact"], cancel=cancel, on_complete=pytest.fail
                )
            assert isinstance(ambiguous.value.__cause__, CancelledError)
            assert [r.method for r in requests] == ["POST"]
