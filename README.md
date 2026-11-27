# Brevo email automation (Nima Power / Danny Thomas Party Rentals)

Automatic emails sent through Brevo for a party rental company:

1. **Reminders** the day before a delivery or pickup.
2. **Quote follow-ups** on day 3, 7, 14 and 30 (business days) after a quote is created.
3. **Exception reports** emailed after each run when there are any failures or non-`dry_run` skips.

The main handoff is in `brevo_handoff.md` (held separately — ask TL). Current project state, decisions and open items are in `PROJECT_CONTEXT.md` (also held separately).

## Status

- **Phase 1** (read-only Brevo check): done.
- **Phase 2** (test sends to our own inboxes): done.
- **BigQuery views**: deployed. See `connectors/brevo_sender/sql/`.
- **`brevo-sender` code**: built. 172 unit tests pass. End-to-end run against test views verified (10 real emails + exception report arrived at the dev inbox with correct content).
- **Retry CF**: `handle_retry_request` entry point ready. Same code as main; max 3 attempts per `send_key` tracked via `send_log`.
- **Stages B and D (handoff)**: blocked on fresh dispatch grid data (`nima_dispatch_dev.dispatch_log_current` stops at 2026-11-08).
- **Next**: re-run B and D against production views when grid data catches up, then deploy to Cloud Functions + Cloud Scheduler.
- See `TEST_RESULTS.md` for the full stage table.

## Folder layout

| Path | What it is |
|---|---|
| `probe.py` | Phase 1. Read-only `GET` calls to Brevo (account, senders, templates, etc.). Writes `probe_output/` and `findings_draft.md`. |
| `sandbox_test.py` | Phase 2 steps 2.1 and 2.2. Preview + sandbox send. Sandbox is always on; nothing arrives. Writes `sandbox_output/`. |
| `live_test_send.py` | Phase 2 step 2.3. Real sends to our own test inboxes only (from `TEST_RECIPIENT` in `.env`). Asks `yes` before sending. For reminder templates it sends two ETA variants (window + exact). Writes `live_test_output/`. |
| `double_send_test.py` | Phase 2 step 2.5. Sends the same email twice with the same idempotency key. Brevo rejects the second. Writes `double_send_output/`. |
| `templates.json` | Phase 1 output: template IDs, names, subjects and `{{ params.X }}` variables. |
| `findings_draft.md` | Phase 1 findings note (account, senders, template mapping). |
| `connectors/brevo_sender/` | The sender application. `pyproject.toml`, source in `brevo_sender/`, tests in `tests/`, SQL in `sql/`. See `connectors/brevo_sender/README.md`. |
| `connectors/brevo_sender/sql/` | BigQuery DDL (send log, candidate views, holidays). See `connectors/brevo_sender/sql/README.md`. |
| `connectors/brevo_sender/sql/test/` | Test variants of the candidate views, backed by inline test data. |
| `.env.example` | Template for `.env`. Copy to `.env` and fill in values. |
| `.gitignore` | Excludes `.env`, `*_output/` folders, `__pycache__/`, `.venv/`. |
| `TEST_RESULTS.md` | Current pass/fail across the handoff's test stages. |

Output folders (`*_output/`) contain Brevo API responses; they can include our test email addresses. All are gitignored.

## Setup (local)

1. Copy `.env.example` to `.env` and fill in:
   - `BREVO_API_KEY` — from the client's Brevo account.
   - `TEST_RECIPIENT` — comma-separated list of inboxes **our team owns**. Never a customer address.
   - `EXCEPTION_RECIPIENT` — (optional) inbox for the exception report emails. Leave unset to disable.
2. Install Python 3.11+.
3. For the Phase 1/2 scripts: no package install needed (standard library only).
4. For `brevo_sender`: install `uv`, then from `connectors/brevo_sender/` run `uv sync --group dev`. See its own README for day-to-day commands.
5. For BigQuery access from your laptop: install the Google Cloud SDK, then:
   ```powershell
   gcloud auth application-default login
   gcloud auth application-default set-quota-project danny-thomas-party-rentals-db
   gcloud config set project danny-thomas-party-rentals-db
   ```

## Running the Phase 1/2 scripts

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

## Running `brevo-sender`

From `D:\Nima\Brevo\connectors\brevo_sender\`:

```powershell
# Unit tests (no network)
uv run pytest

# Dry run against test views (no Brevo call; logs to send_log)
uv run python -m brevo_sender.main --flow reminders --use-test-views --dry-run --env-file ..\..\.env
uv run python -m brevo_sender.main --flow quotes    --use-test-views --dry-run --env-file ..\..\.env

# Real sends against test views (to TEST_RECIPIENT only, plus exception report to EXCEPTION_RECIPIENT)
uv run python -m brevo_sender.main --flow reminders --use-test-views --no-dry-run --env-file ..\..\.env
uv run python -m brevo_sender.main --flow quotes    --use-test-views --no-dry-run --env-file ..\..\.env

# Later, against production views (same commands, drop --use-test-views)
uv run python -m brevo_sender.main --flow reminders --dry-run --env-file ..\..\.env
```

## Safety rules (short list — full list in handoff doc)

1. Only `POST /smtp/email` is used for sending. All scripts and the Brevo client refuse any other write endpoint in code.
2. Every real send is to a `TEST_RECIPIENT` from `.env` until the client signs off on the pilot. No customer address.
3. `.env` is gitignored. The Brevo key never goes into code, chat, or output files (scripts redact it from saved responses).
4. `DRY_RUN=true` is the default. The code requires `--no-dry-run` (or `DRY_RUN=false` in env) to make real calls.
5. Phase 1/2 scripts ask `yes` before any real send and do not retry.
6. `brevo-sender` writes a `PENDING` row to `send_log` before each Brevo call and `SENT`/`FAILED`/`SKIPPED` after, so a rerun never re-sends and a crashed send is visible for human review.
7. After a row has been FAILED `MAX_RETRIES` times (default 3), it is SKIPPED with reason `max_retries_exceeded` and shows up in the exception report instead of being re-attempted.

## BigQuery

- Project: `danny-thomas-party-rentals-db`, location `US`.
- Source datasets: `nima_dispatch_dev` (dispatch grid), `POR` (orders, customers, transactions).
- Build dataset: `nima_email` (send log + candidate views + holidays). DDL in `connectors/brevo_sender/sql/`.

## Cloud Functions (planned)

Two functions deploy from the same source folder with different entry points:

| CF name | Entry point | Scheduler |
|---|---|---|
| `brevo-sender` | `handle_request` | Daily 16:00 PT (reminders), daily 09:30 PT (quotes) |
| `brevo-sender-retry` | `handle_retry_request` | Hourly (both flows) |

Both call the same underlying flow; the separation is operational (different schedules, cleaner Cloud Logging).
