# Copyright (c) 2026 Contributors to the Eclipse Foundation
# SPDX-License-Identifier: EPL-2.0
"""Encode a gateway request once and interpret its final HTTP response."""

from __future__ import annotations

import json
import math
from dataclasses import dataclass
from typing import Any

import httpx

from . import _constants
from .errors import HttpStatusError, ProtocolError


def _finite_number(token: str) -> float:
    # The standard decoder accepts NaN and infinities, including overflows.
    value = float(token)
    if not math.isfinite(value):
        raise ValueError("Non-finite JSON number")
    return value


@dataclass(frozen=True)
class Request:
    method: str
    path: str
    content: bytes | None
    content_type: str | None
    files: dict | None
    expected_status: int | None

    @classmethod
    def encode(cls, method, path, body, binary, files, expected_status) -> Request:
        if binary:
            content = body
            content_type = _constants.DEFAULT_MEDIA_TYPE
        elif body is not None:
            content = json.dumps(body, separators=(",", ":")).encode()
            content_type = _constants.JSON_MEDIA_TYPE
        else:
            content = None
            content_type = None
        return cls(method, path, content or None, content_type, files, expected_status)

    def headers(self, version: str, token: str | None) -> dict[str, str]:
        headers = {
            "Accept": _constants.JSON_MEDIA_TYPE,
            "Accept-Encoding": "identity",
            "User-Agent": "scintx-python/" + version,
        }
        if self.content_type:
            headers["Content-Type"] = self.content_type
        if token:
            headers["Authorization"] = "Bearer " + token
        return headers

    def decode(self, response: httpx.Response, content: bytes) -> Any:
        text = ""
        try:
            text = content.decode("utf-8")
            data = (
                json.loads(
                    text, parse_constant=_finite_number, parse_float=_finite_number
                )
                if text
                else None
            )
        except (ValueError, RecursionError):
            if response.is_success:
                raise ProtocolError("SCINTX returned malformed JSON") from None
            data = None
        if not response.is_success:
            if not isinstance(data, dict) or not isinstance(data.get("title"), str):
                data = {
                    "title": _constants.DEFAULT_PROBLEM_TITLE,
                    "status": response.status_code,
                }
                # Oversized error bodies are discarded before decoding.
                if text:
                    data["detail"] = text
            raise HttpStatusError(
                response.status_code,
                data,
                self.method,
                self.path,
                response.headers.get("retry-after"),
            )
        if self.expected_status is None:
            return data
        if response.status_code != self.expected_status:
            raise ProtocolError(
                f"Expected HTTP {self.expected_status}, received {response.status_code}"
            )
        return data, response.headers.get("location")
