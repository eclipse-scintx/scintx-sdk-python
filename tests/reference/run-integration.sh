#!/usr/bin/env bash
# Copyright (c) 2026 Contributors to the Eclipse Foundation
# SPDX-License-Identifier: EPL-2.0
set -euo pipefail
repo=$(cd "$(dirname "$0")/../.." && pwd)
cd "$repo"
pin=$(python -c 'import json; print(json.load(open("tests/fixtures/m2/manifest.json"))["gateway"])')
[[ "$pin" =~ ^[0-9a-f]{40}$ ]]
scratch="$repo/.reference"
mkdir -p "$scratch"
state=$(mktemp -d "$scratch/run-XXXXXXXX")
gateway_source=${SCINTX_GATEWAY_SOURCE:-"$scratch/gateway"}
if [[ -z "${SCINTX_GATEWAY_SOURCE:-}" ]] && ! git -C "$gateway_source" cat-file -e "$pin^{commit}" 2>/dev/null; then
  git init -q "$gateway_source"
  git -C "$gateway_source" fetch --quiet --depth=1 https://github.com/eclipse-scintx/scintx.git "$pin"
fi
# Build the exact manifest revision even when the supplied checkout has local changes.
git -C "$gateway_source" archive "$pin" | tar -x -C "$state"
(cd "$state" && go build -o scintx ./cmd/scintx)

IFS=$' \r' read -r gateway_port fixture_port < <(python - <<'PY'
import socket
with socket.socket() as gateway, socket.socket() as fixture:
    gateway.bind(("127.0.0.1", 0))
    fixture.bind(("127.0.0.1", 0))
    print(gateway.getsockname()[1], fixture.getsockname()[1])
PY
)
export SCINTX_ADDR="127.0.0.1:$gateway_port"
export SCINTX_BASE_URL="http://$SCINTX_ADDR"
export SCINTX_CONFIG="$state/gateway.yaml" SCINTX_POLICIES_DIR="$state/policies"
export SCINTX_DATABASE_URL=memory SCINTX_BLOB_DIR="$state/blobs"
export FIXTURE_PORT="$fixture_port" SCINTX_REFERENCE_MOCK_URL="http://127.0.0.1:$fixture_port"
export SCINTX_OSV_BASE_URL="$SCINTX_REFERENCE_MOCK_URL" SCINTX_OSSINDEX_BASE_URL="$SCINTX_REFERENCE_MOCK_URL"
export SCINTX_OSSINDEX_USERNAME=reference SCINTX_OSSINDEX_TOKEN=synthetic-fixture
export SCINTX_TOKEN=synthetic-reference-token SCINTX_AUTH_BEARER_TOKEN=synthetic-reference-token
export SCINTX_ALLOW_INSECURE_HTTP=true
python tests/reference/provider_fixtures.py >"$scratch/fixtures.log" 2>&1 &
fixture_pid=$!
gateway_pid=''
cleanup() {
  kill "$fixture_pid" 2>/dev/null || true
  if [[ -n "$gateway_pid" ]]; then kill "$gateway_pid" 2>/dev/null || true; fi
}
trap cleanup EXIT
"$state/scintx" serve >"$scratch/gateway.log" 2>&1 &
gateway_pid=$!
python - <<'PY'
import os
from time import monotonic, sleep
from urllib.request import build_opener, ProxyHandler

local = build_opener(ProxyHandler({}))
for name in ("SCINTX_REFERENCE_MOCK_URL", "SCINTX_BASE_URL"):
    url = os.environ[name] + "/readyz"
    until = monotonic() + 30
    while monotonic() < until:
        try:
            with local.open(url, timeout=2) as response:
                if response.status == 200:
                    break
        except OSError:
            pass
        sleep(0.1)
    else:
        raise RuntimeError(f"{url} did not become ready")
PY
kill -0 "$fixture_pid" "$gateway_pid"
python -m venv "$state/consumer"
consumer="$state/consumer/bin/python"
if [[ -f "$state/consumer/Scripts/python.exe" ]]; then consumer="$state/consumer/Scripts/python.exe"; fi
"$consumer" -m pip install .
"$consumer" -I tests/integration.py
