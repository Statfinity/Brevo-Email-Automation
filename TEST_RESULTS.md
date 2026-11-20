# Test results

Status of each stage from the handoff's test plan (section "Test plan and go-live").
Last updated: 2026-11-20.

## Phase 1 — Brevo account check (read-only)

| # | Call | Status | Notes |
|---|---|---|---|
| 1 | `GET /account` | PASS | Plan, credits and company name recorded. |
| 2 | `GET /senders` | PASS | Active senders confirmed: `Nima@`, `marketing@`. `info@` not yet set up. |
| 3 | `GET /senders/domains` | PASS | `dannythomaspartyrentals.com` authenticated (SPF, DKIM, DMARC). |
| 4 | `GET /smtp/templates` | PASS | 6 templates mapped in `templates.json`. |
| 5 | `GET /smtp/templates/{id}` | PASS | `{{ params.X }}` variables recorded per template. |
| 6 | `GET /smtp/blockedContacts` | PASS | Count and reasons recorded. |
| 7 | `GET /webhooks?type=transactional` | PASS | No webhooks set up (clean). |
| 8 | `GET /smtp/statistics/events` | PASS | Baseline transactional send history recorded. |

Findings note: `findings_draft.md`.

## Phase 2 — safe test sends

| # | Step | Status | Notes |
|---|---|---|---|
| 2.1 | `POST /smtp/template/preview` | BLOCKED | Brevo returns "Contact not found". Covered by 2.3. |
| 2.2 | Sandbox send (`X-Sib-Sandbox: drop`) | PASS | All 6 templates: 201 + `messageId`, no email arrived. |
| 2.3 | Real send to our own inbox (no sandbox) | PASS | All 6 arrived, every variable filled in, sender correct. |
| 2.4 | Gmail / Outlook / phone render check | PASS | Gmail desktop + mobile, Outlook Focused (no warning banner). |
| 2.5 | Idempotency (same key twice) | PASS | Brevo rejects the 2nd (`duplicate_parameter`). Only 1 email arrives. |
| 2.6 | `GET /smtp/statistics/events?messageId=...` | PASS | Brevo logs show sent, delivered and opened for the 2.3 sends. |

### Template-edit re-test (2026-11-20)

After updating Templates 1 and 2 to handle both window and exact-time ETAs via a single conditional, `live_test_send.py 1 2` was re-run:

| Template | ETA variant | Status |
|---|---|---|
| 1 Delivery | Window (`8am – 12pm`) | PASS |
| 1 Delivery | Exact (`9am`) | PASS |
| 2 Pickup | Window (`8am – 12pm`) | PASS |
| 2 Pickup | Exact (`9am`) | PASS |

## Stages A–F (build + go-live)

These are from the handoff's test-plan table, for the `brevo-sender` Cloud Function build.

| Stage | Settings | Status |
|---|---|---|
| A. Unit tests | Fake Brevo client, no network | NOT STARTED |
| B. Dry run on real data | `DRY_RUN=true` | NOT STARTED |
| C. Sandbox | `DRY_RUN=false`, sandbox header, `TEST_RECIPIENT` set | NOT STARTED |
| D. Internal live | `DRY_RUN=false`, `TEST_RECIPIENT` set | NOT STARTED |
| E. Pilot | Real recipients, 5–10 contracts picked by client | NOT STARTED |
| F. Live | All candidates | NOT STARTED |

Each stage can only start after the previous one passes. Stage F needs the client's written sign-off.
