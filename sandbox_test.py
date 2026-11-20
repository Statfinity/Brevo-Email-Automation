"""Preview + sandbox send (Phase 2, steps 2.1 and 2.2).

Sandbox is always on; nothing arrives. Only two endpoints are allowed:
/smtp/template/preview and /smtp/email. See README.md for usage.
"""

from __future__ import annotations

import json
import os
import re
import sys
import urllib.error
import urllib.request
import uuid
from datetime import datetime, timezone
from pathlib import Path

BASE_URL = "https://api.brevo.com/v3"
HERE = Path(__file__).resolve().parent
OUTPUT_ROOT = HERE / "sandbox_output"

ALLOWED_PATHS = {"/smtp/template/preview", "/smtp/email"}

# Test values. "params" are blanks the preview check requires to be filled;
# "optional" is sent but not checked (template may or may not use them).
TEMPLATES = {
    1: {
        "label": "delivery",
        "params": {"Contract_Number": "TEST-0001", "Delivery_Date": "Wed Nov 18, 2026",
                   "ETA": "8:00 AM - 12:00 PM"},
        "optional": {},
    },
    2: {
        "label": "pickup",
        "params": {"Contract_Number": "TEST-0002", "Pickup_Date": "Thu Nov 19, 2026",
                   "ETA": "1:00 PM - 5:00 PM"},
        "optional": {},
    },
}

_QUOTE_VALUES = {
    "FirstName": "TestFirst",
    "QuoteNumber": "qTEST3001",
    "EventDate": "Thursday, December 3",
    "SalespersonName": "TestRep",
    "SalespersonEmail": "testrep@example.com",
}


def _quote(label: str, checked: list[str]) -> dict:
    return {
        "label": label,
        "params": {k: _QUOTE_VALUES[k] for k in checked},
        "optional": {k: v for k, v in _QUOTE_VALUES.items() if k not in checked},
    }


_ALL_QUOTE = ["FirstName", "QuoteNumber", "EventDate", "SalespersonName", "SalespersonEmail"]
TEMPLATES.update({
    3: _quote("quote-d3", _ALL_QUOTE),
    4: _quote("quote-d7", ["FirstName", "EventDate", "SalespersonName", "SalespersonEmail"]),
    5: _quote("quote-d14", ["FirstName", "QuoteNumber", "SalespersonName", "SalespersonEmail"]),
    6: _quote("quote-d30", _ALL_QUOTE),
})

BLANK_RE = re.compile(r"\{\{[^}]*\}\}")


# -- Config ------------------------------------------------------------------

def read_env() -> dict[str, str]:
    values: dict[str, str] = {}
    env_file = HERE / ".env"
    if env_file.exists():
        for line in env_file.read_text().splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                values[k.strip()] = v.strip().strip('"').strip("'")
    for k in ("BREVO_API_KEY", "TEST_RECIPIENT"):
        if os.environ.get(k):
            values[k] = os.environ[k].strip()
    return values


def load_recipients() -> tuple[str, list[str]]:
    """Return (key, list of test inboxes from TEST_RECIPIENT). Inboxes our team owns only."""
    env = read_env()
    key = env.get("BREVO_API_KEY", "")
    if not key:
        sys.exit("BREVO_API_KEY not found in brevo/.env.")
    recipients = [r.strip() for r in env.get("TEST_RECIPIENT", "").split(",") if r.strip()]
    bad = [r for r in recipients if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", r)]
    if not recipients or bad:
        sys.exit("TEST_RECIPIENT missing or has an invalid address"
                 + (f" ({', '.join(bad)})" if bad else "") + ". In brevo/.env:\n"
                 "  TEST_RECIPIENT=your.internal@address, another.internal@address")
    if len(set(r.lower() for r in recipients)) != len(recipients):
        sys.exit("TEST_RECIPIENT lists the same address twice.")
    return key, recipients


def load_config() -> tuple[str, str]:
    """Sandbox uses only the first test inbox."""
    key, recipients = load_recipients()
    return key, recipients[0]


def redact(text: str, key: str) -> str:
    return text.replace(key, "***REDACTED***") if key else text


# -- HTTP (two allowed endpoints only) ---------------------------------------

def brevo_post(path: str, body: dict, key: str, extra_headers: dict | None = None) -> dict:
    if path not in ALLOWED_PATHS:
        raise RuntimeError(f"Refusing POST {path}: only {sorted(ALLOWED_PATHS)} are allowed.")
    if path == "/smtp/email":
        # Final guard: no code path can send without the sandbox flag.
        if (body.get("headers") or {}).get("X-Sib-Sandbox") != "drop":
            raise RuntimeError("Refusing to send: sandbox flag missing.")

    base = os.environ.get("BREVO_BASE_URL", BASE_URL).rstrip("/")
    headers = {"api-key": key, "accept": "application/json",
               "content-type": "application/json"}
    headers.update(extra_headers or {})
    req = urllib.request.Request(base + path, method="POST",
                                 data=json.dumps(body).encode("utf-8"), headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            raw = resp.read().decode("utf-8") or "{}"
            return {"status": resp.status, "body": json.loads(raw), "error": None}
    except urllib.error.HTTPError as e:
        raw = e.read().decode("utf-8", errors="replace")
        try:
            parsed = json.loads(raw)
        except json.JSONDecodeError:
            parsed = {"raw": raw[:500]}
        return {"status": e.code, "body": parsed, "error": f"HTTP {e.code}"}
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as e:
        return {"status": None, "body": None, "error": f"{type(e).__name__}: {e}"}


def preview(template_id: int, params: dict, key: str) -> dict:
    return brevo_post("/smtp/template/preview",
                      {"templateId": template_id, "params": params}, key)


def sandbox_send(template_id: int, label: str, params: dict,
                 recipient: str, key: str, run_id: str) -> dict:
    send_key = f"SANDBOX|{run_id}|{template_id}"
    idem = str(uuid.uuid5(uuid.NAMESPACE_URL, send_key))
    body = {
        "templateId": template_id,
        "to": [{"email": recipient}],
        "params": params,
        "tags": ["nima", "sandbox-test", label],
        "headers": {"X-Sib-Sandbox": "drop", "idempotencyKey": idem},
    }
    return brevo_post("/smtp/email", body, key)


# -- Main --------------------------------------------------------------------

def check_preview(r: dict, params: dict) -> tuple[bool, list[str]]:
    """Pass when every test value appears in the rendered email and no {{ }} remains."""
    notes: list[str] = []
    if r["status"] != 200:
        msg = (r["body"] or {}).get("message", r["error"]) if isinstance(r["body"], dict) else r["error"]
        return False, [f"preview failed: {r['status']} {msg}"]
    b = r["body"] or {}
    text = " ".join(b.get(f) or "" for f in ("subject", "previewText", "html"))
    left = sorted(set(BLANK_RE.findall(text)))
    if left:
        notes.append(f"blanks left unfilled: {', '.join(left)}")
    missing = [k for k, v in params.items() if str(v) not in text]
    if missing:
        notes.append(f"test values not shown in email: {', '.join(missing)}")
    return not notes, notes


def main() -> None:
    try:
        chosen = [int(a) for a in sys.argv[1:]] or list(TEMPLATES)
    except ValueError:
        sys.exit("Give template IDs as numbers, e.g.: python Brevo\\sandbox_test.py 3 4 5 6")
    unknown = [t for t in chosen if t not in TEMPLATES]
    if unknown:
        sys.exit(f"Unknown template ID(s): {unknown}. Known: {sorted(TEMPLATES)}")

    key, recipient = load_config()
    run_at = datetime.now(timezone.utc)
    run_id = run_at.strftime("%Y%m%dT%H%M%SZ")
    out_dir = OUTPUT_ROOT / run_id
    out_dir.mkdir(parents=True, exist_ok=True)

    print("SANDBOX MODE: emails are dropped by Brevo. Nothing should arrive.")
    print(f"Test recipient: {recipient}")
    print(f"Saving responses to {out_dir}\n")

    summary = []
    for tid in chosen:
        cfg = TEMPLATES[tid]
        label = cfg["label"]
        params = {**cfg["optional"], **cfg["params"]}

        p = preview(tid, params, key)
        ok, notes = check_preview(p, cfg["params"])
        (out_dir / f"template_{tid}_2.1_preview.json").write_text(
            redact(json.dumps(p, indent=2, ensure_ascii=False), key))
        if p["status"] == 200 and isinstance(p["body"], dict):
            (out_dir / f"template_{tid}_preview.html").write_text(
                redact(p["body"].get("html") or "", key), encoding="utf-8")
            print(f"  Template {tid} ({label})")
            print(f"    rendered subject: {(p['body'].get('subject') or '')[:90]}")
            if p["body"].get("previewText"):
                print(f"    preview text:     {p['body']['previewText'][:90]}")
        else:
            print(f"  Template {tid} ({label})")
        print(f"    2.1 preview:      {'PASS' if ok else 'FAIL'}"
              + ("" if ok else " - " + "; ".join(notes)))

        s = sandbox_send(tid, label, params, recipient, key, run_id)
        (out_dir / f"template_{tid}_2.2_sandbox_send.json").write_text(
            redact(json.dumps(s, indent=2, ensure_ascii=False), key))
        msg_id = (s["body"] or {}).get("messageId") if isinstance(s["body"], dict) else None
        send_ok = s["status"] == 201 and bool(msg_id)
        if send_ok:
            print(f"    2.2 sandbox send: PASS - 201, messageId {msg_id}")
        else:
            err = (s["body"] or {}).get("message", s["error"]) if isinstance(s["body"], dict) else s["error"]
            print(f"    2.2 sandbox send: FAIL - {s['status']} {err}")
        print()
        summary.append({"template_id": tid, "label": label,
                        "preview_pass": ok, "preview_notes": notes,
                        "sandbox_status": s["status"], "message_id": msg_id})

    (out_dir / "summary.json").write_text(json.dumps(summary, indent=2))
    print("Check the test inbox: PASS for 2.2 also requires that NO email arrived.")


if __name__ == "__main__":
    main()
