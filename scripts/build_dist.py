# Copyright (c) 2026 Contributors to the Eclipse Foundation
# SPDX-License-Identifier: EPL-2.0
"""Build the SDK sdist and its wheel with reproducible archive metadata."""

import argparse
import gzip
import os
import subprocess
import sys
import tarfile
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
ZIP_EPOCH = 315532800  # 1980-01-01 UTC, the first date representable in a wheel.


def normalize_sdist(source: Path, target: Path, epoch: int) -> None:
    # The backend currently honors SOURCE_DATE_EPOCH for wheels only.
    with (
        tarfile.open(source, "r:gz") as archive,
        target.open("wb") as output,
        gzip.GzipFile(
            filename="", mode="wb", fileobj=output, mtime=epoch
        ) as compressed,
        tarfile.open(fileobj=compressed, mode="w") as normalized,
    ):
        for member in sorted(archive, key=lambda entry: entry.name):
            if not (member.isfile() or member.isdir()):
                raise ValueError(f"Unexpected source archive entry: {member.name}")
            entry = tarfile.TarInfo(member.name)
            entry.type = member.type
            entry.mtime = epoch
            entry.mode = 0o755 if member.isdir() or member.mode & 0o111 else 0o644
            if member.isdir():
                normalized.addfile(entry)
            else:
                entry.size = member.size
                with archive.extractfile(member) as contents:
                    normalized.addfile(entry, contents)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("-o", "--outdir", type=Path, default=ROOT / "dist")
    parser.add_argument("-n", "--no-isolation", action="store_true")
    args = parser.parse_args()
    epoch = int(os.environ.get("SOURCE_DATE_EPOCH", ZIP_EPOCH))
    if not ZIP_EPOCH <= epoch <= 0xFFFFFFFF:
        parser.error("SOURCE_DATE_EPOCH must fit both ZIP and gzip timestamps")

    output = args.outdir.resolve()
    output.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=output) as temporary:
        staging = Path(temporary)
        # The default build workflow builds the wheel from the sdist.
        command = [sys.executable, "-m", "build", "--outdir", temporary]
        if args.no_isolation:
            command.append("--no-isolation")
        subprocess.run(
            command,
            check=True,
            cwd=ROOT,
            env={**os.environ, "SOURCE_DATE_EPOCH": str(epoch)},
        )
        (sdist,) = staging.glob("*.tar.gz")
        (wheel,) = staging.glob("*.whl")
        normalized = staging / "normalized.tar.gz"
        normalize_sdist(sdist, normalized, epoch)
        normalized.replace(output / sdist.name)
        wheel.replace(output / wheel.name)


if __name__ == "__main__":
    main()
