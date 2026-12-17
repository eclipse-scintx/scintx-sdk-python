# Copyright (c) 2026 Contributors to the Eclipse Foundation
# SPDX-License-Identifier: EPL-2.0
"""Bound gateway response bodies and stop before parsing a partial document."""

from __future__ import annotations

from collections.abc import Callable

import httpx

from . import _constants
from .errors import ProtocolError


def _receipt_length(
    response: httpx.Response, expected_status: int | None
) -> str | None:
    if (
        response.status_code == expected_status
        and response.request.method == "POST"
        and "transfer-encoding" not in response.headers
        and response.headers.get("content-encoding", "identity").lower() == "identity"
    ):
        return response.headers.get("content-length")
    return None


def read_response(
    response: httpx.Response, expected_status: int | None, check: Callable[[], None]
) -> bytes:
    # HTTPX applies timeouts to individual I/O operations. A slow trickle
    # of bytes must not restart the clock for the whole response.
    limit = (
        _constants.MAX_RESPONSE_BYTES
        if response.is_success
        else _constants.MAX_PROBLEM_BYTES
    )
    data = bytearray()
    buffered = response.is_stream_consumed
    receipt_length = _receipt_length(response, expected_status)
    chunks = (response.content,) if buffered else response.iter_bytes()
    for chunk in chunks:
        size = len(data) + len(chunk)
        # Once the full receipt has arrived, let create validate it and
        # attach its ID to any cancellation or timeout before returning.
        if not buffered and receipt_length != str(size):
            check()
        if size > limit:
            if not response.is_success:
                # Retain the HTTP status without parsing truncated diagnostics.
                return b""
            raise ProtocolError(
                f"Gateway response exceeds {limit // (1024 * 1024)} MiB"
            )
        data.extend(chunk)
    return bytes(data)
