"""Runtime config for the brevo-sender program.

Reads environment variables, falling back to an optional .env file. The
caller (main.py, tests, CLI) passes which .env to use; this module never
guesses a path.

In the cloud, BREVO_API_KEY will come from Secret Manager (added later).
Locally, it comes from .env at the Brevo/ root.
"""

from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass, field
from pathlib import Path


class ConfigError(ValueError):
    """Required config missing or malformed."""


# Defaults are what the program uses when the env var is absent.
# Non-secret and matching client-approved values; safe to live in code.

DEFAULT_REMINDER_SENDER_EMAIL = "marketing@dannythomaspartyrentals.com"
DEFAULT_REMINDER_SENDER_NAME  = "Danny Thomas Party Rentals"
DEFAULT_REMINDER_REPLY_TO     = "info@dannythomaspartyrentals.com"

DEFAULT_QUOTE_SENDER_EMAIL    = "info@dannythomaspartyrentals.com"

DEFAULT_BQ_PROJECT = "danny-thomas-party-rentals-db"
DEFAULT_BQ_DATASET = "nima_email"

DEFAULT_TEMPLATE_MAP: dict[str, int] = {
    "DELIVERY":  1,
    "PICKUP":    2,
    "QUOTE:D3":  3,
    "QUOTE:D7":  4,
    "QUOTE:D14": 5,
    "QUOTE:D30": 6,
}

VALID_FLOWS = frozenset({"reminders", "quotes"})
_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


@dataclass(frozen=True)
class Config:
    brevo_api_key: str
    flow: str
    dry_run: bool
    test_recipients: tuple[str, ...]

    reminder_sender_email: str
    reminder_sender_name: str
    reminder_reply_to: str
    quote_sender_email: str

    template_map: dict[str, int] = field(default_factory=lambda: dict(DEFAULT_TEMPLATE_MAP))

    bq_project: str = DEFAULT_BQ_PROJECT
    bq_dataset: str = DEFAULT_BQ_DATASET

    # When true, candidates.py reads the *_test views (inline fake data),
    # not the production views. Useful for local dev before grid data is live.
    # Flip to false (or remove the env var) once the production views return rows.
    use_test_views: bool = False

    # If set, exception reports (list of failures + skips except dry_run) are
    # emailed to this address at the end of each run. Leave unset to disable.
    exception_recipient: str | None = None

    # Max total attempts per send_key before giving up. "3" = 1 original + 2 retries.
    # When the number of prior FAILED rows for a send_key reaches this, the row
    # is SKIPPED with reason "max_retries_exceeded" and shows up in the exception
    # report but is not re-attempted.
    max_retries: int = 3


def load_config(
    *,
    env_file: Path | None = None,
    flow: str | None = None,
    overrides: dict[str, str] | None = None,
) -> Config:
    """Build the Config.

    Precedence (highest wins):
      1. `overrides` (test hook, CLI flag)
      2. OS environment variables
      3. `env_file` contents, if provided
      4. Hardcoded defaults

    `flow` (if given) overrides the FLOW env var.
    """
    file_values = _read_env_file(env_file) if env_file else {}
    overrides = overrides or {}

    get = lambda key, default=None: overrides.get(key) or os.environ.get(key) or file_values.get(key) or default

    brevo_api_key = get("BREVO_API_KEY")
    if not brevo_api_key:
        raise ConfigError("BREVO_API_KEY not set")

    flow_value = (flow or get("FLOW") or "").strip()
    if flow_value not in VALID_FLOWS:
        raise ConfigError(f"FLOW must be one of {sorted(VALID_FLOWS)}; got {flow_value!r}")

    dry_run = _parse_bool(get("DRY_RUN"), default=True)

    recipients_raw = get("TEST_RECIPIENT", "")
    recipients = tuple(r.strip() for r in recipients_raw.split(",") if r.strip())
    bad = [r for r in recipients if not _EMAIL_RE.fullmatch(r)]
    if bad:
        raise ConfigError(f"TEST_RECIPIENT has invalid addresses: {bad}")
    if len({r.lower() for r in recipients}) != len(recipients):
        raise ConfigError("TEST_RECIPIENT lists the same address twice")
    if not dry_run and not recipients:
        # Belt and braces: if we're actually sending, we require at least one
        # test inbox (safety rule 6). The real recipient is replaced with
        # a TEST_RECIPIENT until pilot sign-off.
        raise ConfigError("TEST_RECIPIENT required when DRY_RUN=false")

    template_map_raw = get("TEMPLATE_MAP")
    if template_map_raw:
        try:
            template_map = {str(k): int(v) for k, v in json.loads(template_map_raw).items()}
        except (json.JSONDecodeError, ValueError, TypeError) as e:
            raise ConfigError(f"TEMPLATE_MAP must be a JSON object of key->int: {e}") from None
    else:
        template_map = dict(DEFAULT_TEMPLATE_MAP)

    use_test_views = _parse_bool(get("USE_TEST_VIEWS"), default=False)

    exception_recipient = get("EXCEPTION_RECIPIENT")
    if exception_recipient:
        exception_recipient = exception_recipient.strip()
        if not _EMAIL_RE.fullmatch(exception_recipient):
            raise ConfigError(f"EXCEPTION_RECIPIENT is not a valid email: {exception_recipient!r}")

    max_retries_raw = get("MAX_RETRIES")
    if max_retries_raw:
        try:
            max_retries = int(max_retries_raw)
        except ValueError as e:
            raise ConfigError(f"MAX_RETRIES must be an integer, got {max_retries_raw!r}") from None
        if max_retries < 1:
            raise ConfigError(f"MAX_RETRIES must be >= 1, got {max_retries}")
    else:
        max_retries = 3

    return Config(
        brevo_api_key=brevo_api_key.strip(),
        flow=flow_value,
        dry_run=dry_run,
        test_recipients=recipients,
        reminder_sender_email=get("REMINDER_SENDER_EMAIL", DEFAULT_REMINDER_SENDER_EMAIL),
        reminder_sender_name=get("REMINDER_SENDER_NAME",  DEFAULT_REMINDER_SENDER_NAME),
        reminder_reply_to=get("REMINDER_REPLY_TO",        DEFAULT_REMINDER_REPLY_TO),
        quote_sender_email=get("QUOTE_SENDER_EMAIL",      DEFAULT_QUOTE_SENDER_EMAIL),
        template_map=template_map,
        bq_project=get("BQ_PROJECT", DEFAULT_BQ_PROJECT),
        bq_dataset=get("BQ_DATASET", DEFAULT_BQ_DATASET),
        use_test_views=use_test_views,
        exception_recipient=exception_recipient,
        max_retries=max_retries,
    )


# -- internals ---------------------------------------------------------------

def _read_env_file(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    if not path.exists():
        return values
    for line in path.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        values[k.strip()] = v.strip().strip('"').strip("'")
    return values


def _parse_bool(val: str | None, *, default: bool) -> bool:
    if val is None or (isinstance(val, str) and not val.strip()):
        return default
    v = val.strip().lower()
    if v in {"true", "1", "yes", "y", "on"}:
        return True
    if v in {"false", "0", "no", "n", "off"}:
        return False
    raise ConfigError(f"invalid boolean: {val!r}")
