"""Tiny webhook server (standard library only) so n8n, Zapier or Make can call
the workflows. A form tool posts the intake form; a notes app posts the notes.

POST /intake    JSON form fields       -> {"brief": {...}, "brief_markdown": "...", "proposal_markdown": "..."}
POST /meeting   {"notes": "...", "date": "YYYY-MM-DD"?} -> {"summary": {...}, "email": {...}, "actions_csv": "..."}
GET  /health    -> {"ok": true}

Set WEBHOOK_SECRET and send it as the X-Webhook-Secret header to stop strangers
from using the endpoints. Bind to 127.0.0.1 (the default) unless it sits behind
a reverse proxy with HTTPS.
"""

from __future__ import annotations

import hmac
import json
import logging
import os
from datetime import date
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from .config import ConsultantProfile
from .intake import IntakeError, brief_markdown, build_brief
from .llm import LLMError, get_provider
from .meeting import actions_csv, extract, follow_up_email, summary_markdown
from .proposal import build_proposal

log = logging.getLogger(__name__)
MAX_BODY = 256 * 1024


def make_handler(profile: ConsultantProfile, secret: str | None, provider_name: str | None = None):
    class Handler(BaseHTTPRequestHandler):
        server_version = "consult-ai/0.1"

        def _send(self, status: int, payload: dict) -> None:
            body = json.dumps(payload).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, fmt, *args):  # keep request bodies out of logs
            log.info("%s %s", self.command, self.path)

        def do_GET(self):
            if self.path == "/health":
                return self._send(200, {"ok": True})
            self._send(404, {"error": "not found"})

        def do_POST(self):
            if secret and not hmac.compare_digest(
                self.headers.get("X-Webhook-Secret", ""), secret
            ):
                return self._send(401, {"error": "missing or wrong X-Webhook-Secret"})
            length = int(self.headers.get("Content-Length") or 0)
            if length <= 0 or length > MAX_BODY:
                return self._send(413 if length > MAX_BODY else 400, {"error": "body required, max 256 KB"})
            try:
                data = json.loads(self.rfile.read(length))
                if not isinstance(data, dict):
                    raise ValueError("JSON body must be an object")
            except (ValueError, UnicodeDecodeError) as exc:
                return self._send(400, {"error": f"invalid JSON: {exc}"})
            try:
                provider = get_provider(provider_name)
                if self.path == "/intake":
                    brief = build_brief(data, profile, provider)
                    return self._send(200, {
                        "brief": brief.to_dict(),
                        "brief_markdown": brief_markdown(brief, profile),
                        "proposal_markdown": build_proposal(brief, profile, provider),
                    })
                if self.path == "/meeting":
                    notes = data.get("notes")
                    if not isinstance(notes, str) or not notes.strip():
                        return self._send(400, {"error": "'notes' (string) is required"})
                    when = None
                    if data.get("date"):
                        try:
                            when = date.fromisoformat(str(data["date"]).strip())
                        except ValueError:
                            return self._send(400, {"error": "'date' must be a date like 2026-12-24"})
                    m = extract(notes, profile, provider, when)
                    return self._send(200, {
                        "summary": m.to_dict(),
                        "summary_markdown": summary_markdown(m),
                        "email": follow_up_email(m, profile),
                        "actions_csv": actions_csv(m),
                    })
            except IntakeError as exc:
                return self._send(422, {"error": str(exc)})
            except ValueError as exc:
                return self._send(400, {"error": str(exc)})
            except LLMError as exc:
                return self._send(502, {"error": str(exc)})
            self._send(404, {"error": "not found"})

    return Handler


def serve(profile: ConsultantProfile, host: str = "127.0.0.1", port: int = 8080) -> None:
    secret = os.getenv("WEBHOOK_SECRET") or None
    if not secret:
        print("warning: WEBHOOK_SECRET is not set; anyone who can reach this port can use it")
    httpd = ThreadingHTTPServer((host, port), make_handler(profile, secret))
    print(f"listening on http://{host}:{port}")
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        httpd.server_close()
