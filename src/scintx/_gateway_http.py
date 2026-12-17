# Copyright (c) 2026 Contributors to the Eclipse Foundation
# SPDX-License-Identifier: EPL-2.0
"""HTTP transport, request limits and read retries for the synchronous client."""

from __future__ import annotations

import math
import re
import time
import tomllib
from email.utils import format_datetime, parsedate_to_datetime
from importlib.metadata import version
from pathlib import Path
from threading import Event
from typing import Any, Never
from urllib.parse import urlsplit

import httpx

from . import _constants
from ._gateway_json import Request
from ._limited_body import read_response
from .errors import (
    AmbiguousSubmissionError,
    CancelledError,
    PollTimeoutError,
    RequestTimeoutError,
    TransportError,
)


def _sdk_version() -> str:
    # A source checkout can coexist with stale distribution metadata.
    source = Path(__file__).resolve().parent.parent
    manifest = source.parent / "pyproject.toml"
    if source.name == "src" and manifest.is_file():
        with manifest.open("rb") as stream:
            project = tomllib.load(stream).get("project", {})
        if project.get("name") == "eclipse-scintx-sdk":
            return project["version"]
    return version("eclipse-scintx-sdk")


VERSION = _sdk_version()


def _validate_endpoint(base_url: str, token: str | None, allow_insecure_http: bool):
    u = urlsplit(base_url)
    if token is not None and not re.fullmatch(r"[\x21-\x7e]+", token):
        raise ValueError("Invalid bearer token format")
    if (
        u.scheme not in ("http", "https")
        or not u.netloc
        or u.username is not None
        or u.password is not None
        or "?" in base_url
        or "#" in base_url
    ):
        raise ValueError(
            "base_url must be HTTP(S) without credentials, query or fragment"
        )
    if not isinstance(allow_insecure_http, bool):
        raise ValueError("allow_insecure_http must be a boolean")
    if token and u.scheme != "https" and not allow_insecure_http:
        raise ValueError("Bearer authentication requires HTTPS")


def _retry_delay(value: str | None, default: float) -> float:
    """Decode bounded decimal seconds or a canonical GMT HTTP date."""
    if not value or not value.isascii():
        return default
    if value.isdigit() and len(value) <= _constants.MAX_RETRY_AFTER_DIGITS:
        return float(value)
    try:
        date = parsedate_to_datetime(value)
        if format_datetime(date, usegmt=True) == value:
            return max(0, date.timestamp() - time.time())
    except (ValueError, TypeError, OverflowError, OSError):
        pass
    return default


def _deadline_after(seconds: float) -> float:
    """Never let floating-point addition extend the caller's time budget."""
    start = time.monotonic()
    end = start + seconds
    return math.nextafter(end, start) if end - start > seconds else end


def _failed_before_post(exc: Exception, url: str) -> bool:
    if not isinstance(
        exc, (httpx.ConnectError, httpx.ConnectTimeout, httpx.PoolTimeout)
    ):
        return False
    # HTTPX attaches the gateway request to transport failures. A response
    # hook can fail on its own connection before stream() yields the response.
    try:
        request = exc.request
    except RuntimeError:
        return False
    # The injected client can add default query parameters.
    destination = request.url.copy_with(query=None)
    return request.method == "POST" and destination == httpx.URL(url)


def _raise_transport(
    exc: httpx.RequestError | OSError,
    method: str,
    url: str,
    poll_expired: bool,
    cancel: Event | None,
) -> Never:
    # Cancellation cannot establish that an interrupted POST was never sent.
    if method != "GET" and not _failed_before_post(exc, url):
        raise AmbiguousSubmissionError() from exc
    if cancel and cancel.is_set():
        raise CancelledError() from exc
    if isinstance(exc, httpx.TimeoutException):
        if poll_expired:
            raise PollTimeoutError(None) from exc
        raise RequestTimeoutError() from exc
    # Keep HTTPX's request diagnostics usable without retaining the upload
    # or exposing bearer credentials through the wrapper's request.
    raise TransportError(
        "SCINTX gateway transport failed", request=httpx.Request(method, url)
    ) from exc


class _Transport:
    """Synchronous client. Caller-owned httpx clients remain caller-owned.

    Cancellation Event is checked between calls and in waits; in-flight sync I/O is
    bounded by timeout, not interrupted by Event. Use a short timeout for responsive cancellation.
    """

    def __init__(
        self,
        base_url: str,
        *,
        token: str | None = None,
        allow_insecure_http: bool = _constants.DEFAULT_ALLOW_INSECURE_HTTP,
        timeout: float = _constants.DEFAULT_TIMEOUT_SECONDS,
        upload_timeout: float | None = None,
        max_retries: int = _constants.DEFAULT_MAX_RETRIES,
        http_client: httpx.Client | None = None,
    ):
        _validate_endpoint(base_url, token, allow_insecure_http)
        if upload_timeout is None:
            upload_timeout = timeout
        if (
            isinstance(upload_timeout, bool)
            or isinstance(timeout, bool)
            or isinstance(max_retries, bool)
            or not math.isfinite(upload_timeout)
            or upload_timeout <= 0
            or not math.isfinite(timeout)
            or timeout <= 0
            or not isinstance(max_retries, int)
            or not 0 <= max_retries <= _constants.MAX_RETRIES
        ):
            raise ValueError("Invalid timeout/retry budget")
        self.base_url = base_url.rstrip("/")
        self.token = token
        self.timeout = timeout
        self.upload_timeout = upload_timeout
        self.max_retries = max_retries
        self._own = http_client is None
        self._http = http_client or httpx.Client(follow_redirects=False)

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()

    def close(self):
        if self._own:
            self._http.close()

    @staticmethod
    def _check(
        cancel: Event | None,
        deadline: float | None,
        submission=None,
        *,
        request_end: float | None = None,
    ):
        if cancel and cancel.is_set():
            raise CancelledError(submission=submission)
        now = time.monotonic()
        # A blocking operation can return after both limits. Charge the
        # earlier one, giving the workflow precedence on an exact tie.
        if (
            deadline is not None
            and now >= deadline
            and (request_end is None or deadline <= request_end)
        ):
            raise PollTimeoutError(submission)
        if request_end is not None and now >= request_end:
            raise RequestTimeoutError(submission)

    def _wait(
        self,
        seconds: float,
        cancel: Event | None,
        deadline: float | None,
        *,
        request_end: float | None = None,
    ):
        self._check(cancel, deadline, request_end=request_end)
        wake_at = time.monotonic() + seconds
        if deadline is not None:
            wake_at = min(wake_at, deadline)
        if request_end is not None:
            wake_at = min(wake_at, request_end)
        while (remaining := wake_at - time.monotonic()) > 0:
            if cancel is None:
                time.sleep(remaining)
            elif cancel.wait(remaining):
                break
        self._check(cancel, deadline, request_end=request_end)

    def _request(
        self,
        method: str,
        path: str,
        body: Any = None,
        *,
        cancel: Event | None = None,
        deadline: float | None = None,
        binary: bool = False,
        files: dict | None = None,
        request_end: float | None = None,
        expected_status: int | None = None,
    ) -> Any:
        # Creation starts its request budget before preparing the artifact.
        if request_end is None:
            request_end = _deadline_after(self.timeout)
        request = Request.encode(method, path, body, binary, files, expected_status)
        end = min(deadline, request_end) if deadline is not None else request_end
        # Only reads are retried. A create is sent once, even without a receipt.
        safe = method == "GET"
        retries = self.max_retries if safe else 0
        attempt = 0
        while True:
            self._check(cancel, deadline, request_end=request_end)
            retry = attempt < retries
            delay = min(
                _constants.MAX_RETRY_DELAY_SECONDS,
                _constants.INITIAL_RETRY_DELAY_SECONDS
                * _constants.RETRY_MULTIPLIER**attempt,
            )
            attempt += 1
            try:
                response, content = self._send(
                    request, cancel, deadline, request_end, end
                )
            except (PollTimeoutError, RequestTimeoutError):
                # The SDK's budget errors are also OSErrors via TimeoutError.
                raise
            except (httpx.RequestError, OSError) as exc:
                if (
                    retry
                    and isinstance(exc, httpx.TransportError)
                    and delay < end - time.monotonic()
                ):
                    self._wait(delay, cancel, deadline, request_end=request_end)
                    continue
                _raise_transport(
                    exc, method, self.base_url + path, deadline == end, cancel
                )
            if safe:
                self._check(cancel, deadline, request_end=request_end)
            if retry and response.status_code in _constants.RETRYABLE_READ_STATUSES:
                delay = _retry_delay(response.headers.get("retry-after"), delay)
                if delay < end - time.monotonic():
                    self._wait(delay, cancel, deadline, request_end=request_end)
                    continue
            return request.decode(response, content)

    def _send(
        self, request: Request, cancel, deadline, request_end, end
    ) -> tuple[httpx.Response, bytes]:
        headers = request.headers(VERSION, self.token)
        response = None
        remaining = end - time.monotonic()
        self._check(cancel, deadline, request_end=request_end)
        try:
            with self._http.stream(
                request.method,
                self.base_url + request.path,
                content=request.content,
                files=request.files,
                headers=headers,
                timeout=remaining,
                follow_redirects=False,
            ) as response:
                content = read_response(
                    response,
                    request.expected_status,
                    lambda: self._check(cancel, deadline, request_end=request_end),
                )
        except (CancelledError, PollTimeoutError, RequestTimeoutError) as exc:
            # The upload reader can interrupt a POST after headers were sent.
            if request.method == "POST":
                raise AmbiguousSubmissionError() from exc
            raise
        except (httpx.RequestError, OSError) as exc:
            # Once headers arrived, even a connection error from a custom
            # response stream cannot establish that the POST was unsent.
            if request.method == "POST" and response is not None:
                raise AmbiguousSubmissionError() from exc
            raise
        return response, content
