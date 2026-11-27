# brevo_sender

The Cloud Function that reads BigQuery, picks who to email, logs each send,
emails an exception report if any failures, and calls Brevo.

## Layout

```
connectors/brevo_sender/
├── pyproject.toml              Project definition, deps, ruff + pytest config.
├── uv.lock                     Pinned transitive dependencies (reproducible builds).
├── requirements.txt            Regenerated with `uv export`; Cloud Functions reads this.
├── .python-version             Pinned Python version (3.11).
├── .gcloudignore               Files excluded from Cloud Functions deploy uploads.
├── README.md                   This file.
├── main.py                     Cloud Functions entry-point shim. Exposes handle_request
│                               and handle_retry_request from brevo_sender.main.
├── brevo_sender/
│   ├── __init__.py
│   ├── formatters.py           Pure-function formatters (ETA, date, rep, email, FirstName).
│   ├── config.py               Env + .env + overrides -> Config dataclass.
│   ├── brevo_client.py         Brevo API wrapper (send template + send raw HTML).
│   ├── candidates.py           BigQuery -> Polars for the reminder and quote views.
│   ├── send_log.py             Append-only send_log writer + prior-FAILED lookup.
│   ├── exceptions_report.py    HTML exception report emailer.
│   └── main.py                 Orchestration + CLI + HTTP entry points.
├── tests/                      Unit tests. No network, no BigQuery.
└── sql/                        BigQuery DDL (prod views + test variants + holidays).
```

## Local setup (one-time)

Requires `uv` installed. From `connectors/brevo_sender/`:

```powershell
uv sync --group dev
```

This creates a `.venv/` and installs the runtime deps + pytest + ruff.

## Day-to-day commands

```powershell
uv run pytest                      # all tests (expect 172 passed)
uv run pytest -v                   # verbose
uv run pytest tests/test_exceptions_report.py -v   # a single test file
uv run ruff check                  # lint
uv run ruff format                 # auto-format
```

## Regenerating `requirements.txt`

After any `pyproject.toml` change, update the pinned requirements file for Cloud Functions:

```powershell
uv export --format requirements-txt --no-hashes --no-dev --no-editable -o requirements.txt
```

Commit the updated `requirements.txt`.

## What's built

- **Formatters** — pure functions (ETA, date, FirstName, rep lookup, email validation).
- **Config** — env + `.env` loader with validation. Supports `DRY_RUN`, `TEST_RECIPIENT`, `USE_TEST_VIEWS`, `EXCEPTION_RECIPIENT`, `MAX_RETRIES`, template map, sender identities, BigQuery project/dataset.
- **Brevo client** — `send()` (template) and `send_html()` (inline HTML for exception reports). Retries 429 / 5xx up to 3 times with backoff.
- **Candidates** — reads `reminder_candidates` or `quote_followup_candidates` (or their `_test` variants) into a Polars DataFrame.
- **Send log** — append-only via BigQuery LOAD jobs. `fetch_failed_attempts()` returns `{send_key: count}` for the max-retries guard.
- **Exceptions report** — HTML table of FAILED + non-`dry_run` SKIPPED rows, sent to `EXCEPTION_RECIPIENT` after each run.
- **Orchestration** — `run()` reads candidates, counts prior failures, processes each row (skipping over-the-limit ones with `max_retries_exceeded`), logs, and sends the exception report.
- **HTTP entry points** — `handle_request` (main CF) and `handle_retry_request` (retry CF). Both call the same underlying logic.

## Running locally

```powershell
# Dry run (nothing sent to Brevo; everything logged)
uv run python -m brevo_sender.main --flow reminders --use-test-views --dry-run --env-file ..\..\.env

# Real sends against test views (10 emails to TEST_RECIPIENT + optional exception report)
uv run python -m brevo_sender.main --flow reminders --use-test-views --no-dry-run --env-file ..\..\.env
uv run python -m brevo_sender.main --flow quotes    --use-test-views --no-dry-run --env-file ..\..\.env

# Later, against production views
uv run python -m brevo_sender.main --flow reminders --no-dry-run --env-file ..\..\.env
```

## Deploying to Cloud Functions (reference, not yet run)

Two functions from the same source. Before the first deploy you need: service account email from TL, IAM grants on that SA (bigquery.dataViewer, bigquery.dataEditor on `nima_email`, bigquery.jobUser, secretmanager.secretAccessor), and the `brevo-api-key` secret created in Secret Manager.

```powershell
# Main CF
gcloud functions deploy brevo-sender `
  --gen2 `
  --runtime=python311 `
  --region=us-central1 `
  --source=./connectors/brevo_sender `
  --entry-point=handle_request `
  --service-account=<SA email> `
  --set-secrets="BREVO_API_KEY=brevo-api-key:latest" `
  --set-env-vars="BQ_PROJECT=danny-thomas-party-rentals-db,BQ_DATASET=nima_email,USE_TEST_VIEWS=true,DRY_RUN=true,TEST_RECIPIENT=dev.statfinity@gmail.com,EXCEPTION_RECIPIENT=dev.statfinity@gmail.com" `
  --trigger-http `
  --no-allow-unauthenticated

# Retry CF (same source, different entry point)
gcloud functions deploy brevo-sender-retry `
  --gen2 `
  --runtime=python311 `
  --region=us-central1 `
  --source=./connectors/brevo_sender `
  --entry-point=handle_retry_request `
  --service-account=<SA email> `
  --set-secrets="BREVO_API_KEY=brevo-api-key:latest" `
  --set-env-vars="BQ_PROJECT=danny-thomas-party-rentals-db,BQ_DATASET=nima_email,USE_TEST_VIEWS=true,DRY_RUN=true,TEST_RECIPIENT=dev.statfinity@gmail.com,EXCEPTION_RECIPIENT=dev.statfinity@gmail.com" `
  --trigger-http `
  --no-allow-unauthenticated
```

Cloud Scheduler then hits each CF's URL on the right cadence (daily for main, hourly for retry).
