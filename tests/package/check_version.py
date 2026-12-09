# Copyright (c) 2026 Contributors to the Eclipse Foundation
#
# SPDX-License-Identifier: EPL-2.0
import sys

from scintx import __version__

if __name__ == "__main__":
    expected = sys.argv[1]
    if __version__ != expected:
        raise SystemExit(f"expected {expected}, got {__version__}")
    print(__version__)
