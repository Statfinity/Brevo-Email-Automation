"""Idempotency check (Phase 2, step 2.5).

Sends the same email twice with the same idempotency key, a few seconds apart.
Brevo should process it only once. Our send_log is the main duplicate guard
across runs; Brevo's key memory is 15 minutes. See README.md for usage.
"""

from __future__ import annotations

import json
import sys
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

from sandbox_test import TEMPLATES, load_recipients, redact
from live_test_send import live_send

HERE = Path(__file__).resolve().parent
OUTPUT_ROOT = HERE / "double_send_output"
TEMPLATE_ID = 3
GAP_SECONDS = 5


def main() -> None:
    args = sys.argv[1:]
    key, allowed = load_recipients()
    recipient = allowed[0]
    if args[:1] == ["--to"] and len(args) == 2:
        match = [r for r in allowed if r.lower() == args[1].strip().lower()]
        if not match:
            sys.exit(f"{args[1]} is not in TEST_RECIPIENT in brevo/.env. Allowed: {', '.join(allowed)}")
        recipient = match[0]
    elif args:
        sys.exit("Usage: python Brevo\\double_send_test.py [--to one.of.your@test.inboxes]")

    run_at = datetime.now(timezone.utc)
    run_id = run_at.strftime("%H%M%S")
    marker = f"qDUP-{run_id}"          # unique quote number, easy to search for
    idem = str(uuid.uuid4())           # one key, reused on both sends

    cfg = TEMPLATES[TEMPLATE_ID]
    params = {**cfg["optional"], **cfg["params"], "QuoteNumber": marker}
    body = {
        "templateId": TEMPLATE_ID,
        "to": [{"email": recipient}],
        "params": params,
        "tags": ["nima", "double-send-test"],
        "headers": {"idempotencyKey": idem},
    }

    print("DOUBLE-SEND TEST: the same email is sent TWICE with the same key.")
    print(f"  To:         {recipient}")
    print(f"  Template:   {TEMPLATE_ID} ({cfg['label']})")
    print(f"  Search for: {marker}   (in the subject)")
    print("  Expected:   exactly ONE email arrives")
    if input("\nType yes to send: ").strip().lower() != "yes":
        sys.exit("Cancelled. Nothing was sent.")

    out_dir = OUTPUT_ROOT / run_at.strftime("%Y%m%dT%H%M%SZ")
    out_dir.mkdir(parents=True, exist_ok=True)

    results = []
    for attempt in (1, 2):
        if attempt == 2:
            time.sleep(GAP_SECONDS)
        r = live_send(body, key, allowed)
        (out_dir / f"attempt_{attempt}.json").write_text(
            redact(json.dumps(r, indent=2, ensure_ascii=False), key))
        msg_id = (r["body"] or {}).get("messageId") if isinstance(r["body"], dict) else None
        err = None if r["status"] == 201 else (
            (r["body"] or {}).get("message", r["error"]) if isinstance(r["body"], dict) else r["error"])
        print(f"  Send {attempt}: status {r['status']}"
              + (f", messageId {msg_id}" if msg_id else "") + (f", {err}" if err else ""))
        results.append({"attempt": attempt, "status": r["status"], "message_id": msg_id, "error": err})

    (out_dir / "summary.json").write_text(json.dumps(
        {"to": recipient, "marker": marker, "results": results}, indent=2))

    same_id = results[0]["message_id"] and results[0]["message_id"] == results[1]["message_id"]
    print()
    if same_id:
        print("Brevo returned the SAME messageId twice: treated as a repeat.")
    elif results[1]["status"] != 201:
        print("Brevo rejected the second send: treated as a repeat.")
    else:
        print("Brevo returned two different messageIds. The inbox check decides.")
    print(f"\nSearch {recipient} (inbox AND Spam) for {marker}.")
    print("  1 email  = PASS")
    print("  2 emails = FAIL (tell the TL; we rely only on our send_log)")


if __name__ == "__main__":
    main()
