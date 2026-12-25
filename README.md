# Consultancy AI Assistant

[![tests](https://github.com/hashirkhan21/consultancy-ai-assistant/actions/workflows/tests.yml/badge.svg)](https://github.com/hashirkhan21/consultancy-ai-assistant/actions/workflows/tests.yml)

Two jobs that eat a solo consultant's week, turned into repeatable workflows:

1. **Client intake form → structured brief → draft proposal.** Reads a form export (Typeform, Google Forms, Tally, or pasted text), writes a one-page brief with fit score, risks and the questions to ask on the discovery call, then drafts a proposal from *your* services, phases and prices.
2. **Meeting notes → action items → follow-up email draft.** Pulls decisions, owners, due dates and open questions out of rough notes, exports the actions as CSV for Asana, Trello, ClickUp or a sheet, and writes the follow-up email for you to check and send.

It runs offline with rule-based extraction, or with your own Claude or OpenAI key for messy free-text notes. Nothing is ever sent to a client automatically: every output is a draft.

## See it first

Real output from the sample files (all fictional), produced by `scripts/regenerate_samples.sh`:

| Input | Output |
|---|---|
| [samples/intake-form.json](samples/intake-form.json) | [brief](samples/output/intake-form.brief.md) · [draft proposal](samples/output/intake-form.proposal.md) |
| [samples/intake-pasted.txt](samples/intake-pasted.txt) (a thin form) | [brief with discovery questions](samples/output/intake-pasted.brief.md) · [proposal](samples/output/intake-pasted.proposal.md) |
| [samples/meeting-notes.md](samples/meeting-notes.md) | [summary](samples/output/meeting-notes.summary.md) · [actions CSV](samples/output/meeting-notes.actions.csv) · [follow-up email](samples/output/meeting-notes.followup-email.txt) |

From the meeting sample, the follow-up email starts:

```
Hi Priya,

Thanks for your time on Thursday 17 December. Here's a short summary so we're working from the same list.

What we agreed:
- Start with customer onboarding, invoicing can wait
- Keep the booking system, no new software this quarter

Next steps from me:
- Map the current onboarding process and share it (by Tue 12 Jan)
- Send the scoped proposal (by Fri 18 Dec)

Next steps from your side:
- Priya: send the current onboarding checklist (by Fri 18 Dec)
- Tom: get Alex read-only access to the booking system (by Mon 21 Dec)
- Share three example customer files (by Fri 8 Jan). Who on your side will take this?
```

## Design choices that matter for client work

- **Prices only come from your profile.** Service names, phases, weeks and fees live in `config/consultant.json`. A model can rewrite the "your situation" paragraph, but it never writes the investment section, so a draft cannot quote a number you didn't set.
- **Numbers and dates are computed by code.** Budget ranges ("£3,000 - £5k"), timelines ("within 6 weeks") and due dates ("by Friday", "12 Jan", "next week") are parsed relative to the meeting date. If a phrase can't be resolved, it is kept as written instead of guessed. A budget in another currency from your profile (for example "PKR 500,000" when you price in £) is not compared with your prices; the brief says so and asks you to confirm the figure.
- **Owners must be in the meeting.** An action is only assigned to someone on the attendee list; anything else stays a note or shows as "who on your side will take this?".
- **The model is optional and can fail safely.** If the API is down, rate-limited, refuses, or returns JSON that doesn't match the schema, the workflow keeps the offline result and marks it `offline (model step failed)`.
- **You own everything.** It runs on your machine with your own API key. No database, no third-party service in the middle.

## Quick start (offline, no installs)

Python 3.11 or newer.

```bash
cp config/consultant.example.json config/consultant.json   # then edit: your services and prices
python -m consult_ai intake  samples/intake-form.json  --out out/
python -m consult_ai meeting samples/meeting-notes.md --out out/
```

## Using Claude or OpenAI

Turn the model step on when your notes are free text rather than bullet points.

```bash
pip install anthropic
ant auth login   # or set ANTHROPIC_API_KEY, ant CLI: https://platform.claude.com/docs/en/cli-sdks-libraries/cli/quickstart
LLM_PROVIDER=anthropic python -m consult_ai meeting my-notes.md --out out/
```

Defaults to `claude-opus-5-6` at medium effort (`ANTHROPIC_MODEL`, `ANTHROPIC_EFFORT` to change). Requests use structured outputs with a JSON schema, and server-side fallback if a request is declined. Claude Opus 5.6 needs 30-day data retention on your Anthropic account.

```bash
pip install openai
OPENAI_API_KEY=... OPENAI_MODEL=<your model> LLM_PROVIDER=openai python -m consult_ai intake form.json
```

`python -m consult_ai check-config` validates your profile and provider settings before a real run.

## Connecting it to n8n, Zapier or Make

`python -m consult_ai serve` starts a small webhook server (standard library only):

| Endpoint | Body | Returns |
|---|---|---|
| `POST /intake` | the form fields as JSON | `brief`, `brief_markdown`, `proposal_markdown` |
| `POST /meeting` | `{"notes": "...", "date": "YYYY-MM-DD"}` | `summary`, `email` (`to`, `subject`, `body`), `actions_csv` |
| `GET /health` | | `{"ok": true}` |

Set `WEBHOOK_SECRET` and send it as the `X-Webhook-Secret` header. A typical flow: form submission → HTTP Request to `/intake` → create a Google Doc from `proposal_markdown` → notify you. See [docs/automation-setup.md](docs/automation-setup.md).

### Run with Docker

```bash
cp .env.example .env   # then fill it in
docker build -t consult-ai .
docker run --env-file .env -p 8080:8080 consult-ai
```

## Make it yours

- **Services and prices:** `config/consultant.json` (`keywords` decide which service a form matches).
- **Form questions:** `FIELD_ALIASES` in `consult_ai/intake.py` maps the many ways forms label a question ("What do you need help with?", "Main challenge") to one field. Unknown fields are kept as notes, not dropped.
- **Fit scoring and risks:** `_score_fit` and `_risks` in `consult_ai/intake.py` are short and meant to be edited.

## Tests

```bash
pip install -r requirements-dev.txt
pytest -q        # 100 tests
ruff check .
```

The tests cover the parsers, both workflows, the model path (with a stubbed provider and a stubbed Claude client: accepted output, invalid service, empty fields, refusals, connection errors), the webhook server and the CLI, and they check that `samples/output` matches what the code produces.

## What has and hasn't been tested

- Offline mode: everything above, including the sample outputs.
- Model mode: tested with stubs only. It has **not** been run against the live Claude or OpenAI APIs from this repo.
- The n8n/Zapier/Make steps in the docs describe standard HTTP Request and webhook nodes; they haven't been imported into a live account here.

## Layout

```
consult_ai/
  intake.py     form -> ClientBrief (offline rules + optional model)
  proposal.py   ClientBrief -> draft proposal (prices from the profile)
  meeting.py    notes -> decisions, actions, questions, email, CSV
  textparse.py  money, timeline and due-date parsing
  llm.py        optional Claude / OpenAI providers
  server.py     webhook server
  config.py     consultant profile loading and validation
config/         example consultant profile
samples/        fictional inputs and real outputs
tests/          pytest suite
```
