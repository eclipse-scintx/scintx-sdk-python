# Copyright (c) 2026 Contributors to the Eclipse Foundation
# SPDX-License-Identifier: EPL-2.0
"""Replay the reference OSV and OSS Index HTTP exchanges for the eight SDK cases."""

import json
import os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Lock
from urllib.parse import urlsplit

exchanges = json.loads(
    (
        Path(__file__).resolve().parents[2]
        / "tests/fixtures/m2/provider-exchanges.json"
    ).read_text(encoding="utf-8")
)
calls = {"osv": 0, "ossindex": 0, "unmatched": 0}
lock = Lock()


class Provider(BaseHTTPRequestHandler):
    def replay(self):
        route = urlsplit(self.path)
        length = int(self.headers.get("Content-Length", 0))
        request = json.loads(self.rfile.read(length)) if length else None
        if route.path == "/readyz" and self.command == "GET":
            payload, status = {"status": "ok"}, 200
        elif route.path == "/counts" and self.command == "GET":
            with lock:
                payload, status = dict(calls), 200
        else:
            match = next(
                (
                    r
                    for r in exchanges
                    if r["method"] == self.command
                    and r["path"] == route.path
                    and r["query"] == route.query
                    and r["body"] == request
                ),
                None,
            )
            payload, status = (
                (match["response"], match["status"])
                if match
                else ({"error": "unknown fixture request"}, 404)
            )
            with lock:
                calls[match["provider"] if match else "unmatched"] += 1
        data = json.dumps(payload).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    do_GET = do_POST = replay


if __name__ == "__main__":
    ThreadingHTTPServer(
        ("127.0.0.1", int(os.environ.get("FIXTURE_PORT", "18090"))), Provider
    ).serve_forever()
