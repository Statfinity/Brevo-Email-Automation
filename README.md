# Brevo email automation (Nima Power / Danny Thomas Party Rentals)

Automatic emails sent through Brevo for a party rental company:

1. **Reminders** the day before a delivery or pickup.
2. **Quote follow-ups** on day 3, 7, 14 and 30 after a quote is created.

The main handoff is in `brevo_handoff.md` (held separately — ask TL). Current project state, decisions and open items are in `PROJECT_CONTEXT.md`.

## Status

- **Phase 1** (read-only Brevo check): done.
- **Phase 2** (test sends to our own inboxes): done. See `TEST_RESULTS.md`.
- **Next**: build the `brevo-sender` Cloud Function and Cloud Scheduler jobs. BigQuery views for the daily candidate list are started in `sql/`.

## Folder layout

| Path | What it is |
|---|---|
| `probe.py` | Phase 1. Read-only `GET` calls to Brevo (account, senders, templates, etc.). Writes `probe_output/` and `findings_draft.md`. |
| `sandbox_test.py` | Phase 2 steps 2.1 and 2.2. Preview + sandbox send. Sandbox is always on; nothing arrives. Writes `sandbox_output/`. |
| `live_test_send.py` | Phase 2 step 2.3. Real sends to our own test inboxes only (from `TEST_RECIPIENT` in `.env`). Asks `yes` before sending. For reminder templates it sends two ETA variants (window + exact). Writes `live_test_output/`. |
| `double_send_test.py` | Phase 2 step 2.5. Sends the same email twice with the same idempotency key. Brevo rejects the second. Writes `double_send_output/`. |
| `templates.json` | Phase 1 output: template IDs, names, subjects and `{{ params.X }}` variables. |
| `findings_draft.md` | Phase 1 findings note (account, senders, template mapping). |
| `sql/` | BigQuery DDL for the daily candidate list and the sent-emails log. See `sql/README.md`. |
| `.env.example` | Template for `.env`. Copy to `.env` and fill in values. |
| `.gitignore` | Excludes `.env`, `*_output/` folders and `__pycache__/`. |
| `PROJECT_CONTEXT.md` | Project state, client decisions and open items. |
| `TEST_RESULTS.md` | Current pass/fail across the handoff's test stages. |

Output folders (`*_output/`) contain Brevo API responses; they can include our test email addresses. All are gitignored.

## Setup (local)

1. Copy `.env.example` to `.env` and fill in:
   - `BREVO_API_KEY` — from the client's Brevo account.
   - `TEST_RECIPIENT` — comma-separated list of inboxes **our team owns**. Never a customer address.
2. Install Python 3.12+. Only the standard library is used; no `pip install` required.

## Running the scripts

All commands run from `D:\Nima` (the parent folder), so paths are `Brevo\<script>.py`.

```powershell
# Phase 1 - read-only Brevo check (no sends)
python Brevo\probe.py

# Phase 2.1/2.2 - preview + sandbox send (nothing arrives)
python Brevo\sandbox_test.py            # all 6 templates
python Brevo\sandbox_test.py 3 4 5 6    # only quote templates

# Phase 2.3 - real sends to our own inboxes (asks yes first)
python Brevo\live_test_send.py                              # all templates
python Brevo\live_test_send.py 1 2                          # reminders only (window + exact variants)
python Brevo\live_test_send.py 3 4 5 6 --no-rep             # quotes, no-rep version
python Brevo\live_test_send.py 1 3 --to dev.statfinity@gmail.com

# Phase 2.5 - double-send idempotency check
python Brevo\double_send_test.py --to dev.statfinity@gmail.com
```

## Safety rules (short list — full list in handoff doc)

1. Only `POST /smtp/email` is used for sending. The sandbox and live test scripts refuse any other write endpoint in code.
2. Every real send is to a `TEST_RECIPIENT` from `.env` until the client signs off on the pilot. No customer address.
3. `.env` is gitignored. The Brevo key never goes into code, chat, or output files (scripts redact it from saved responses).
4. Scripts ask `yes` before any real send and do not retry.
5. Sandbox header `X-Sib-Sandbox: drop` + idempotency key go inside the request body's `headers` object.

## BigQuery

- Project: `danny-thomas-party-rentals-db`, location `US`.
- Source datasets: `nima_dispatch_dev` (dispatch grid), `POR` (orders, customers, transactions).
- New dataset for this build: `nima_email` (send log + daily candidate views). DDL in `sql/`.

## Open questions tracked in `PROJECT_CONTEXT.md`

See the "Still open" list there. Current blockers for the next build step:

- Contact email source (reminders and quotes).
- Quote age counted in calendar or business days.
