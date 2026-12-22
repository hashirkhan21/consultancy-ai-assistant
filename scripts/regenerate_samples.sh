#!/usr/bin/env sh
# Rebuild samples/output in offline mode with fixed dates, so the files only
# change when the code changes.
set -e
cd "$(dirname "$0")/.."
export LLM_PROVIDER=offline
python -m consult_ai --profile config/consultant.example.json intake samples/intake-form.json --out samples/output --today 2026-12-19
python -m consult_ai --profile config/consultant.example.json intake samples/intake-pasted.txt --out samples/output --today 2026-12-19
python -m consult_ai --profile config/consultant.example.json meeting samples/meeting-notes.md --out samples/output
