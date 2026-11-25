"""Pure-function formatters used by both flows.

Each function takes BigQuery row values and returns the exact string the
Brevo template expects, or raises an exception the caller logs as SKIPPED.

None of these touch the network or BigQuery.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date


# -- ETA (reminder templates 1 and 2) ----------------------------------------

class UnreadableEtaError(ValueError):
    """eta_raw cannot be parsed as a time or window."""


@dataclass(frozen=True)
class FormattedEta:
    eta: str          # e.g. "8am – 12pm"  or  "9am"
    is_exact: bool    # True for EXACT, False for any window


_TIME_RE = re.compile(
    r"^\s*(?P<hour>\d{1,2})(?::(?P<minute>\d{2}))?\s*(?P<ampm>[AaPp][Mm])\s*$"
)


def _fmt_time(raw: str) -> str:
    m = _TIME_RE.match(raw)
    if not m:
        raise UnreadableEtaError(f"not a time: {raw!r}")
    hour = int(m.group("hour"))
    minute = int(m.group("minute") or 0)
    ampm = m.group("ampm").lower()
    if not 1 <= hour <= 12 or not 0 <= minute <= 59:
        raise UnreadableEtaError(f"out of range: {raw!r}")
    return f"{hour}{ampm}" if minute == 0 else f"{hour}:{minute:02d}{ampm}"


def format_eta(eta_raw: str | None, window_code: str | None) -> FormattedEta:
    """Turn (eta_raw, window_code) into the template's ETA param + IsExact flag.

    Raises UnreadableEtaError for UNKNOWN windows or unparseable values; the
    caller logs these to send_log as SKIPPED with reason unreadable_eta.
    """
    if not eta_raw or not eta_raw.strip():
        raise UnreadableEtaError("empty ETA")
    raw = eta_raw.strip()
    code = (window_code or "").strip().upper()

    if code == "UNKNOWN":
        raise UnreadableEtaError(f"UNKNOWN window: {raw!r}")

    if code == "EXACT" or raw.startswith("@"):
        return FormattedEta(eta=_fmt_time(raw.lstrip("@").strip()), is_exact=True)

    parts = re.split(r"\s*[-–]\s*", raw)
    if len(parts) != 2:
        raise UnreadableEtaError(f"not a window: {raw!r}")
    return FormattedEta(eta=f"{_fmt_time(parts[0])} – {_fmt_time(parts[1])}", is_exact=False)


# -- Dates -------------------------------------------------------------------

_WEEKDAY_NAMES = ["Monday", "Tuesday", "Wednesday", "Thursday",
                  "Friday", "Saturday", "Sunday"]
_MONTH_NAMES = ["January", "February", "March", "April", "May", "June",
                "July", "August", "September", "October", "November", "December"]


def format_date_long(d: date) -> str:
    """Return the client-approved format: 'Thursday, November 5'.

    Day is not zero-padded; no year. Used for Delivery_Date, Pickup_Date
    and EventDate params.
    """
    return f"{_WEEKDAY_NAMES[d.weekday()]}, {_MONTH_NAMES[d.month - 1]} {d.day}"


# -- FirstName (quote follow-up templates) -----------------------------------

def first_name_or_there(ordered_by: str | None, contact: str | None) -> str:
    """Pick the greeting name for quote follow-ups.

    Priority: first word of OrderedBy, then first word of Contact, then
    literal 'there' so the greeting reads 'Hi there,'.
    """
    for candidate in (ordered_by, contact):
        if candidate:
            first = candidate.strip().split()
            if first:
                return first[0]
    return "there"


# -- Rep lookup (quote follow-up templates) ----------------------------------

ACTIVE_REPS: frozenset[str] = frozenset({
    "Cammy", "Simone", "Erica", "Nima", "Katie", "Katrina", "Mayra", "Maribel",
})

INACTIVE_REPS: frozenset[str] = frozenset({
    "Shannon", "Brenda", "Danny", "Sheryl", "America",
})

INFO_EMAIL = "info@dannythomaspartyrentals.com"


@dataclass(frozen=True)
class RepInfo:
    salesperson_name: str   # First name, or empty string for fallback
    salesperson_email: str  # firstname@... or INFO_EMAIL for fallback
    display_name: str       # "FirstName – Danny Thomas Party Rentals" or "Danny Thomas Party Rentals"
    reply_to: str           # rep's email or INFO_EMAIL for fallback


def resolve_rep(sales_rep_name: str | None) -> RepInfo:
    """Map the Trans_Sales Rep Name column to the quote template params.

    Returns the fallback (empty name, info@) for an unknown rep, an inactive
    rep, or a missing rep. The template hides the rep line when
    salesperson_name is empty.
    """
    first = (sales_rep_name or "").strip().split()
    first_name = first[0] if first else ""

    if first_name and first_name in ACTIVE_REPS:
        rep_email = f"{first_name.lower()}@dannythomaspartyrentals.com"
        return RepInfo(
            salesperson_name=first_name,
            salesperson_email=rep_email,
            display_name=f"{first_name} – Danny Thomas Party Rentals",
            reply_to=rep_email,
        )

    return RepInfo(
        salesperson_name="",
        salesperson_email=INFO_EMAIL,
        display_name="Danny Thomas Party Rentals",
        reply_to=INFO_EMAIL,
    )


# -- Email validation --------------------------------------------------------

_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def is_valid_email(email: str | None) -> bool:
    """Format check only. Catches blanks, NULLs and bad shapes like 'info@@…'."""
    if not email:
        return False
    return bool(_EMAIL_RE.fullmatch(email.strip()))
