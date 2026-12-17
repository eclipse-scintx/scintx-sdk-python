# Copyright (c) 2026 Contributors to the Eclipse Foundation
# SPDX-License-Identifier: EPL-2.0
"""Shared example payloads and HTTPX mock transports for SDK tests."""

import json
import os
from contextlib import contextmanager
from pathlib import Path

import httpx

from scintx import ScintxClient

FIXTURES = Path(
    os.environ.get("SCINTX_CONFORMANCE_DIR", Path(__file__).parent / "fixtures/m2")
)


def fixture(name):
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


BEHAVIOR = fixture("sdk-behavior.json")
TERMINAL = fixture(BEHAVIOR["terminal"])
SUBMISSION = "/v1/submissions/" + TERMINAL["id"]
POLICY = "GET " + SUBMISSION + "/policy-report"
CREATE = "POST /v1/submissions"


SID = "submission-" + "a" * 32
PURL = "pkg:npm/lodash@4.17.20"
ART = {"purl": PURL}


def record(status="accepted"):
    result = {
        "id": SID,
        "status": status,
        "schemaVersion": "1",
        "acceptedAt": "2026-11-30T00:00:00Z",
        "artifact": ART,
    }
    reasons = {
        "completed": "all_providers_completed",
        "partial": "partial_provider_failure",
    }
    if status in reasons:
        result.update(reason=reasons[status], completedAt="2026-11-30T00:00:01Z")
    return result


@contextmanager
def response_gateway(*responses):
    replies = iter(responses)
    requests = []

    def send(request):
        requests.append(request)
        return next(replies)

    with httpx.Client(transport=httpx.MockTransport(send)) as http:
        with ScintxClient("https://gateway", http_client=http) as client:
            yield client, requests


def client_for(*responses):
    calls, queue = [], list(responses)

    def handler(request):
        calls.append(f"{request.method} {request.url.path}")
        return queue.pop(0)

    http = httpx.Client(transport=httpx.MockTransport(handler))
    return ScintxClient("http://gateway", http_client=http, max_retries=0), calls
