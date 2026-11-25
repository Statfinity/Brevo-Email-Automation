"""Tests for the pure-function formatters.

No network, no BigQuery. Should run in well under a second.
"""

from __future__ import annotations

from datetime import date

import pytest

from brevo_sender.formatters import (
    INFO_EMAIL,
    FormattedEta,
    UnreadableEtaError,
    first_name_or_there,
    format_date_long,
    format_eta,
    is_valid_email,
    resolve_rep,
)


# -- format_eta --------------------------------------------------------------

@pytest.mark.parametrize(
    "eta_raw, window_code, expected",
    [
        ("8:00am-12:00pm", "8-12", "8am – 12pm"),
        ("10:00am-2:00pm", "10-2", "10am – 2pm"),
        ("1:00pm-5:00pm",  "1-5",  "1pm – 5pm"),
        ("8:00am-10:00am", "OTHER", "8am – 10am"),
        ("2:15pm-3:30pm",  "OTHER", "2:15pm – 3:30pm"),
        (" 8:00AM - 12:00PM ", "8-12", "8am – 12pm"),
        ("8:00am–12:00pm",     "8-12", "8am – 12pm"),
    ],
)
def test_format_eta_windows(eta_raw, window_code, expected):
    assert format_eta(eta_raw, window_code) == FormattedEta(eta=expected, is_exact=False)


@pytest.mark.parametrize(
    "eta_raw, expected",
    [
        ("@9:00AM",  "9am"),
        ("@9:15AM",  "9:15am"),
        ("@12:00PM", "12pm"),
        ("@2:30pm",  "2:30pm"),
        ("@ 9:00AM", "9am"),
    ],
)
def test_format_eta_exact(eta_raw, expected):
    assert format_eta(eta_raw, "EXACT") == FormattedEta(eta=expected, is_exact=True)


def test_format_eta_detects_exact_from_at_prefix_when_window_code_missing():
    assert format_eta("@9:00AM", "") == FormattedEta(eta="9am", is_exact=True)


@pytest.mark.parametrize(
    "eta_raw, window_code",
    [
        ("HELP SET-UP",  "UNKNOWN"),
        ("CANOPY ONLY",  "UNKNOWN"),
        ("SUBRENTAL",    "UNKNOWN"),
        ("",             "8-12"),
        (None,           "8-12"),
        ("8:00am",       "OTHER"),
        ("13:00pm-5pm",  "OTHER"),
        ("8:99am-9am",   "OTHER"),
        ("garbage",      "OTHER"),
    ],
)
def test_format_eta_unreadable(eta_raw, window_code):
    with pytest.raises(UnreadableEtaError):
        format_eta(eta_raw, window_code)


# -- format_date_long --------------------------------------------------------

@pytest.mark.parametrize(
    "d, expected",
    [
        (date(2026, 11, 5),  "Thursday, November 5"),
        (date(2026, 11, 25), "Wednesday, November 25"),
        (date(2026, 1, 1),   "Thursday, January 1"),
        (date(2026, 12, 25), "Friday, December 25"),
    ],
)
def test_format_date_long(d, expected):
    assert format_date_long(d) == expected


# -- first_name_or_there -----------------------------------------------------

@pytest.mark.parametrize(
    "ordered_by, contact, expected",
    [
        ("Alice Example", "Alice Example", "Alice"),       # first word of OrderedBy
        ("Bob",            None,            "Bob"),        # OrderedBy alone
        (None,             "Charlie Chen",  "Charlie"),    # falls back to Contact
        ("",               "Dave Doe",      "Dave"),       # empty OrderedBy
        ("  Eva  M.  ",    "",              "Eva"),        # whitespace stripped
        (None,             None,            "there"),      # both missing
        ("",               "",              "there"),      # both empty strings
        ("   ",            "   ",           "there"),      # whitespace only
    ],
)
def test_first_name_or_there(ordered_by, contact, expected):
    assert first_name_or_there(ordered_by, contact) == expected


# -- resolve_rep -------------------------------------------------------------

def test_resolve_rep_active():
    r = resolve_rep("Katie")
    assert r.salesperson_name == "Katie"
    assert r.salesperson_email == "katie@dannythomaspartyrentals.com"
    assert r.display_name == "Katie – Danny Thomas Party Rentals"
    assert r.reply_to == "katie@dannythomaspartyrentals.com"


def test_resolve_rep_takes_first_word_only():
    r = resolve_rep("Nima Deshpande")
    assert r.salesperson_name == "Nima"
    assert r.salesperson_email == "nima@dannythomaspartyrentals.com"


@pytest.mark.parametrize("name", ["Shannon", "Brenda", "Danny", "Sheryl", "America"])
def test_resolve_rep_inactive_falls_back(name):
    r = resolve_rep(name)
    assert r.salesperson_name == ""
    assert r.salesperson_email == INFO_EMAIL
    assert r.display_name == "Danny Thomas Party Rentals"
    assert r.reply_to == INFO_EMAIL


@pytest.mark.parametrize("name", [None, "", "   ", "Someone Unknown", "Alex"])
def test_resolve_rep_unknown_or_missing_falls_back(name):
    r = resolve_rep(name)
    assert r.salesperson_name == ""
    assert r.salesperson_email == INFO_EMAIL
    assert r.reply_to == INFO_EMAIL


# -- is_valid_email ----------------------------------------------------------

@pytest.mark.parametrize(
    "email",
    [
        "alice@test.local",
        "bob.smith@example.com",
        "x+tag@example.co.uk",
        "firstname@dannythomaspartyrentals.com",
    ],
)
def test_valid_emails(email):
    assert is_valid_email(email)


@pytest.mark.parametrize(
    "email",
    [
        None,
        "",
        "   ",
        "no-at-sign.com",
        "info@@schoolofartsandculture.org",  # the real-world case from Nov 5 data
        "nope@",
        "@nope.com",
        "two words@example.com",
    ],
)
def test_invalid_emails(email):
    assert is_valid_email(email) is False


def test_valid_email_is_stripped():
    # Leading/trailing whitespace is stripped before validation.
    assert is_valid_email("  alice@test.local  ") is True
