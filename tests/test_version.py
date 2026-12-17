# Copyright (c) 2026 Contributors to the Eclipse Foundation
# SPDX-License-Identifier: EPL-2.0
import tomllib
from importlib.metadata import version
from pathlib import Path

import scintx


def test_version_matches_distribution_metadata() -> None:
    root = Path(__file__).resolve().parents[1]
    with (root / "pyproject.toml").open("rb") as manifest:
        package = tomllib.load(manifest)["project"]
    assert scintx.__version__ == scintx.VERSION == package["version"]
    if Path(scintx.__file__).resolve().parent != root / "src" / "scintx":
        assert version(package["name"]) == package["version"]
