"""Command line:

    python -m consult_ai intake  samples/intake-form.json  --out out/
    python -m consult_ai meeting samples/meeting-notes.md  --out out/
    python -m consult_ai serve   --port 8080
    python -m consult_ai check-config
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import sys
from datetime import date
from pathlib import Path

from .config import ConfigError, load_profile
from .intake import IntakeError, brief_markdown, build_brief
from .llm import LLMError, get_provider
from .meeting import actions_csv, extract, follow_up_email, summary_markdown
from .proposal import build_proposal

DEFAULT_PROFILE = os.getenv("CONSULTANT_PROFILE", "config/consultant.json")


def _profile(path: str):
    p = Path(path)
    if not p.exists() and path == DEFAULT_PROFILE:
        p = Path("config/consultant.example.json")
        print(f"note: {path} not found, using {p}", file=sys.stderr)
    return load_profile(p)


def _write(out: Path, name: str, text: str) -> None:
    out.mkdir(parents=True, exist_ok=True)
    (out / name).write_text(text, encoding="utf-8")
    print(f"wrote {out / name}")


def cmd_intake(args) -> int:
    profile = _profile(args.profile)
    raw = Path(args.form).read_text(encoding="utf-8")
    brief = build_brief(raw, profile, get_provider(args.provider))
    today = date.fromisoformat(args.today) if args.today else None
    out = Path(args.out)
    stem = Path(args.form).stem
    _write(out, f"{stem}.brief.json", json.dumps(brief.to_dict(), indent=2) + "\n")
    _write(out, f"{stem}.brief.md", brief_markdown(brief, profile))
    _write(out, f"{stem}.proposal.md", build_proposal(brief, profile, get_provider(args.provider), today))
    return 0


def cmd_meeting(args) -> int:
    profile = _profile(args.profile)
    notes = Path(args.notes).read_text(encoding="utf-8")
    meeting_date = date.fromisoformat(args.date) if args.date else None
    m = extract(notes, profile, get_provider(args.provider), meeting_date)
    email = follow_up_email(m, profile)
    out = Path(args.out)
    stem = Path(args.notes).stem
    _write(out, f"{stem}.summary.json", json.dumps(m.to_dict(), indent=2) + "\n")
    _write(out, f"{stem}.summary.md", summary_markdown(m))
    _write(out, f"{stem}.actions.csv", actions_csv(m))
    _write(out, f"{stem}.followup-email.txt",
           f"To: {email['to']}\nSubject: {email['subject']}\n\n{email['body']}")
    return 0


def cmd_check(args) -> int:
    profile = load_profile(args.profile)
    print(f"OK: {profile.business}, {len(profile.services)} services")
    provider = os.getenv("LLM_PROVIDER", "offline")
    print(f"LLM_PROVIDER={provider}")
    get_provider()  # raises if the provider is misconfigured
    return 0


def cmd_serve(args) -> int:
    from .server import serve
    serve(_profile(args.profile), host=args.host, port=args.port)
    return 0


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(message)s")
    ap = argparse.ArgumentParser(prog="consult_ai")
    ap.add_argument("--profile", default=DEFAULT_PROFILE, help="consultant profile JSON")
    ap.add_argument("--provider", default=None, help="offline, anthropic or openai (default: $LLM_PROVIDER)")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("intake", help="intake form -> brief + draft proposal")
    p.add_argument("form")
    p.add_argument("--out", default="out")
    p.add_argument("--today", help="date to print on the proposal (YYYY-MM-DD)")
    p.set_defaults(func=cmd_intake)

    p = sub.add_parser("meeting", help="meeting notes -> actions + follow-up email")
    p.add_argument("notes")
    p.add_argument("--out", default="out")
    p.add_argument("--date", help="meeting date if the notes do not say (YYYY-MM-DD)")
    p.set_defaults(func=cmd_meeting)

    p = sub.add_parser("serve", help="webhook server for n8n, Zapier or Make")
    p.add_argument("--host", default="127.0.0.1")
    p.add_argument("--port", type=int, default=8080)
    p.set_defaults(func=cmd_serve)

    p = sub.add_parser("check-config", help="validate the profile and provider settings")
    p.set_defaults(func=cmd_check)

    args = ap.parse_args(argv)
    try:
        return args.func(args)
    except (ConfigError, IntakeError, LLMError, FileNotFoundError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
