# Copyright (c) 2026 Contributors to the Eclipse Foundation
# SPDX-License-Identifier: EPL-2.0
"""Synchronous client wiring and gateway probes."""

from __future__ import annotations

from typing import Any

import httpx

from . import _constants
from . import _generated_models as wire
from ._gateway_http import _Transport
from ._generated_operations import GatewayApi
from ._wire_model import matches
from .assessments import Assessments
from .errors import ProtocolError
from .submission import Submission
from .submissions import Submissions


class ScintxClient(_Transport):
    """Synchronous M2 client. Construct once, then reuse it or use a with block."""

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
        super().__init__(
            base_url,
            token=token,
            allow_insecure_http=allow_insecure_http,
            timeout=timeout,
            upload_timeout=upload_timeout,
            max_retries=max_retries,
            http_client=http_client,
        )
        self._api = GatewayApi(self)
        self.submissions = Submissions(self)
        self.assessments = Assessments(self)

    @staticmethod
    def _validate_snapshot(value: Any) -> Submission:
        return Submission._from_wire(value)

    def health(self) -> dict:
        data = self._api.health()
        if not matches(data, wire.Health200Response):
            raise ProtocolError("Invalid health probe response")
        return data

    def ready(self) -> dict:
        data = self._api.ready()
        if not matches(data, wire.Ready200Response):
            raise ProtocolError("Invalid readiness probe response")
        return data
