#!/usr/bin/env bash
# Copyright (c) 2026 Contributors to the Eclipse Foundation
# SPDX-License-Identifier: EPL-2.0
# Generate into a clean directory. Only the SDK's two selected outputs are installed.
set -euo pipefail

root=$(cd "$(dirname "$0")/.." && pwd)
dest=$root
check=false
spec=
jar=${OPENAPI_GENERATOR_JAR:-}
usage() {
    echo 'Usage: bash scripts/generate.sh --spec FILE [--jar FILE] [--check] [--output-dir DIR]'
}
while (($#)); do
    case "$1" in
        --spec) spec=${2:?Missing specification}; shift 2 ;;
        --jar) jar=${2:?Missing generator JAR}; shift 2 ;;
        --output-dir) dest=${2:?Missing output directory}; shift 2 ;;
        --check) check=true; shift ;;
        --help) usage; exit 0 ;;
        *) usage >&2; exit 2 ;;
    esac
done
[[ -f "$spec" && -f "$jar" ]] || { usage >&2; exit 2; }

tmp=$(mktemp -d)
trap 'rm -rf -- "$tmp"' EXIT
# Verify both inputs before executing any generator code. Git may check out CRLF.
cp "$jar" "$tmp/openapi-generator-cli-7.28.0.jar"
sed 's/\r$//' "$spec" > "$tmp/scintx.openapi.yaml"
if command -v sha256sum >/dev/null; then
    (cd "$tmp" && sha256sum -c "$root/codegen/inputs.sha256")
else
    (cd "$tmp" && shasum -a 256 -c "$root/codegen/inputs.sha256")
fi

(
    cd "$root"
    java -Dfile.encoding=UTF-8 -Duser.language=en -Duser.country=US \
        -jar "$tmp/openapi-generator-cli-7.28.0.jar" generate \
        -c openapi-generator.json -i "$tmp/scintx.openapi.yaml" -o "$tmp/out"
)

files=(
    src/scintx/_generated_operations.py
    src/scintx/_generated_models.py
)
for file in "${files[@]}"; do
    [[ -s "$tmp/out/$file" ]] || { echo "Generator did not produce $file" >&2; exit 1; }
    sed 's/\r$//' "$tmp/out/$file" > "$tmp/$(basename "$file")"
done

# Inspect the generated types before replacing either installed file.
python_cmd=${PYTHON:-python}
if ! command -v "$python_cmd" >/dev/null; then python_cmd=python3; fi
"$python_cmd" -IB "$root/codegen/check_models.py" "$tmp/scintx.openapi.yaml" "$tmp/_generated_models.py"

for file in "${files[@]}"; do
    generated="$tmp/$(basename "$file")"
    if $check; then
        cmp -s "$generated" "$dest/$file" || { echo "Regenerate $file" >&2; exit 1; }
    else
        mkdir -p "$dest/$(dirname "$file")"
        cp "$generated" "$dest/$file"
    fi
done
