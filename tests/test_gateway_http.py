# Copyright (c) 2026 Contributors to the Eclipse Foundation
# SPDX-License-Identifier: EPL-2.0
import io
import json
import tomllib
from pathlib import Path
from threading import Event

import httpx
import pytest
from client_test_support import (
    ART,
    BEHAVIOR,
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
    GatewayError,
    HttpStatusError,
    PolicyReportPendingError,
    PollTimeoutError,
    ProtocolError,
    RequestTimeoutError,
    ScintxClient,
    Submission,
    TransportError,
    UnsupportedStateError,
    UploadSourceError,
    submissions,
)

PROBE = {"status": "ok", "instanceId": "gateway", "version": "1"}


def test_bearer_transport():
    seen = []

    def respond(request):
        seen.append((request.url.scheme, request.headers.get("Authorization")))
        return httpx.Response(200, json=PROBE)

    with httpx.Client(transport=httpx.MockTransport(respond)) as http:
        for url in ("http://gateway", "http://127.0.0.1", "http://localhost"):
            with pytest.raises(ValueError, match="requires HTTPS"):
                ScintxClient(url, token="demo", http_client=http)
        with pytest.raises(ValueError):
            ScintxClient(
                "http://gateway",
                token="demo",
                allow_insecure_http="false",
                http_client=http,
            )
        assert seen == []
        ScintxClient("http://gateway", http_client=http).health()
        ScintxClient("https://gateway", token="demo", http_client=http).health()
        ScintxClient(
            "http://localhost", token="demo", allow_insecure_http=True, http_client=http
        ).health()
    assert seen == [("http", None), ("https", "Bearer demo"), ("http", "Bearer demo")]


def test_empty_url_delimiters():
    with httpx.Client(transport=httpx.MockTransport(pytest.fail)) as http:
        for suffix in ("?", "#", "?#", "#?"):
            with pytest.raises(ValueError):
                ScintxClient("https://gateway/api" + suffix, http_client=http)


def test_malformed_response(behavior_client):
    probe = '{"status":"ok","instanceId":"gateway","version":"1"}'
    bodies = [probe.encode("utf-16")]
    for literal in (b"NaN", b"Infinity", b"-Infinity", b"1e999", b'"\xff"'):
        bodies.append(probe[:-1].encode() + b',"extra":' + literal + b"}")
    for body in bodies:
        with response_gateway(httpx.Response(200, content=body)) as (client, requests):
            with pytest.raises(ProtocolError):
                client.health()
            assert [request.url.path for request in requests] == ["/healthz"]
    client, calls = behavior_client(lambda _: httpx.Response(200, json=[]))
    for probe in (client.health, client.ready):
        with pytest.raises(ProtocolError):
            probe()
    assert calls == ["GET /healthz", "GET /readyz"]
    for field in ("id", "status"):
        with pytest.raises(ProtocolError):
            Submission.parse({**TERMINAL, field: "   "})
    for field in ("attempts", "interruptions"):
        for invalid in (-1, True, 1.0):
            with pytest.raises(ProtocolError):
                Submission.parse({**TERMINAL, field: invalid})
        for count in (0, 1, 2**53):
            parsed = Submission.parse({**TERMINAL, field: count})
            assert parsed[field] == count
    for field in ("selected", "completed", "partial", "undetermined", "errored"):
        summary = {**TERMINAL["providerSummary"], field: -1}
        with pytest.raises(ProtocolError):
            Submission.parse({**TERMINAL, "providerSummary": summary})
    digest = {"algorithm": "sha256", "value": "a" * 64}
    for artifact in (
        {},
        {**ART, "digest": digest},
        {"digest": digest, "submittedPurl": ART["purl"]},
        {"digest": {**digest, "value": "a"}},
        {"contentMeta": {"sha256": "a" * 64, "sizeBytes": 0}},
        {"contentMeta": {"sha256": "bad", "sizeBytes": 1}},
    ):
        with pytest.raises(ProtocolError):
            Submission.parse({**TERMINAL, "artifact": artifact})
    aggregate = TERMINAL["aggregateReport"]
    for invalid in (
        {"artifact": {}},
        {"providerRuns": [{**aggregate["providerRuns"][0], "durationMs": -1}]},
        {"policy": {**aggregate["policy"], "evaluationDeadlineMs": 0}},
    ):
        with pytest.raises(ProtocolError):
            Submission.parse({**TERMINAL, "aggregateReport": {**aggregate, **invalid}})
    active = fixture(BEHAVIOR["polling-resume"]["receipt"])
    for status in ("accepted", "running"):
        for field in (
            "reason",
            "completedAt",
            "providerSummary",
            "evidenceStatus",
            "policyVerdict",
            "aggregateReport",
            "policyReport",
            "error",
        ):
            with pytest.raises(ProtocolError):
                Submission.parse(
                    {
                        **active,
                        "status": status,
                        field: TERMINAL.get(field, "unexpected"),
                    }
                )
    for field in ("acceptedAt", "completedAt"):
        for invalid in (
            "bad-time",
            "2026-01-01T00:00:00",
            "2026-02-30T00:00:00Z",
            "2026-01-01T12:00Z",
            "2026-01-01T00:00:00+18:01",
            "2026-01-01T00:00:00.1234567890Z",
            "0000-01-01T00:00:00Z",
        ):
            with pytest.raises(ProtocolError):
                Submission.parse({**TERMINAL, field: invalid})
        for timestamp in (
            "2026-01-01T00:00:00.123456789+00:00",
            "2026-01-01t00:00:00z",
            "2026-01-01T00:00:00-18:00",
        ):
            parsed = Submission.parse({**TERMINAL, field: timestamp})
            assert parsed[field] == timestamp


def test_probe_results_preserve_extensions(behavior_client):
    response = {**PROBE, "extra": {"revision": "next"}}
    client, calls = behavior_client(lambda _: httpx.Response(200, json=response))
    assert client.health() == client.ready() == response
    assert calls == ["GET /healthz", "GET /readyz"]
    for method in ("health", "ready"):
        fields = {**PROBE}
        if method == "ready":
            del fields["version"]
        for key in fields:
            missing = {k: v for k, v in fields.items() if k != key}
            for invalid in (missing, {**fields, key: None}, {**fields, key: 42}):
                with response_gateway(httpx.Response(200, json=invalid)) as (client, _):
                    with pytest.raises(ProtocolError):
                        getattr(client, method)()
        with response_gateway(httpx.Response(200, json=fields)) as (client, _):
            assert getattr(client, method)() == fields


def test_problem_title_fallback():
    for body in (
        b"{}",
        b'{"title":null}',
        b'{"title":422}',
        b"busy",
        b"",
        b"x" * 8191,
        b"x" * 8192,
        b"x" * 8193,
        b"\xff",
    ):
        expected = {"title": "http_error", "status": 422}
        if 0 < len(body) <= 8192 and body != b"\xff":
            expected["detail"] = body.decode()
        with response_gateway(
            httpx.Response(422, content=body), httpx.Response(422, content=body)
        ) as (client, requests):
            with pytest.raises(HttpStatusError) as error:
                client.submissions.create(BEHAVIOR["artifact"])
            assert error.value.status == 422
            assert error.value.problem == expected
            assert error.value.submission_id is None
            with pytest.raises(HttpStatusError) as error:
                client.submissions.get(SID).fetch()
            assert error.value.status == 422
            assert error.value.problem == expected
            assert error.value.submission_id == SID
            assert [r.method for r in requests] == ["POST", "GET"]


def test_request_budget(monkeypatch):
    now = 100.0
    monkeypatch.setattr("scintx._gateway_http.time.monotonic", lambda: now)
    budgets = []
    receipt = fixture(BEHAVIOR["polling-resume"]["receipt"])

    class Trickle(httpx.SyncByteStream):
        def __iter__(self):
            nonlocal now
            for _ in range(2):
                now += 0.6
                yield b" "
            pytest.fail("client read beyond the request budget")

    class SlowUpload:
        def read(self, size):
            nonlocal now
            now += 5
            return b"chunk"

    def send(request):
        nonlocal now
        budgets.append(request.extensions["timeout"]["read"])
        if request.method == "POST":
            now += 2
            return httpx.Response(202, json=receipt)
        return httpx.Response(200, stream=Trickle())

    with httpx.Client(transport=httpx.MockTransport(send)) as http:
        client = ScintxClient(
            "http://gateway", timeout=1, upload_timeout=4, http_client=http
        )
        upload = {"content": b"artifact"}
        job = client.submissions.create(upload)
        with pytest.raises(RequestTimeoutError) as error:
            job.fetch()
        assert error.value.submission == receipt
        with pytest.raises(PollTimeoutError) as error:
            client.assessments.run(
                upload, deadline_seconds=0.5, on_complete=pytest.fail
            )
        assert error.value.submission_id == receipt["id"]
        with pytest.raises(AmbiguousSubmissionError) as error:
            client.submissions.create({"content": SlowUpload()})
        assert isinstance(error.value.__cause__, RequestTimeoutError)
        assert budgets == [4, 1, 0.5]
        for invalid in (0, -1, float("inf"), float("nan")):
            with pytest.raises(ValueError):
                ScintxClient("http://gateway", upload_timeout=invalid, http_client=http)


def test_receipt_copy_uses_the_same_request_budget(monkeypatch):
    now = 100.0
    copy = submissions.snapshot_copy

    def delayed(receipt):
        nonlocal now
        result = copy(receipt)
        now += 1
        return result

    monkeypatch.setattr("scintx._gateway_http.time.monotonic", lambda: now)
    with response_gateway(httpx.Response(202, json=TERMINAL)) as (client, requests):
        client.timeout = 1
        job = client.submissions.create(ART)
        monkeypatch.setattr(submissions, "snapshot_copy", delayed)
        for fetch in (job.fetch, job.fetch_aggregate_report, job.fetch_policy_report):
            with pytest.raises(RequestTimeoutError) as caught:
                fetch()
            assert caught.value.submission_id == job.id
            assert caught.value.submission == TERMINAL
            caught.value.submission["artifact"].clear()
        assert [request.method for request in requests] == ["POST"]


@pytest.mark.parametrize("failure", [CancelledError, RequestTimeoutError])
def test_policy_validation_observes_request_limits(monkeypatch, failure):
    now = 100.0
    cancel = Event()
    validate = submissions.validate_fetched_policy

    def delayed(snapshot, report):
        nonlocal now
        validate(snapshot, report)
        if failure is CancelledError:
            cancel.set()
        else:
            now += 1

    monkeypatch.setattr("scintx._gateway_http.time.monotonic", lambda: now)
    monkeypatch.setattr(submissions, "validate_fetched_policy", delayed)
    with response_gateway(
        httpx.Response(202, json=TERMINAL),
        httpx.Response(200, json=TERMINAL["policyReport"]),
    ) as (client, requests):
        client.timeout = 1
        job = client.submissions.create(ART)
        with pytest.raises(failure) as caught:
            job.fetch_policy_report(cancel=cancel)
        assert caught.value.submission_id == job.id
        assert caught.value.submission == TERMINAL
        assert [request.method for request in requests] == ["POST", "GET"]


def test_request_metadata(monkeypatch):
    monkeypatch.setattr("scintx._gateway_http.time.time", lambda: 1704067200)
    hints = (
        ("12", 12),
        ("999999", 999999),
        ("1000000", 1),
        ("-5", 1),
        ("bad", 1),
        ("Mon, 01 Jan 2024 00:00:09 GMT", 9),
        ("Tue, 15 Dec 1998 15:00:00 GMT", 0),
        ("15 Dec 1998 15:00:00 GMT", 1),
        ("Tue, 15 Dec 1998 15:00:00 +0000", 1),
        ("Mon, 15 Dec 1998 15:00:00 GMT", 1),
        ("Tue, 8 Dec 1998 15:00:00 GMT", 1),
        ("Tue, 31 Feb 1998 15:00:00 GMT", 1),
    )
    with (Path(__file__).resolve().parents[1] / "pyproject.toml").open(
        "rb"
    ) as manifest:
        expected_version = tomllib.load(manifest)["project"]["version"]
    pending = iter(hints)
    calls = []

    def send(request):
        calls.append(request.method)
        assert request.headers["user-agent"] == f"scintx-python/{expected_version}"
        if request.method == "POST":
            assert b'filename="a%22b.bin"' in request.content
            return httpx.Response(202, json=record())
        return httpx.Response(409, headers={"Retry-After": next(pending)[0]})

    with httpx.Client(transport=httpx.MockTransport(send)) as http:
        with pytest.raises(ValueError):
            ScintxClient("https://gateway", token="", http_client=http)
        client = ScintxClient("https://gateway", http_client=http)
        with pytest.raises(ValueError, match="binary"):
            client.submissions.create({"content": io.StringIO("text")})
        assert not calls
        job = client.submissions.create(
            {"content": io.BytesIO(b"data"), "filename": 'a"b.bin'}
        )
        for _, expected in hints:
            with pytest.raises(PolicyReportPendingError) as pending_error:
                job.fetch_policy_report()
            assert pending_error.value.retry_after_seconds == expected
        assert calls == ["POST"] + ["GET"] * len(hints)


def test_response_limits(behavior_client):
    class Oversize(httpx.SyncByteStream):
        def __init__(self, limit, payload=b""):
            self.limit = limit
            self.payload = payload
            self.closed = False

        def __iter__(self):
            block = b" " * 8192
            yield self.payload
            count, tail = divmod(self.limit - len(self.payload), len(block))
            for _ in range(count):
                yield block
            yield block[:tail]
            yield b" "
            pytest.fail("response read beyond the limit")

        def close(self):
            self.closed = True

    limit = 16 * 1024 * 1024
    encoded = json.dumps(TERMINAL).encode()
    for size in (limit - 1, limit):
        with response_gateway(httpx.Response(200, content=encoded.ljust(size))) as (
            client,
            requests,
        ):
            assert client.submissions.get(TERMINAL["id"]).fetch() == TERMINAL
            assert len(requests) == 1

    success = Oversize(limit, encoded)
    problem = Oversize(8192)
    replies = iter(
        [
            httpx.Response(200, stream=success),
            httpx.Response(403, stream=problem),
            httpx.Response(403, text="private text"),
            httpx.Response(403, json={"title": "denied", "extra": 1}),
        ]
    )
    client, calls = behavior_client(lambda _: next(replies))
    job = client.submissions.get(TERMINAL["id"])
    with pytest.raises(ProtocolError) as error:
        job.fetch()
    assert error.value.submission_id == TERMINAL["id"]
    assert success.closed
    for extra in ({}, {"detail": "private text"}):
        with pytest.raises(HttpStatusError) as caught:
            job.fetch()
        assert caught.value.problem == {"title": "http_error", "status": 403, **extra}
    assert problem.closed
    with pytest.raises(HttpStatusError) as caught:
        job.fetch()
    assert caught.value.problem == {"title": "denied", "extra": 1}
    assert calls == ["GET " + SUBMISSION] * 4


def test_retry_contract():
    attempts = []

    def unavailable(request):
        attempts.append(request.method)
        raise httpx.ConnectError("Lost connection")

    with httpx.Client(transport=httpx.MockTransport(unavailable)) as http:
        client = ScintxClient(
            "https://gateway", http_client=http, timeout=0.05, max_retries=2
        )
        with pytest.raises(TransportError) as error:
            client.submissions.get(SID).fetch()
        assert error.value.submission_id == SID
        assert isinstance(error.value, httpx.RequestError)
        assert isinstance(error.value.__cause__, httpx.ConnectError)
        assert error.value.request.method == "GET"
        assert error.value.request.url == f"https://gateway/v1/submissions/{SID}"
        assert attempts == ["GET"]

    replies = iter(
        [
            httpx.Response(503, headers={"Retry-After": "0"}),
            httpx.Response(503, headers={"Retry-After": "1000000"}),
            httpx.Response(200, json=record("accepted")),
            httpx.Response(503, headers={"Retry-After": "0"}),
            *(
                httpx.Response(
                    status, headers={"Location": "https://elsewhere.invalid/"}
                )
                for status in (302, 302, 307, 307)
            ),
        ]
    )
    exchanges = []

    def respond(request):
        response = next(replies)
        exchanges.append((request.method, request.url.host, response.status_code))
        return response

    with httpx.Client(
        transport=httpx.MockTransport(respond), follow_redirects=True
    ) as http:
        for options in (
            {"timeout": 0},
            {"max_retries": 6},
            {"max_retries": -1},
            {"max_retries": True},
            {"timeout": True},
            {"upload_timeout": True},
        ):
            with pytest.raises(ValueError):
                ScintxClient("https://gateway", http_client=http, **options)
        with pytest.raises(ValueError):
            ScintxClient("https://user@gateway", http_client=http)
        upper = ScintxClient("https://gateway", http_client=http, max_retries=5)
        assert upper.max_retries == 5
        assert not exchanges
        client = ScintxClient("https://gateway", http_client=http)
        assert client.timeout == client.upload_timeout == 10
        assert client.max_retries == 2
        handle = client.submissions.get(SID)
        assert handle.fetch().status == "accepted"
        with pytest.raises(HttpStatusError) as error:
            client.submissions.create(ART)
        assert error.value.status == 503
        for status in (302, 307):
            for operation in (handle.fetch, lambda: client.submissions.create(ART)):
                with pytest.raises(HttpStatusError) as error:
                    operation()
                assert error.value.status == status

    assert exchanges == [
        ("GET", "gateway", 503),
        ("GET", "gateway", 503),
        ("GET", "gateway", 200),
        ("POST", "gateway", 503),
        ("GET", "gateway", 302),
        ("POST", "gateway", 302),
        ("GET", "gateway", 307),
        ("POST", "gateway", 307),
    ]


@pytest.mark.parametrize(
    ("max_retries", "expected_waits"),
    [(0, []), (2, [0.1, 0.2]), (5, [0.1, 0.2, 0.4, 0.8, 1.6])],
)
@pytest.mark.parametrize("failure", ["connect", 429, 502, 503, 504])
def test_read_retries_stop_at_the_limit(
    recorded_waits, failure, max_retries, expected_waits
):
    methods = []

    def fail(request):
        methods.append(request.method)
        if failure == "connect":
            raise httpx.ConnectError("offline")
        return httpx.Response(failure)

    with httpx.Client(transport=httpx.MockTransport(fail)) as http:
        client = ScintxClient(
            "https://gateway", http_client=http, max_retries=max_retries
        )
        expected = TransportError if failure == "connect" else HttpStatusError
        with pytest.raises(expected) as caught:
            client.submissions.get(SID).fetch()
    if failure != "connect":
        assert caught.value.status == failure
    assert methods == ["GET"] * (max_retries + 1)
    assert recorded_waits == pytest.approx(expected_waits)


def test_create_dispatch_outcomes(monkeypatch):
    now = 100.0
    monkeypatch.setattr("scintx._gateway_http.time.monotonic", lambda: now)

    def delayed(prepare):
        def wrapper(*args):
            nonlocal now
            result = prepare(*args)
            now += elapsed
            return result

        return wrapper

    monkeypatch.setattr(
        submissions, "json_artifact", delayed(submissions.json_artifact)
    )
    monkeypatch.setattr(
        submissions, "multipart_file", delayed(submissions.multipart_file)
    )
    for artifact in (ART, {"content": b"payload"}):
        elapsed = 10
        with response_gateway(httpx.Response(202, json=record())) as (client, requests):
            with pytest.raises(RequestTimeoutError) as caught:
                client.submissions.create(artifact)
            assert caught.value.submission_id is None
            assert requests == []
        elapsed = 3
        with response_gateway(httpx.Response(202, json=record())) as (client, requests):
            client.submissions.create(artifact)
            assert len(requests) == 1
            assert requests[0].extensions["timeout"]["read"] == 7

    elapsed = 0
    for failure, expected in (
        (httpx.ConnectError("DNS failure"), TransportError),
        (httpx.ConnectError("TLS handshake failed"), TransportError),
        (httpx.ConnectTimeout("connect"), RequestTimeoutError),
        (httpx.PoolTimeout("pool"), RequestTimeoutError),
        (httpx.WriteTimeout("partial write"), AmbiguousSubmissionError),
        (httpx.ReadError("lost response"), AmbiguousSubmissionError),
    ):
        attempts = []

        def unavailable(request, cause=failure, seen=attempts):
            seen.append(request)
            raise cause

        with httpx.Client(transport=httpx.MockTransport(unavailable)) as http:
            client = ScintxClient("https://gateway", token="demo", http_client=http)
            with pytest.raises(expected) as caught:
                client.submissions.create(ART)
        assert caught.value.__cause__ is failure
        assert [request.method for request in attempts] == ["POST"]
        if expected is TransportError:
            request = caught.value.request
            assert request.method == "POST" and request.url == attempts[0].url
            assert "authorization" not in request.headers
            assert request.content == b""


def test_validated_receipt(monkeypatch):
    now = 100.0
    monkeypatch.setattr("scintx._gateway_http.time.monotonic", lambda: now)
    receipt = record()
    body = json.dumps(receipt).encode()
    cancel = Event()

    class Delivery(httpx.SyncByteStream):
        def __init__(self, interrupt):
            self.interrupt = interrupt

        def __iter__(self):
            nonlocal now
            yield body[:10]
            if self.interrupt:
                cancel.set()
            else:
                now += 10
            yield body[10:]

    for interrupt in (True, False):
        cancel.clear()
        response = httpx.Response(
            202, headers={"Content-Length": str(len(body))}, stream=Delivery(interrupt)
        )
        with response_gateway(response) as (client, requests):
            job = client.submissions.create(ART, cancel=cancel)
            assert job.id == receipt["id"]
            assert job.accepted_snapshot == receipt
            assert [request.method for request in requests] == ["POST"]


def test_gateway_catch_scope():
    request = httpx.Request("POST", "https://gateway/v1/submissions")
    for error, native in (
        (HttpStatusError(403, {}, "POST", "/v1/submissions"), Exception),
        (TransportError("offline", request=request), httpx.RequestError),
        (ProtocolError("invalid receipt"), ValueError),
        (AmbiguousSubmissionError(), Exception),
        (UnsupportedStateError(record("future")), ValueError),
        (PollTimeoutError(None), TimeoutError),
        (PolicyReportPendingError(SID, 1), Exception),
    ):
        with pytest.raises(GatewayError) as caught:
            raise error
        assert caught.value is error
        assert isinstance(error, native)
    for other in (
        RequestTimeoutError(),
        UploadSourceError(),
        CancelledError(),
        ValueError("input"),
    ):
        assert not isinstance(other, GatewayError)


def test_request_budget_does_not_round_up(monkeypatch):
    # A large clock offset can make (start + duration) - start exceed duration.
    monkeypatch.setattr("scintx._gateway_http.time.monotonic", lambda: 131072.0)
    for seconds in (0.6, 0.0005):
        with response_gateway(httpx.Response(202, json=record())) as (client, requests):
            client.timeout = seconds
            client.submissions.create(ART)
            assert 0 < requests[0].extensions["timeout"]["read"] <= seconds


def test_gateway_errors_preserve_http_details_and_never_retry_create():
    calls = []

    def respond(req):
        calls.append(req)
        return httpx.Response(
            429, headers={"Retry-After": "60"}, json={"title": "busy", "custom": True}
        )

    with httpx.Client(transport=httpx.MockTransport(respond)) as http:
        c = ScintxClient("http://gateway", http_client=http)
        for op in (
            lambda: c.submissions.create(ART),
            lambda: c.submissions.get(SID).fetch(),
        ):
            with pytest.raises(HttpStatusError) as caught:
                op()
            assert caught.value.retry_after == "60" and caught.value.problem["custom"]
    assert len(calls) == 2


def test_http_error_message_omits_query_but_retains_request_path() -> None:
    path = "/submissions?example=one?two"
    error = HttpStatusError(400, {"title": "bad_request"}, "GET", path)
    assert str(error) == "SCINTX GET /submissions: HTTP 400"
    assert error.path == path
