# Wiring it into your existing tools

The assistant runs as a small webhook server next to whatever you already use.
These steps use standard webhook and HTTP Request nodes. They have not been
imported into a live n8n, Zapier or Make account from this repo, so treat them
as a starting point.

## 1. Run the server

```bash
export WEBHOOK_SECRET=$(python -c "import secrets; print(secrets.token_hex(16))")
export CONSULTANT_PROFILE=config/consultant.json
python -m consult_ai serve --host 127.0.0.1 --port 8080
```

Keep it on `127.0.0.1` if n8n runs on the same machine. If it must be reachable
from n8n Cloud or Zapier, put it behind a reverse proxy with HTTPS (Caddy,
Nginx, Cloudflare Tunnel) and keep the secret.

## 2. Intake form → brief and draft proposal

1. **Trigger:** your form tool's "new submission" trigger (Typeform, Tally,
   Google Forms via Sheets, Jotform).
2. **HTTP Request:** `POST https://<your-host>/intake`, JSON body = the
   submission's question/answer pairs, header `X-Webhook-Secret`.
3. **Google Docs / Notion:** create a document from `proposal_markdown`, titled
   with `brief.company`.
4. **Notify yourself** (email, Slack) with `brief.fit.level`, `brief.fit.score`
   and `brief.missing_info`, so you know which calls to prioritise.

Form labels don't need renaming: common wordings are mapped automatically,
and anything unrecognised is kept in the brief's notes.

## 3. Meeting notes → actions and follow-up email

1. **Trigger:** a new note in a folder (Google Drive, Notion database, or a
   transcript from your call recorder).
2. **HTTP Request:** `POST https://<your-host>/meeting` with
   `{"notes": "<note text>", "date": "<meeting date>"}`.
3. **Gmail / Outlook: create draft** (not send) with `email.subject` and
   `email.body`. You review and send it yourself.
4. **Tasks:** loop over `summary.actions` and create tasks in Asana, Trello or
   ClickUp, or append `actions_csv` rows to a Google Sheet.

## Notes format that works best offline

Rule-based extraction is reliable when notes follow a light pattern. With
`LLM_PROVIDER` set, free text works too.

```
Meeting: Discovery call, Client name
Date: 2026-12-17
Attendees: Priya Shah (Client), Tom Reid (Client), Alex Morgan

- Decision: start with onboarding
- Priya to send the checklist by Friday
- Alex will map the process by 12 Jan
- Action: share three example files, by 8 Jan
- Question: does finance sign off over £5k?
- Next meeting: 14 Jan, 10am
```
