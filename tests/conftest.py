# Copyright (c) 2026 Contributors to the Eclipse Foundation
# SPDX-License-Identifier: EPL-2.0
"""Reusable gateway clients for tests that inspect HTTP calls."""

from contextlib import ExitStack

import httpx
import pytest

from scintx import ScintxClient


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
