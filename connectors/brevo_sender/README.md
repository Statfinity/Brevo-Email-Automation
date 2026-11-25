# brevo_sender

The Cloud Function that reads BigQuery, picks who to email, logs each send,
and calls Brevo. In-progress; see the repo-root `README.md` for project status.

## Layout

```
connectors/brevo_sender/
├── pyproject.toml          Project definition, dependencies, ruff + pytest config.
├── .python-version         Pinned Python version (3.11).
├── README.md               This file.
├── brevo_sender/
│   ├── __init__.py
│   └── formatters.py       Pure-function formatters (ETA, date, rep, email, FirstName).
├── tests/
│   ├── __init__.py
│   └── test_formatters.py  Unit tests. No network, no BigQuery.
└── sql/                    BigQuery DDL (prod views + test variants + holidays).
```

## Local setup (one-time)

Requires `uv` installed. Open PowerShell in `D:\Nima\Brevo\connectors\brevo_sender\`:

```powershell
uv sync --group dev
```

This creates a `.venv/` and installs pytest + ruff (plus Python 3.11 if uv needs it).

## Day-to-day commands

From `D:\Nima\Brevo\connectors\brevo_sender\`:

```powershell
uv run pytest                      # run all tests
uv run pytest -v                   # verbose
uv run pytest tests/test_formatters.py::test_resolve_rep_active -v  # one test
uv run ruff check                  # lint
uv run ruff format                 # auto-format
```

## What's built so far

- **Formatters** (`brevo_sender/formatters.py`): pure functions used by both flows.
  - `format_eta(eta_raw, window_code)` — builds the ETA string + IsExact flag for templates 1 and 2.
  - `format_date_long(d)` — "Thursday, November 5" format.
  - `first_name_or_there(ordered_by, contact)` — greeting name for quote templates.
  - `resolve_rep(sales_rep_name)` — maps the sales rep to the signature/reply-to, with an inactive/unknown fallback to `info@`.
  - `is_valid_email(email)` — format check that catches blanks and `info@@…`-style typos.

## Next

- `config.py` — env vars + Secret Manager loader for `brevo-api-key`.
- `brevo_client.py` — one `send()` method, retries on 429 / 5xx.
- `candidates.py` — BigQuery → Polars for the reminder and quote views.
- `send_log.py` — append-only writer for the `send_log` table.
- `main.py` — Cloud Function entry point tying everything together.
- `exceptions_report.py` — Cammy's daily exception summary email.
