# Copyright (c) 2026 Contributors to the Eclipse Foundation
# SPDX-License-Identifier: EPL-2.0
"""Replay a gateway sdk-conformance manifest against the installed Python package."""

import base64
import json
import sys
from pathlib import Path

import httpx

from scintx import HttpStatusError, ScintxClient


def replay_case(case, read):
    receipt = read(case["receipt"])
    terminal = read(case["terminal"]) if "terminal" in case else None
    calls = []

    def respond(req):
        calls.append(req.method)
        if req.method == "POST":
            assert req.url.path == "/v1/submissions"
            return httpx.Response(case["httpStatus"], json=receipt)
        assert (
            req.method == "GET" and req.url.path == "/v1/submissions/" + receipt["id"]
        )
        return httpx.Response(200, json=terminal)

    with httpx.Client(transport=httpx.MockTransport(respond)) as http:
        client = ScintxClient("http://gateway", http_client=http)
        wire = case["input"]
        artifact = wire.get("artifact")
        if artifact is None:
            artifact = {
                "content": base64.b64decode(wire["contentBase64"]),
                "filename": wire["filename"],
                "media_type": wire["mediaType"],
            }
        if terminal is None:
            try:
                client.submissions.create(artifact)
            except HttpStatusError as exc:
                assert exc.status == case["httpStatus"] and exc.problem == receipt
            else:
                raise AssertionError("expected HTTP error")
            assert calls == ["POST"]
        else:
            seen = []
            result = client.assessments.run(
                artifact, poll_seconds=0.001, on_complete=seen.append
            )
            assert result == terminal and seen == [terminal] and result is seen[0]
            assert calls == ["POST", "GET"] and result["status"] == case["status"]
    print(case["name"], case["httpStatus"], case.get("status", "rejected"))


def run(path):
    manifest = json.loads(path.read_text(encoding="utf-8"))

    def read(rel):
        return json.loads((path.parent / rel).read_text(encoding="utf-8"))

    for case in manifest["cases"]:
        replay_case(case, read)


if __name__ == "__main__":
    run(Path(sys.argv[1]))
