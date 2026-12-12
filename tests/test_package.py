# Copyright (c) 2026 Contributors to the Eclipse Foundation
# SPDX-License-Identifier: EPL-2.0
from importlib.metadata import version

import scintx


def test_version_matches_distribution_metadata() -> None:
    assert scintx.__version__ == scintx.VERSION == version("eclipse-scintx-sdk")
