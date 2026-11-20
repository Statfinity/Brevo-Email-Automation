"""Read-only probe of the Brevo account (Phase 1).

Runs the 8 GET calls from the handoff once each, saves the responses with
the API key redacted, and writes templates.json and findings_draft.md.
GET only; the script cannot send email or change anything. See README.md.
"""

from __future__ import annotations

import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

BASE_URL = "https://api.brevo.com/v3"
HERE = Path(__file__).resolve().parent
OUTPUT_ROOT = HERE / "probe_output"
TEMPLATES_JSON = HERE / "templates.json"
FINDINGS_MD = HERE / "findings_draft.md"

# Safety cap on per-template detail calls (keeps the run well under the
# hourly rate limit even if the account has many templates).
MAX_TEMPLATE_DETAIL_CALLS = 60

# Calls 1-4 and 6-8 from the handoff. Call 5 (per-template detail) runs in main().
CALLS = [
    ("01_account", "/account", {}),
    ("02_senders", "/senders", {}),
    ("03_domains", "/senders/domains", {}),
    ("04_templates", "/smtp/templates", {"templateStatus": "true", "limit": "100"}),
    ("06_blocked_contacts", "/smtp/blockedContacts", {"limit": "100"}),
    ("07_webhooks", "/webhooks", {"type": "transactional"}),
    ("08_events", "/smtp/statistics/events", {"limit": "50", "days": "30"}),
]

OUR_EMAILS = [
    "Delivery 8-12", "Delivery 10-2", "Delivery 1-5", "Delivery exact time",
    "Pickup 8-12", "Pickup 10-2", "Pickup 1-5", "Pickup exact time",
    "Quote day 3", "Quote day 7", "Quote day 14", "Quote day 30",
]

# params.X is filled per send; contact.X is filled from the contact record in Brevo.
PARAM_RE = re.compile(r"\b(params|contact)\.([A-Za-z_][A-Za-z0-9_]*)")


# -- Key handling ------------------------------------------------------------

def load_api_key() -> str:
    key = os.environ.get("BREVO_API_KEY", "").strip()
    if not key:
        env_file = HERE / ".env"
        if env_file.exists():
            for line in env_file.read_text().splitlines():
                line = line.strip()
                if line.startswith("BREVO_API_KEY="):
                    key = line.split("=", 1)[1].strip().strip('"').strip("'")
                    break
    if not key:
        sys.exit("BREVO_API_KEY not found. Put it in brevo/.env.")
    return key


def redact(text: str, key: str) -> str:
    return text.replace(key, "***REDACTED***") if key else text


# -- HTTP (GET only) ---------------------------------------------------------

def brevo_get(path: str, params: dict, key: str, method: str = "GET") -> dict:
    if method != "GET":
        raise RuntimeError(f"Refusing {method}: probe.py is read-only.")

    base = os.environ.get("BREVO_BASE_URL", BASE_URL).rstrip("/")
    url = base + path
    if params:
        url += "?" + urllib.parse.urlencode(params)

    req = urllib.request.Request(
        url, method="GET",
        headers={"api-key": key, "accept": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            raw = resp.read().decode("utf-8") or "{}"
            return {"status": resp.status, "body": json.loads(raw), "error": None}
    except urllib.error.HTTPError as e:
        raw = e.read().decode("utf-8", errors="replace")
        try:
            body = json.loads(raw)
        except json.JSONDecodeError:
            body = {"raw": raw[:500]}
        return {"status": e.code, "body": body, "error": f"HTTP {e.code}"}
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as e:
        return {"status": None, "body": None, "error": f"{type(e).__name__}: {e}"}


def save(out_dir: Path, name: str, path: str, params: dict, result: dict, key: str) -> None:
    record = {
        "call": f"GET {path}",
        "params": params,
        "status": result["status"],
        "error": result["error"],
        "body": result["body"],
    }
    (out_dir / f"{name}.json").write_text(
        redact(json.dumps(record, indent=2, ensure_ascii=False), key))


def _count(results: dict, name: str) -> int:
    return len((results.get(name, {}).get("body") or {}).get("templates") or [])


def no_webhooks(result: dict) -> bool:
    # Brevo returns 400 document_not_found when the account has no webhooks.
    body = result.get("body") or {}
    return result["status"] == 400 and body.get("code") == "document_not_found"


def status_note(result: dict) -> str:
    s = result["status"]
    if no_webhooks(result):
        return "none set up (Brevo returns 400 document_not_found)"
    if s in (401, 403):
        return f"{s} - key lacks permission for this resource (noted, moving on)"
    if result["error"]:
        return result["error"]
    return f"{s} OK"


# -- Main --------------------------------------------------------------------

def main() -> None:
    key = load_api_key()
    run_at = datetime.now(timezone.utc)
    out_dir = OUTPUT_ROOT / run_at.strftime("%Y%m%dT%H%M%SZ")
    out_dir.mkdir(parents=True, exist_ok=True)

    results: dict[str, dict] = {}
    print(f"Saving responses to {out_dir}\n")

    for name, path, params in CALLS[:4]:
        results[name] = r = brevo_get(path, params, key)
        save(out_dir, name, path, params, r, key)
        print(f"  {name:<22} {status_note(r)}")

    # Call 4b: the handoff's call 4 only lists active templates; also list inactive.
    params_b = {"templateStatus": "false", "limit": "100"}
    results["04b_inactive_templates"] = r = brevo_get("/smtp/templates", params_b, key)
    save(out_dir, "04b_inactive_templates", "/smtp/templates", params_b, r, key)
    print(f"  {'04b_inactive_templates':<22} {status_note(r)}")

    # Call 5: one detail call per template from 4 and 4b.
    template_list = []
    seen: set = set()
    for name in ("04_templates", "04b_inactive_templates"):
        for t in (results[name].get("body") or {}).get("templates") or []:
            if t.get("id") not in seen:
                seen.add(t.get("id"))
                template_list.append(t)
    print(f"  {'':<22} active: {_count(results, '04_templates')}, "
          f"inactive: {_count(results, '04b_inactive_templates')}")
    details: dict[int, dict] = {}
    detail_dir = out_dir / "05_template_details"
    detail_dir.mkdir(exist_ok=True)
    for t in template_list[:MAX_TEMPLATE_DETAIL_CALLS]:
        tid = t.get("id")
        r = brevo_get(f"/smtp/templates/{tid}", {}, key)
        save(detail_dir, f"template_{tid}", f"/smtp/templates/{tid}", {}, r, key)
        details[tid] = r
    skipped_details = max(0, len(template_list) - MAX_TEMPLATE_DETAIL_CALLS)
    print(f"  {'05_template_details':<22} {len(details)} templates fetched"
          + (f", {skipped_details} skipped by safety cap" if skipped_details else ""))

    for name, path, params in CALLS[4:]:
        results[name] = r = brevo_get(path, params, key)
        save(out_dir, name, path, params, r, key)
        print(f"  {name:<22} {status_note(r)}")

    templates = build_templates_json(template_list, details)
    TEMPLATES_JSON.write_text(redact(json.dumps(templates, indent=2, ensure_ascii=False), key))
    FINDINGS_MD.write_text(redact(build_findings(results, templates, run_at, skipped_details), key))

    print(f"\nWrote {TEMPLATES_JSON.relative_to(HERE.parent)}")
    print(f"Wrote {FINDINGS_MD.relative_to(HERE.parent)}")
    print("Nothing was sent and nothing in Brevo was changed.")


# -- Outputs -----------------------------------------------------------------

def extract_params(*texts: str | None) -> list[str]:
    found: set[str] = set()
    for t in texts:
        if t:
            found.update(f"{kind}.{name}" for kind, name in PARAM_RE.findall(t))
    return sorted(found)


def build_templates_json(template_list: list[dict], details: dict[int, dict]) -> list[dict]:
    out = []
    for t in template_list:
        tid = t.get("id")
        d = details.get(tid)
        body = (d or {}).get("body") or {}
        src = body if d and d["status"] == 200 else t
        sender = src.get("sender") or {}
        out.append({
            "id": tid,
            "name": src.get("name"),
            "subject": src.get("subject"),
            "sender_name": sender.get("name"),
            "sender_email": sender.get("email"),
            "reply_to": src.get("replyTo"),
            "is_active": src.get("isActive"),
            "tag": src.get("tag"),
            "variables": extract_params(src.get("subject"), src.get("htmlContent")),
            "detail_status": d["status"] if d else "not fetched",
            "modified_at": src.get("modifiedAt"),
        })
    return out


def _body(results: dict, name: str) -> dict:
    return results.get(name, {}).get("body") or {}


def build_findings(results: dict, templates: list[dict], run_at: datetime, skipped: int) -> str:
    L: list[str] = []
    L.append("# Brevo probe findings (draft)\n")
    L.append(f"Run at {run_at:%Y-%m-%d %H:%M} UTC. Read-only GET calls only.\n")

    L.append("## Call results\n")
    L.append("| Call | Result |\n| --- | --- |")
    for name in ["01_account", "02_senders", "03_domains", "04_templates",
                 "04b_inactive_templates", "06_blocked_contacts", "07_webhooks", "08_events"]:
        if name in results:
            L.append(f"| {name} | {status_note(results[name])} |")
    L.append(f"| 05_template_details | {len(templates)} templates"
             + (f", {skipped} skipped by cap" if skipped else "") + " |\n")

    acc = _body(results, "01_account")
    L.append("## 1. Account\n")
    L.append(f"- Company: {acc.get('companyName', 'n/a')}")
    for p in acc.get("plan") or []:
        L.append(f"- Plan: {p.get('type')}, credits: {p.get('credits')} ({p.get('creditsType')})")
    L.append("")

    L.append("## 2. Senders\n")
    senders = _body(results, "02_senders").get("senders") or []
    if senders:
        L.append("| Name | Email | Active |\n| --- | --- | --- |")
        for s in senders:
            L.append(f"| {s.get('name')} | {s.get('email')} | {s.get('active')} |")
    else:
        L.append("- None returned. **Gap:** every send needs a verified sender.")
    L.append("")

    L.append("## 3. Domains\n")
    domains = _body(results, "03_domains").get("domains") or []
    if domains:
        L.append("| Domain | Authenticated | Verified |\n| --- | --- | --- |")
        for d in domains:
            L.append(f"| {d.get('domain_name')} | {d.get('authenticated')} | {d.get('verified')} |")
        if any(not d.get("authenticated") for d in domains):
            L.append("\n**Gap:** an unauthenticated domain means emails may land in spam.")
    else:
        L.append("- None returned.")
    L.append("")

    L.append("## 4-5. Templates\n")
    L.append(f"Active templates: {_count(results, '04_templates')}. "
             f"Inactive templates: {_count(results, '04b_inactive_templates')}. "
             "Inactive templates must be activated by the client before we can send with them.\n")
    if templates:
        L.append("| ID | Name | Subject | Sender | Active | Variables |\n| --- | --- | --- | --- | --- | --- |")
        for t in templates:
            vars_ = ", ".join(t["variables"]) or "(none)"
            L.append(f"| {t['id']} | {t['name']} | {t['subject']} | "
                     f"{t['sender_email']} | {t['is_active']} | {vars_} |")
    else:
        L.append("- No templates returned. **Gap:** ask the client where the templates were built.")
    L.append("")

    L.append("## Mapping table (fill in by hand)\n")
    L.append("Match each email to a template from the list above. If no template clearly fits, "
             "leave it blank and add it to the gaps.\n")
    L.append("| Our email | Brevo template ID | Variables in template | BigQuery source |\n"
             "| --- | --- | --- | --- |")
    for e in OUR_EMAILS:
        L.append(f"| {e} |  |  |  |")
    L.append("")

    blocked = _body(results, "06_blocked_contacts")
    L.append("## 6. Blocked contacts\n")
    L.append(f"- Count: {blocked.get('count', len(blocked.get('contacts') or []))}")
    reasons: dict[str, int] = {}
    for c in blocked.get("contacts") or []:
        code = (c.get("reason") or {}).get("code", "unknown")
        reasons[code] = reasons.get(code, 0) + 1
    for code, n in sorted(reasons.items()):
        L.append(f"- {code}: {n}")
    L.append("- (Addresses are in the saved file only. Keep them out of chat and tickets.)\n")

    hooks = _body(results, "07_webhooks").get("webhooks") or []
    L.append("## 7. Webhooks\n")
    if hooks:
        for h in hooks:
            L.append(f"- id {h.get('id')}: {h.get('url')} events={h.get('events')}")
    else:
        L.append("- None set up.")
    L.append("")

    events = _body(results, "08_events").get("events") or []
    L.append("## 8. Past transactional sends (last 30 days)\n")
    L.append(f"- Events returned: {len(events)}")
    kinds: dict[str, int] = {}
    for ev in events:
        k = ev.get("event", "unknown")
        kinds[k] = kinds.get(k, 0) + 1
    for k, n in sorted(kinds.items()):
        L.append(f"- {k}: {n}")
    L.append("")

    L.append("## Gaps and questions for the client\n")
    if any(v.startswith("contact.") for t in templates for v in t["variables"]):
        L.append("- Templates use `contact.X` blanks, filled from stored contacts in Brevo. "
                 "Our plan sends data per email as `params.X`. Ask the client to switch the "
                 "templates to `params.X` (filling `contact.X` would require creating contacts "
                 "in Brevo, which needs client approval).")
    if any(t.get("is_active") is False for t in templates):
        L.append("- Some templates are inactive. Client must activate them before Phase 2 sends.")
    perm = [n for n, r in results.items() if r["status"] in (401, 403)]
    if perm:
        L.append(f"- Key had no permission for: {', '.join(perm)}")
    L.append("- (add any email with no matching template)")
    L.append("- (add any template variable we cannot fill from BigQuery)")
    return "\n".join(L) + "\n"


if __name__ == "__main__":
    main()
