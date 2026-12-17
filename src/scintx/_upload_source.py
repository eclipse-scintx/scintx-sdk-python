# Copyright (c) 2026 Contributors to the Eclipse Foundation
# SPDX-License-Identifier: EPL-2.0
"""Multipart upload preparation and bounded reads from caller-owned streams."""

from __future__ import annotations

import re
from contextlib import ExitStack
from io import TextIOBase
from pathlib import Path

from . import _constants
from .errors import UploadSourceError, _UploadReadError


class _UploadReader:
    """One-way reads preserve the caller's position and ownership for multipart encoding."""

    def __init__(self, source, check):
        self.source = source
        self.check = check

    def read(self, size: int) -> bytes:
        self.check()
        try:
            chunk = self.source.read(min(size, 64 * 1024))
            if not isinstance(chunk, bytes):
                raise ValueError("content must be a binary stream")
        except Exception as exc:
            # A source can use its own HTTP connection. Even a timeout
            # here is a source failure, distinct from the gateway transfer.
            raise _UploadReadError(exc) from exc
        # A blocking read can outlast the budget, even when it returns EOF.
        # Stop before HTTPX writes another chunk or the closing boundary.
        self.check()
        return chunk


def multipart_file(artifact, opened: ExitStack, check):
    if set(artifact) - {"content", "filename", "media_type"}:
        raise ValueError(
            "Content is a single artifact and accepts only filename and media_type"
        )
    body = artifact["content"]
    name = artifact.get("filename")
    if isinstance(body, Path):
        if name is None:
            name = body.name
        try:
            body = opened.enter_context(body.open("rb"))
        except OSError as exc:
            raise UploadSourceError() from exc
    if not isinstance(body, bytes):
        if isinstance(body, TextIOBase) or not callable(getattr(body, "read", None)):
            raise ValueError("content must be bytes, a Path, or a binary stream")
        if name is None and isinstance(getattr(body, "name", None), str):
            name = Path(body.name).name
        body = _UploadReader(body, check)
    if name is None:
        name = _constants.DEFAULT_FILENAME
    if (
        not isinstance(name, str)
        or not name.strip()
        or name in (".", "..")
        # HTTPX escapes a quote as %22 in the multipart filename parameter.
        or len(name.replace('"', "%22").encode("utf-8")) > _constants.MAX_FILENAME_BYTES
        or re.search(r"[\\/\x00-\x1f\x7f-\x9f]", name)
    ):
        raise ValueError("Invalid multipart filename")
    media = artifact.get("media_type", _constants.DEFAULT_MEDIA_TYPE)
    token = r"[!#$%&'*+.^_`|~a-zA-Z0-9-]+"
    if (
        not isinstance(media, str)
        or len(media.encode("utf-8")) > _constants.MAX_MEDIA_TYPE_BYTES
        or not re.fullmatch(rf"{token}/{token}(?:;[ -~]+)?", media)
    ):
        raise ValueError("Invalid multipart media_type")
    return {"content": (name, body, media)}
