# Copyright (c) 2026 Contributors to the Eclipse Foundation
#
# SPDX-License-Identifier: EPL-2.0
from importlib.metadata import version

import scintx


def test_public_version_is_the_scaffold_version() -> None:
    assert scintx.__version__ == "0.0.1"


def test_public_version_matches_package_metadata() -> None:
    assert scintx.__version__ == version("eclipse-scintx-sdk")
