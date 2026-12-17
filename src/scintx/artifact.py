# Copyright (c) 2026 Contributors to the Eclipse Foundation
# SPDX-License-Identifier: EPL-2.0
"""Artifact inputs, returned metadata and gateway format checks."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any, BinaryIO, NotRequired, TypedDict

from . import _constants
from ._generated_models import SubmissionCreate


class Digest(TypedDict):
    algorithm: str
    value: str


class PurlArtifact(dict[str, str]):
    @property
    def purl(self) -> str:
        return self["purl"]


class DigestArtifact(dict[str, Digest]):
    @classmethod
    def from_hex(cls, value: str) -> DigestArtifact:
        """Build an input from a bare or algorithm-prefixed SHA-256, SHA-384 or SHA-512."""
        prefix, sep, digits = value.strip().lower().rpartition(":")
        algorithm = {
            _constants.SHA256_HEX_LENGTH: "sha256",
            _constants.SHA384_HEX_LENGTH: "sha384",
            _constants.SHA512_HEX_LENGTH: "sha512",
        }.get(len(digits))
        if (
            not algorithm
            or (sep and prefix != algorithm)
            or not re.fullmatch(r"[0-9a-f]+", digits)
        ):
            raise ValueError(
                "Expected a SHA-256, SHA-384 or SHA-512 hexadecimal digest"
            )
        return cls(digest=Digest(algorithm=algorithm, value=digits))

    @property
    def digest(self) -> Digest:
        return self["digest"]


class ContentArtifact(dict[str, Any]):
    @classmethod
    def from_file(
        cls, path: str | Path, *, media_type: str = _constants.DEFAULT_MEDIA_TYPE
    ) -> ContentArtifact:
        """Describe an upload. The SDK opens and closes the file when submitting."""
        source = Path(path)
        return cls(content=source, filename=source.name, media_type=media_type)


# Mapping literals describe the same three artifact inputs as the classes above.
class _PurlInput(TypedDict):
    purl: str


class _DigestInput(TypedDict):
    digest: Digest


class _ContentInput(TypedDict):
    content: bytes | Path | BinaryIO
    filename: NotRequired[str]
    media_type: NotRequired[str]


ArtifactInput = (
    PurlArtifact
    | DigestArtifact
    | ContentArtifact
    | _PurlInput
    | _DigestInput
    | _ContentInput
)


class ContentMetadata(dict[str, Any]):
    """What the gateway measured for an uploaded file."""

    @property
    def sha256(self) -> str:
        return self["sha256"]

    @property
    def size_bytes(self) -> int:
        return self["sizeBytes"]

    @property
    def filename(self) -> str | None:
        return self.get("filename")

    @property
    def media_type(self) -> str | None:
        return self.get("mediaType")


class Artifact(dict[str, Any]):
    @property
    def purl(self) -> str | None:
        return self.get("purl")

    @property
    def submitted_purl(self) -> str | None:
        """The caller's original PURL spelling when the gateway canonicalized it."""
        return self.get("submittedPurl")

    @property
    def digest(self) -> Digest | None:
        """The supplied ``{"algorithm", "value"}`` digest, if the input was a digest."""
        return self.get("digest")

    @property
    def content_meta(self) -> ContentMetadata | None:
        """Upload metadata, if the input was a file."""
        meta = self.get("contentMeta")
        return ContentMetadata(meta) if meta is not None else None


def json_artifact(artifact: dict) -> SubmissionCreate:
    if (
        set(artifact) == {"purl"}
        and isinstance(artifact["purl"], str)
        and artifact["purl"].strip()
    ):
        return {"artifact": {"purl": artifact["purl"]}}
    if set(artifact) != {"digest"}:
        raise ValueError("Specify exactly one nonblank purl, digest, or content")
    digest = artifact["digest"]
    if not isinstance(digest, dict) or set(digest) != {"algorithm", "value"}:
        raise ValueError("digest requires algorithm and value")
    algorithm, value = digest["algorithm"], digest["value"]
    widths = {
        "sha256": _constants.SHA256_HEX_LENGTH,
        "sha384": _constants.SHA384_HEX_LENGTH,
        "sha512": _constants.SHA512_HEX_LENGTH,
    }
    if (
        not isinstance(algorithm, str)
        or algorithm not in widths
        or not isinstance(value, str)
        or len(value) != widths[algorithm]
        or not re.fullmatch(r"[0-9a-fA-F]+", value)
    ):
        raise ValueError("Invalid artifact digest algorithm or hexadecimal value")
    return {"artifact": {"digest": {"algorithm": algorithm, "value": value}}}


def _valid_artifact(value: dict) -> bool:
    """Apply the same one-of and format checks at every artifact location."""
    if len(value.keys() & {"purl", "digest", "contentMeta"}) != 1:
        return False
    if "purl" in value:
        return bool(
            re.match(r"[pP][kK][gG]:/*[a-zA-Z][a-zA-Z0-9.-]*/.+", value["purl"])
        )
    if "submittedPurl" in value:
        return False
    if "contentMeta" in value:
        sha256 = value["contentMeta"]["sha256"]
        return len(sha256) == _constants.SHA256_HEX_LENGTH and bool(
            re.fullmatch(r"[a-fA-F0-9]+", sha256)
        )
    digest = value["digest"]
    width = {
        "sha256": _constants.SHA256_HEX_LENGTH,
        "sha384": _constants.SHA384_HEX_LENGTH,
        "sha512": _constants.SHA512_HEX_LENGTH,
    }.get(digest["algorithm"])
    return (
        bool(digest["algorithm"].strip())
        and (width is None or len(digest["value"]) == width)
        and bool(re.fullmatch(r"[a-fA-F0-9]+", digest["value"]))
    )
