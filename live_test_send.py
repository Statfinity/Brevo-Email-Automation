"""Real test sends to our own inboxes (Phase 2, step 2.3).

For reminder templates (1, 2), sends two emails per inbox: window + exact-time
ETA. Asks `yes` before sending. Recipients are restricted to TEST_RECIPIENT
in .env; no customer address, no BigQuery data. See README.md for usage.
"""

from __future__ import annotations

import json
import os
import sys
import urllib.error
import urllib.request
import uuid
from datetime import datetime, timezone
from pathlib import Path

from sandbox_test import TEMPLATES, load_recipients, redact

BASE_URL = "https://api.brevo.com/v3"
HERE = Path(__file__).resolve().parent
OUTPUT_ROOT = HERE / "live_test_output"
SEND_PATH = "/smtp/email"

QUOTE_IDS = {3, 4, 5, 6}
REMINDER_IDS = {1, 2}
NO_REP_VALUES = {"SalespersonName": "", "SalespersonEmail": "info@dannythomaspartyrentals.com"}

# Reminder templates use a conditional on IsExact. We send both variants
# so each branch is checked on real mail clients.
REMINDER_ETA_VARIANTS = [
    ("window", {"ETA": "8am – 12pm", "IsExact": False}),
    ("exact",  {"ETA": "9am",        "IsExact": True}),
]


def live_send(body: dict, key: str, allowed: list[str]) -> dict:
    # Final guard: exactly one recipient, from TEST_RECIPIENT, no cc/bcc.
    to = body.get("to") or []
    if len(to) != 1 or to[0].get("email") not in allowed or body.get("cc") or body.get("bcc"):
        raise RuntimeError("Refusing to send: recipient is not one of the TEST_RECIPIENT inboxes.")

    base = os.environ.get("BREVO_BASE_URL", BASE_URL).rstrip("/")
    req = urllib.request.Request(
        base + SEND_PATH, method="POST", data=json.dumps(body).encode("utf-8"),
        headers={"api-key": key, "accept": "application/json",
                 "content-type": "application/json"})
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


def main() -> None:
    args = sys.argv[1:]
    no_rep = "--no-rep" in args
    args = [a for a in args if a != "--no-rep"]
    only_to = None
    if "--to" in args:
        i = args.index("--to")
        if i + 1 >= len(args):
            sys.exit("--to needs an address, e.g. --to satya@statfinity.in")
        only_to = args[i + 1].strip()
        del args[i:i + 2]
    try:
        chosen = [int(a) for a in args] or list(TEMPLATES)
    except ValueError:
        sys.exit("Give template IDs as numbers, e.g.: python Brevo\\live_test_send.py 3 4 5 6")
    unknown = [t for t in chosen if t not in TEMPLATES]
    if unknown:
        sys.exit(f"Unknown template ID(s): {unknown}. Known: {sorted(TEMPLATES)}")

    if no_rep and not set(chosen) <= QUOTE_IDS:
        sys.exit("--no-rep only applies to quote templates 3 4 5 6.")

    key, allowed = load_recipients()
    if only_to is not None:
        match = [r for r in allowed if r.lower() == only_to.lower()]
        if not match:
            sys.exit(f"{only_to} is not in TEST_RECIPIENT in brevo/.env. Allowed: {', '.join(allowed)}")
        targets = match
    else:
        targets = allowed

    print("LIVE TEST SEND: real emails WILL be sent (no sandbox).")
    print(f"  To:        {', '.join(targets)}")
    names = ", ".join("%d (%s)" % (t, TEMPLATES[t]["label"]) for t in chosen)
    print(f"  Templates: {names}")
    per_inbox = sum(len(REMINDER_ETA_VARIANTS) if t in REMINDER_IDS else 1 for t in chosen)
    print(f"  Emails:    {per_inbox * len(targets)} ({per_inbox} per inbox x {len(targets)} inbox(es))")
    if set(chosen) & REMINDER_IDS:
        print("  Reminders: 2 emails per reminder template (window + exact-time ETA)")
    if no_rep:
        print("  Version:   NO REP (empty rep name, info@ in the signature)")
    if input("\nType yes to send: ").strip().lower() != "yes":
        sys.exit("Cancelled. Nothing was sent.")

    run_id = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    out_dir = OUTPUT_ROOT / run_id
    out_dir.mkdir(parents=True, exist_ok=True)
    print(f"\nSaving responses to {out_dir}\n")

    summary = []
    for n, recipient in enumerate(targets, 1):
        print(f"  To {recipient}:")
        for tid in chosen:
            cfg = TEMPLATES[tid]
            base_params = {**cfg["optional"], **cfg["params"]}
            if no_rep:
                base_params.update(NO_REP_VALUES)

            if tid in REMINDER_IDS:
                runs = [(f"{cfg['label']}-{tag}", {**base_params, **overrides})
                        for tag, overrides in REMINDER_ETA_VARIANTS]
            else:
                label = cfg["label"] + ("-norep" if no_rep else "")
                runs = [(label, base_params)]

            for label, params in runs:
                idem = str(uuid.uuid5(uuid.NAMESPACE_URL,
                                      f"LIVE|{run_id}|{tid}|{label}|{recipient}"))
                body = {
                    "templateId": tid,
                    "to": [{"email": recipient}],
                    "params": params,
                    "tags": ["nima", "live-test", label],
                    "headers": {"idempotencyKey": idem},
                }
                r = live_send(body, key, allowed)
                (out_dir / f"inbox{n}_template_{tid}_{label}_2.3_live_send.json").write_text(
                    redact(json.dumps(r, indent=2, ensure_ascii=False), key))
                msg_id = (r["body"] or {}).get("messageId") if isinstance(r["body"], dict) else None
                if r["status"] == 201 and msg_id:
                    print(f"    Template {tid} ({label}): SENT - messageId {msg_id}")
                else:
                    err = (r["body"] or {}).get("message", r["error"]) if isinstance(r["body"], dict) else r["error"]
                    print(f"    Template {tid} ({label}): FAILED - {r['status']} {err}")
                summary.append({"to": recipient, "template_id": tid, "label": label,
                                "status": r["status"], "message_id": msg_id})

    (out_dir / "summary.json").write_text(json.dumps(summary, indent=2))
    print(f"\nNow check {', '.join(targets)} (inbox AND Spam).")


if __name__ == "__main__":
    main()
