"""Tests for the config loader.

The loader reads from overrides > os.environ > .env file > defaults. Tests
use the `overrides` and `env_file` arguments so they don't touch the real
environment.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from brevo_sender.config import (
    DEFAULT_QUOTE_SENDER_EMAIL,
    DEFAULT_REMINDER_REPLY_TO,
    DEFAULT_REMINDER_SENDER_EMAIL,
    DEFAULT_REMINDER_SENDER_NAME,
    DEFAULT_TEMPLATE_MAP,
    ConfigError,
    load_config,
)


def _minimal_env(flow: str = "reminders", **extra: str) -> dict[str, str]:
    """A dict of the smallest set of values that produces a valid Config."""
    return {
        "BREVO_API_KEY": "xkeysib-test",
        "FLOW": flow,
        **extra,
    }


# -- Happy paths -------------------------------------------------------------

def test_minimal_reminders_config_uses_defaults():
    cfg = load_config(overrides=_minimal_env())

    assert cfg.brevo_api_key == "xkeysib-test"
    assert cfg.flow == "reminders"
    assert cfg.dry_run is True                     # default
    assert cfg.test_recipients == ()
    assert cfg.reminder_sender_email == DEFAULT_REMINDER_SENDER_EMAIL
    assert cfg.reminder_sender_name  == DEFAULT_REMINDER_SENDER_NAME
    assert cfg.reminder_reply_to     == DEFAULT_REMINDER_REPLY_TO
    assert cfg.quote_sender_email    == DEFAULT_QUOTE_SENDER_EMAIL
    assert cfg.template_map == DEFAULT_TEMPLATE_MAP


def test_minimal_quotes_config():
    cfg = load_config(overrides=_minimal_env(flow="quotes"))
    assert cfg.flow == "quotes"


def test_flow_argument_overrides_flow_env():
    cfg = load_config(
        overrides=_minimal_env(flow="reminders"),
        flow="quotes",
    )
    assert cfg.flow == "quotes"


def test_test_recipients_parsed_and_lowercased_check():
    cfg = load_config(overrides=_minimal_env(
        TEST_RECIPIENT="  alice@team.com , bob@team.com,,  charlie@team.com  ",
    ))
    assert cfg.test_recipients == ("alice@team.com", "bob@team.com", "charlie@team.com")


def test_template_map_from_json_env_overrides_default():
    cfg = load_config(overrides=_minimal_env(
        TEMPLATE_MAP='{"DELIVERY": 101, "PICKUP": 102, "QUOTE:D3": 103}',
    ))
    assert cfg.template_map == {"DELIVERY": 101, "PICKUP": 102, "QUOTE:D3": 103}


def test_dry_run_env_values():
    # Must provide TEST_RECIPIENT whenever DRY_RUN=false; include it always
    # so this test focuses on the boolean parse.
    for val, expected in [("true", True), ("false", False),
                          ("1", True), ("0", False),
                          ("YES", True), ("no", False),
                          ("on", True), ("Off", False)]:
        cfg = load_config(overrides=_minimal_env(
            DRY_RUN=val, TEST_RECIPIENT="alice@team.com",
        ))
        assert cfg.dry_run is expected, f"DRY_RUN={val!r} expected {expected}"


def test_dry_run_defaults_true_when_blank():
    cfg = load_config(overrides=_minimal_env(DRY_RUN=""))
    assert cfg.dry_run is True


# -- Failure paths -----------------------------------------------------------

def test_missing_api_key_raises():
    env = _minimal_env()
    env.pop("BREVO_API_KEY")
    with pytest.raises(ConfigError, match="BREVO_API_KEY"):
        load_config(overrides=env)


@pytest.mark.parametrize("flow", ["", "unknown", "REMINDERS", "quote", None])
def test_bad_flow_raises(flow):
    env = _minimal_env()
    env.pop("FLOW")
    if flow is not None:
        env["FLOW"] = flow
    with pytest.raises(ConfigError, match="FLOW"):
        load_config(overrides=env)


def test_bad_dry_run_raises():
    with pytest.raises(ConfigError, match="boolean"):
        load_config(overrides=_minimal_env(DRY_RUN="maybe"))


def test_invalid_recipient_email_raises():
    with pytest.raises(ConfigError, match="TEST_RECIPIENT"):
        load_config(overrides=_minimal_env(TEST_RECIPIENT="alice@team.com, not-an-email"))


def test_duplicate_recipient_raises():
    with pytest.raises(ConfigError, match="same address twice"):
        load_config(overrides=_minimal_env(TEST_RECIPIENT="a@team.com, A@team.com"))


def test_live_without_recipients_raises():
    with pytest.raises(ConfigError, match="TEST_RECIPIENT required"):
        load_config(overrides=_minimal_env(DRY_RUN="false"))


def test_malformed_template_map_raises():
    with pytest.raises(ConfigError, match="TEMPLATE_MAP"):
        load_config(overrides=_minimal_env(TEMPLATE_MAP="not json"))


def test_template_map_with_non_int_value_raises():
    with pytest.raises(ConfigError, match="TEMPLATE_MAP"):
        load_config(overrides=_minimal_env(TEMPLATE_MAP='{"DELIVERY": "one"}'))


# -- use_test_views flag -----------------------------------------------------

def test_use_test_views_defaults_false():
    cfg = load_config(overrides=_minimal_env())
    assert cfg.use_test_views is False


def test_use_test_views_true():
    cfg = load_config(overrides=_minimal_env(USE_TEST_VIEWS="true"))
    assert cfg.use_test_views is True


def test_use_test_views_false_explicit():
    cfg = load_config(overrides=_minimal_env(USE_TEST_VIEWS="false"))
    assert cfg.use_test_views is False


# -- exception recipient + max retries ---------------------------------------

def test_exception_recipient_defaults_none():
    cfg = load_config(overrides=_minimal_env())
    assert cfg.exception_recipient is None


def test_exception_recipient_valid():
    cfg = load_config(overrides=_minimal_env(
        EXCEPTION_RECIPIENT="dev@statfinity.local",
    ))
    assert cfg.exception_recipient == "dev@statfinity.local"


def test_exception_recipient_invalid_raises():
    with pytest.raises(ConfigError, match="EXCEPTION_RECIPIENT"):
        load_config(overrides=_minimal_env(EXCEPTION_RECIPIENT="not-an-email"))


def test_max_retries_defaults_to_3():
    cfg = load_config(overrides=_minimal_env())
    assert cfg.max_retries == 3


def test_max_retries_from_env():
    cfg = load_config(overrides=_minimal_env(MAX_RETRIES="5"))
    assert cfg.max_retries == 5


def test_max_retries_rejects_zero_or_negative():
    with pytest.raises(ConfigError, match="MAX_RETRIES"):
        load_config(overrides=_minimal_env(MAX_RETRIES="0"))


def test_max_retries_rejects_non_integer():
    with pytest.raises(ConfigError, match="MAX_RETRIES"):
        load_config(overrides=_minimal_env(MAX_RETRIES="three"))


# -- .env file support -------------------------------------------------------

def test_env_file_is_read(tmp_path: Path):
    f = tmp_path / ".env"
    f.write_text(
        "BREVO_API_KEY=xkeysib-from-file\n"
        "FLOW=reminders\n"
        "# a comment line should be ignored\n"
        "TEST_RECIPIENT=\"alice@team.com\"\n"
    )
    cfg = load_config(env_file=f)
    assert cfg.brevo_api_key == "xkeysib-from-file"
    assert cfg.test_recipients == ("alice@team.com",)


def test_overrides_beat_env_file(tmp_path: Path):
    f = tmp_path / ".env"
    f.write_text("BREVO_API_KEY=file-key\nFLOW=reminders\n")
    cfg = load_config(env_file=f, overrides={"BREVO_API_KEY": "override-key"})
    assert cfg.brevo_api_key == "override-key"


def test_missing_env_file_is_fine(tmp_path: Path):
    f = tmp_path / "does-not-exist.env"
    cfg = load_config(env_file=f, overrides=_minimal_env())
    assert cfg.brevo_api_key == "xkeysib-test"
