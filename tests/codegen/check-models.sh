#!/usr/bin/env bash
# Copyright (c) 2026 Contributors to the Eclipse Foundation
# SPDX-License-Identifier: EPL-2.0
# Exercise the verifier on the actual generated models and deliberately broken copies.
set -euo pipefail

if [[ $# -ne 2 ]]; then
    echo 'Usage: bash tests/codegen/check-models.sh SPEC GENERATED_DIR' >&2
    exit 2
fi
root=$(cd "$(dirname "$0")/../.." && pwd)
spec=$(cd "$(dirname "$1")" && pwd)/$(basename "$1")
out=$(cd "$2" && pwd)
models="$out/src/scintx/_generated_models.py"
[[ -f "$spec" && -f "$models" ]] || { echo 'Expected a specification and generated models' >&2; exit 2; }

export SCINTX_SPEC="$spec" SCINTX_MODELS="$models"
export OPENAPI_GENERATOR_JAR
: "${OPENAPI_GENERATOR_JAR:?Set OPENAPI_GENERATOR_JAR}"
python_cmd=${PYTHON:-python}
if ! command -v "$python_cmd" >/dev/null; then python_cmd=python3; fi
args=()
if [[ -n "${JUNIT_XML:-}" ]]; then args+=(--junitxml "$JUNIT_XML"); fi
"$python_cmd" -B -m pytest -q --confcutdir="$root/tests/codegen" \
    "$root/tests/codegen/test_check_models.py" "${args[@]}"
