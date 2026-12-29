# Copyright (c) 2026 Contributors to the Eclipse Foundation
# SPDX-License-Identifier: EPL-2.0
import io
import json
import socket
from email import policy
from email.parser import BytesParser
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from threading import Event, Thread

import httpx
import pytest
from client_test_support import (
    BEHAVIOR,
    CREATE,
    SID,
    fixture,
    record,
    response_gateway,
)

from scintx import (
    AmbiguousSubmissionError,
    CancelledError,
    ContentArtifact,
    DigestArtifact,
    RequestTimeoutError,
    ScintxClient,
    TransportError,
    UploadSourceError,
)


def test_filename_escape_limit():
    receipt = fixture("cases/02-clean-package.receipt.json")
    with response_gateway(httpx.Response(202, json=receipt)) as (client, requests):
        for name in ("a" * 253 + '"', "é" * 126 + '"x'):
            with pytest.raises(ValueError, match="filename"):
                client.submissions.create({"content": b"data", "filename": name})
        assert not requests
        job = client.submissions.create(
            {"content": b"data", "filename": "a" * 252 + '"'}
        )
        assert job.id == receipt["id"]
        assert [r.method for r in requests] == ["POST"]
        assert b'filename="' + b"a" * 252 + b'%22"' in requests[0].content


def test_upload_metadata(behavior_client):
    receipt = fixture(BEHAVIOR["polling-resume"]["receipt"])
    client, calls = behavior_client(lambda _: httpx.Response(202, json=receipt))
    for name in (".", "..", "a/b", "a\\b", "a\x1fb", "a\x7fb", "é" * 128):
        with pytest.raises(ValueError):
            client.submissions.create({"content": b"x", "filename": name})
    for media in ("text/" + "a" * 124, "text/\nplain", "malformed"):
        with pytest.raises(ValueError):
            client.submissions.create({"content": b"x", "media_type": media})
    assert not calls
    job = client.submissions.create(
        {
            "content": b"x",
            "filename": "é" * 127 + "a",
            "media_type": "text/" + "a" * 123,
        }
    )
    assert job.id == receipt["id"]
    assert calls == [CREATE]

    with response_gateway(httpx.Response(202, json=receipt)) as (client, requests):
        assert client.submissions.create({"content": b"x"}).id == receipt["id"]
        assert len(requests) == 1
        assert b'filename="artifact.bin"' in requests[0].content
        assert b"Content-Type: application/octet-stream" in requests[0].content


def test_upload_source_failure(tmp_path):
    class Broken(io.BytesIO):
        def __init__(self, invalid):
            super().__init__()
            self.invalid = invalid

        def read(self, size=-1):
            if self.invalid:
                return "text"
            raise OSError("unreadable source")

    with response_gateway() as (client, requests):
        with pytest.raises(ValueError):
            client.submissions.create({"content": "text"})
        with pytest.raises(UploadSourceError) as error:
            client.submissions.create({"content": tmp_path / "missing.bin"})
        assert isinstance(error.value.__cause__, FileNotFoundError)
        for invalid, cause in ((True, ValueError), (False, OSError)):
            stream = Broken(invalid)
            with pytest.raises(UploadSourceError) as error:
                client.submissions.create({"content": stream})
            assert isinstance(error.value.__cause__, cause)
            assert not stream.closed
        assert requests == []

    def lost(request):
        raise httpx.WriteError("connection lost", request=request)

    with httpx.Client(transport=httpx.MockTransport(lost)) as http:
        client = ScintxClient("https://gateway", http_client=http)
        stream = io.BytesIO(b"artifact")
        with pytest.raises(AmbiguousSubmissionError) as error:
            client.submissions.create({"content": stream})
        assert isinstance(error.value.__cause__, httpx.WriteError)
        assert not stream.closed


def test_httpx_preserves_the_original_upload_source_failure():
    cause = httpx.ConnectError("source connection failed")

    class Reader:
        reads = 0

        def read(self, size):
            self.reads += 1
            if self.reads == 1:
                return b"partial"
            raise cause

    # A local listening socket exercises HTTPX's real connection pool.
    # The upload fails while sending its body, before a response is needed.
    source = Reader()
    with socket.socket() as listener, httpx.Client(trust_env=False) as http:
        listener.bind(("127.0.0.1", 0))
        listener.listen()
        url = f"http://127.0.0.1:{listener.getsockname()[1]}"
        client = ScintxClient(url, timeout=3, http_client=http)
        with pytest.raises(UploadSourceError) as caught:
            client.submissions.create({"content": source})
    assert source.reads == 2
    assert caught.value.__cause__ is cause


def test_default_client_uploads_a_file(monkeypatch, tmp_path):
    # Every byte value, over more than one 64 KiB read.
    data = bytes(range(256)) * 300
    source = tmp_path / "local-name.bin"
    source.write_bytes(data)
    received = []

    class Gateway(BaseHTTPRequestHandler):
        def do_POST(self):
            if self.headers.get("Transfer-Encoding") == "chunked":
                body = b""
                while size := int(self.rfile.readline(), 16):
                    body += self.rfile.read(size)
                    self.rfile.readline()
                self.rfile.readline()
            else:
                body = self.rfile.read(int(self.headers["Content-Length"]))
            received.append((self.path, self.headers["Content-Type"], body))
            receipt = json.dumps(record()).encode()
            self.send_response(202)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(receipt)))
            self.end_headers()
            self.wfile.write(receipt)

        def log_message(self, *_):
            pass

    # The default client honors proxy settings. Keep loopback traffic direct.
    monkeypatch.setenv("no_proxy", "*")
    with HTTPServer(("127.0.0.1", 0), Gateway) as server:
        thread = Thread(target=server.serve_forever)
        thread.start()
        try:
            with ScintxClient(f"http://127.0.0.1:{server.server_port}") as client:
                job = client.submissions.create(
                    {
                        "content": source,
                        "filename": "package-1.0.whl",
                        "media_type": "application/zip",
                    }
                )
        finally:
            server.shutdown()
            thread.join()
    assert job.id == SID
    ((path, content_type, body),) = received
    assert path == "/v1/submissions"
    message = BytesParser(policy=policy.default).parsebytes(
        b"Content-Type: " + content_type.encode() + b"\r\n\r\n" + body
    )
    (part,) = message.iter_parts()
    assert part.get_param("name", header="content-disposition") == "content"
    assert part.get_filename() == "package-1.0.whl"
    assert part.get_content_type() == "application/zip"
    assert part.get_payload(decode=True) == data


def test_response_read_error_cannot_prove_an_unsent_upload():
    class Lost(httpx.SyncByteStream):
        def __iter__(self):
            yield b"{"
            raise httpx.ConnectError("receipt stream lost")

    with response_gateway(httpx.Response(202, stream=Lost())) as (client, requests):
        with pytest.raises(AmbiguousSubmissionError) as error:
            client.submissions.create({"content": b"artifact"})
        assert isinstance(error.value.__cause__, httpx.ConnectError)
        assert [r.method for r in requests] == ["POST"]


@pytest.mark.parametrize("chunk", [b"late", b""])
@pytest.mark.parametrize("failure", [CancelledError, RequestTimeoutError])
def test_interrupted_read_stops_before_sending_more_bytes(monkeypatch, chunk, failure):
    now = 100.0
    cancel = Event()
    sent = []
    monkeypatch.setattr("scintx._gateway_http.time.monotonic", lambda: now)

    class Reader:
        reads = 0

        def read(self, size):
            nonlocal now
            self.reads += 1
            if self.reads == 1:
                return b"partial"
            if failure is CancelledError:
                cancel.set()
            else:
                now += 2
            return chunk

    class Sending(httpx.BaseTransport):
        def handle_request(self, request):
            sent.extend(request.stream)
            pytest.fail("sent the final multipart boundary after interruption")

    source = Reader()
    with httpx.Client(transport=Sending()) as http:
        client = ScintxClient("https://gateway", http_client=http, timeout=1)
        with pytest.raises(AmbiguousSubmissionError) as caught:
            client.submissions.create({"content": source}, cancel=cancel)
    assert isinstance(caught.value.__cause__, failure)
    assert source.reads == 2
    assert sent[-1] == b"partial"


@pytest.mark.parametrize(
    "other", [None, httpx.Request("POST", "https://tracing/events")]
)
def test_response_hook_cannot_prove_an_unsent_post(other):
    seen = []
    failure = httpx.ConnectError("hook failed", request=other)

    def after_response(response):
        seen.append(response.status_code)
        raise failure

    def send(request):
        if seen:
            raise httpx.ConnectError("gateway unreachable")
        return httpx.Response(202, json=record())

    with httpx.Client(
        transport=httpx.MockTransport(send),
        event_hooks={"response": [after_response]},
        params={"tenant": "local"},
    ) as http:
        client = ScintxClient("https://gateway", http_client=http)
        with pytest.raises(AmbiguousSubmissionError) as caught:
            client.submissions.create({"content": b"artifact"})
        assert caught.value.__cause__ is failure
        assert seen == [202]
        with pytest.raises(TransportError):
            client.submissions.create({"content": b"other"})
        assert http.event_hooks["response"] == [after_response]


def test_multipart_reads_stream_in_chunks_and_preserves_ownership():
    class Reader(io.BytesIO):
        def read(self, size=-1):
            assert 0 < size <= 64 * 1024
            return super().read(size)

    data = b"x" * 180_000
    stream = Reader(b"prefix" + data)
    stream.seek(6)

    def respond(req):
        message = BytesParser(policy=policy.default).parsebytes(
            b"Content-Type: "
            + req.headers["content-type"].encode()
            + b"\r\n\r\n"
            + req.content
        )
        parts = list(message.iter_parts())
        assert len(parts) == 1
        assert parts[0].get_param("name", header="content-disposition") == "content"
        assert parts[0].get_filename() == "package.whl"
        assert parts[0].get_payload(decode=True) == data
        return httpx.Response(202, json=record())

    with httpx.Client(transport=httpx.MockTransport(respond)) as http:
        ScintxClient("http://gateway", http_client=http).submissions.create(
            {"content": stream, "filename": "package.whl"}
        )
    assert not stream.closed


@pytest.mark.parametrize(
    "failure", [httpx.ConnectError("source"), httpx.ConnectTimeout("source"), None]
)
def test_upload_reader_failure_does_not_imply_an_unsent_post(failure):
    class Reader:
        reads = 0

        def read(self, size):
            self.reads += 1
            if self.reads == 1:
                return b"partial"
            if failure is None:
                return None
            raise failure

    class Sending(httpx.BaseTransport):
        attempts = 0

        def handle_request(self, request):
            self.attempts += 1
            request.read()
            pytest.fail("expected an interrupted upload")

    source = Reader()
    transport = Sending()
    with httpx.Client(transport=transport) as http:
        client = ScintxClient("https://gateway", http_client=http)
        with pytest.raises(UploadSourceError) as caught:
            client.submissions.create({"content": source})
    if failure is None:
        assert isinstance(caught.value.__cause__, ValueError)
    else:
        assert caught.value.__cause__ is failure
    assert source.reads == 2
    assert transport.attempts == 1


def test_input_factories_preserve_streaming_and_validate_prefixed_digests():
    path = Path("distribution.whl")
    assert ContentArtifact.from_file(path)["content"] == path
    for width, algorithm in ((64, "sha256"), (96, "sha384"), (128, "sha512")):
        assert DigestArtifact.from_hex("F" * width).digest == {
            "algorithm": algorithm,
            "value": "f" * width,
        }
        assert (
            DigestArtifact.from_hex(algorithm + ":" + "a" * width).digest["algorithm"]
            == algorithm
        )
    with pytest.raises(ValueError):
        DigestArtifact.from_hex("sha512:" + "a" * 64)
