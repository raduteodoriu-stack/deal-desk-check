"""DD-009: the check service n8n calls (DEC-68 A). Standard library only; JSON in, JSON out.

    python -m dealdesk.pipeline.serve --host 127.0.0.1 --port 8765

In Docker it runs as the `dd-check` service next to n8n (n8n/docker-compose.yml) and n8n reaches it at
http://dd-check:8765; nothing is published outside your Mac except 127.0.0.1:8765 for curl.

POST /plan    {"opportunities": <SOQL result>, "links": <SOQL result>}  -> {"work": [...]}
POST /check   one work item + {"contract_text": "..."}                  -> result + Salesforce bodies
POST /error   one work item + {"reason": "..."}                         -> REVIEW check with pipeline_error
GET  /health                                                            -> {"ok": true, ...}

400 = the request can't be checked (n8n does not retry it; it goes to /error). 500 = unexpected error
(n8n retries, 3 tries, then /error). Contract text is never logged; the log line has deal, run, outcome.
"""
from __future__ import annotations

import argparse
import json
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

from .check import CheckError, Engine, check, ledger, live_factory, pipeline_error, plan

MAX_BODY = 2_000_000  # a contract is ~15 KB; anything near this is not a contract


class App:
    def __init__(self, engine: Engine | None = None, *, settings=None, spend_path=None, live=None,
                 use_default_live: bool = True) -> None:
        self.engine = engine or Engine()
        self.settings = settings
        self.spend_path = spend_path
        self.live = live if live is not None or not use_default_live else live_factory(settings)

    def handle(self, method: str, path: str, body: dict[str, Any] | None) -> tuple[int, dict[str, Any]]:
        if method == "GET" and path == "/health":
            return 200, {"ok": True, "rules_version": self.engine.rules.version, "live_llm": self.live is not None}
        if method != "POST" or body is None:
            return 404, {"error": "not found"}
        try:
            if path == "/plan":
                return 200, {"work": plan(body.get("opportunities"), body.get("links"))}
            if path == "/check":
                led = ledger(self.settings) if self.spend_path is None else ledger(self.settings, self.spend_path)
                return 200, check(body, self.engine, ledger=led, live=self.live)
            if path == "/error":
                return 200, pipeline_error(body, str(body.get("reason") or "unknown error")[:200])
        except CheckError as exc:
            return 400, {"error": str(exc)}
        return 404, {"error": "not found"}


def make_handler(app: App):
    class Handler(BaseHTTPRequestHandler):
        def _send(self, status: int, payload: dict[str, Any]) -> None:
            data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self) -> None:  # noqa: N802
            self._send(*app.handle("GET", self.path, None))

        def do_POST(self) -> None:  # noqa: N802
            n = int(self.headers.get("Content-Length") or 0)
            if n > MAX_BODY:
                self._send(413, {"error": "request too large"})
                return
            try:
                body = json.loads(self.rfile.read(n) or b"{}")
            except json.JSONDecodeError:
                self._send(400, {"error": "body is not JSON"})
                return
            try:
                status, payload = app.handle("POST", self.path, body)
            except Exception as exc:  # noqa: BLE001 - reported to n8n, which retries and then parks the deal
                status, payload = 500, {"error": f"{type(exc).__name__}: {exc}"[:300]}
            self._send(status, payload)

        def log_message(self, fmt: str, *args: Any) -> None:  # one line per call, no bodies
            sys.stderr.write(f"{self.address_string()} {fmt % args}\n")

    return Handler


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m dealdesk.pipeline.serve", description=__doc__.split("\n")[0])
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8765)
    args = ap.parse_args(argv)
    app = App()
    print(f"dd-check on http://{args.host}:{args.port} (rules {app.engine.rules.version}, "
          f"live LLM {'on' if app.live else 'off'})", flush=True)
    ThreadingHTTPServer((args.host, args.port), make_handler(app)).serve_forever()
    return 0


if __name__ == "__main__":
    sys.exit(main())
