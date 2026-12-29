# Copyright (c) 2026 Contributors to the Eclipse Foundation
# SPDX-License-Identifier: EPL-2.0
"""Reusable gateway clients for tests that inspect HTTP calls."""

from contextlib import ExitStack

import httpx
import pytest

from scintx import ScintxClient


@pytest.fixture
def recorded_waits(monkeypatch):
    """Replace the clock and return the list of waits, in seconds."""
    now = 100.0
    waits = []

    def sleep(seconds):
        nonlocal now
        waits.append(seconds)
        # Wake just late, as a real sleep does, so rounding cannot add a wait.
        now += seconds + 1e-9

    monkeypatch.setattr("scintx._gateway_http.time.monotonic", lambda: now)
    monkeypatch.setattr("scintx._gateway_http.time.sleep", sleep)
    return waits


@pytest.fixture
def behavior_client():
    with ExitStack() as stack:

        def make(respond):
            calls = []

            def send(request):
                calls.append(f"{request.method} {request.url.path}")
                return respond(request)

            http = stack.enter_context(
                httpx.Client(transport=httpx.MockTransport(send))
            )
            client = ScintxClient("http://gateway", max_retries=0, http_client=http)
            return client, calls

        yield make
