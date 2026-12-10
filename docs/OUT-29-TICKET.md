# OUT-29: outreach that sends itself, safely, and a clean dashboard

**Tier:** Part A is **RED** (sending limits, automatic customer contact, opt-out handling). Part B is AMBER (UI). Part C is GREEN (logging). **Builder:** Claude. **Reviewer:** Codex. **Tests first** for Part A; Mike reviews the failing tests before any implementation.

**North Star:** P4 (Aria acts only with the owner's consent: one standing yes, revocable, replies never automatic) and P2/P3 (Aria proactive: she asks once, reports daily, stays quiet otherwise). Prerequisite met: correctness (the send path's limits and refusals), compliance (opt-outs in replies).

**No migration. No production SQL.** Everything new lives in the business settings document, as OUT-11 and OUT-19 G already do.

## Why (Mike, 10 Dec 2026)

- "The five day cap doesn't seem to lift": cards "don't send as the daily cap is reached after sending only five", while Settings says 20 a day.
- "The UI gets clogged up constantly with a lot of approval cards."
- "Aria doesn't send automatically after the mailbox has warmed up."
- New Body: "outreach was not eligible".
- "Whenever a potential reply comes through … the dashboard keeps saying 'original content unavailable'."
- Railway logs: everything shows as an error, Twilio/httpx noise.

## What we found (code at origin/main 293c641; production rows read by Mike, 10 Dec)

| Inbox | warm-up stage | sending days | inbox's own cap | proposed cards |
|---|---|---|---|---|
| MSC ops@ | 10 | 9 | **5** | 14 |
| MSC admin@ | 5 | 0 | **5** | (same business) |
| New Body m.rickards@ | 5 | 0 | 20 | 2 |
| New Body partners-ukfi@ | 10 | 5 | 20 | (same business) |

All four pass SPF, DKIM, DMARC, domain control and From alignment today.

1. **A hidden cap of 5.** `OutreachSetupWizard.tsx:788` registers every inbox with `daily_cap: 5`; `outreach_setup.py:1150` gives new campaigns `daily_cap` 5. The lowest limit wins (`metering.mailbox_daily_cap`, `_cold_limits`). So MSC ops@ reached warm-up stage 10 and still sends 5.
2. **Stage 20 is unreachable.** `mailbox_daily_cap` and `reserve_outreach_usage` require `warmup_stage = 20` with `health_reviewed_by` and `health_reviewed_at`; **nothing in the code ever writes them**, and nothing moves an inbox from 10 to 20. The OUT-19 G boost (30/40/50) is therefore unreachable too.
3. **Cards beyond the day's room.** `outreach_research._prepare_cards` raises a card for every due enrolment, whatever today's limit. Approving past it fails "Daily outreach capacity exhausted" and the card stays for 72 hours (MSC: 14 waiting).
4. **Automatic sending is per campaign**, behind 5 hand-approved sends *in that campaign*, switched on in the setup wizard. In practice it never starts.
5. **A generic refusal.** `outreach_send.require` defaults to "Outreach is not currently eligible". Every bare `require()` in `reserve_outreach_usage` (today's inbox check not yet run, a failing record, the inbox paused or not registered, warm-up state) gives that one message. Today's check runs on weekdays from 07:00 UK only, so a send before 07:00 or at the weekend is refused with it: the likely New Body error.
6. **Reply bodies are never fetched.** Gmail sync (`providers/google_gmail.py:228`) fetches `format=metadata`, so `email_messages.body_text` is NULL for every Gmail message. In `outreach_replies` that means: the reply screen shows "Original content unavailable"; **an opt-out written in a reply's body is never detected** (`OPT_OUT.search(body_text or '')`); and no reply is ever classified (`not incoming.get('body_text')` → handed to the owner).
7. **Logs.** `db.py:11` `logging.basicConfig(level=INFO)` writes to stderr, which Railway shows as "error"; `twilio.http_client` and `httpx` log every request at INFO, and httpx's lines include Gmail search URLs carrying prospects' addresses.

## Decided by Mike (10 Dec 2026)

- **D1. One switch for the whole business** for automatic sending, not per campaign.
- **D2. The ladder.** The owner approves the **first 5** emails by hand (summary cards, expandable). Then sending is automatic and the inbox climbs by itself: **5 → 10 → 20 a day**, each after a few days ("or recommended timeframe"). After that **the owner may choose 30 or 40 a day per inbox** (more only when safe).
- **D3. A 90–120 second gap** between automatic sends (Mike's previous system).
- **D4. A daily summary** on the dashboard of what went out, with a link to the Outreach dashboard for detail; **no full email cards**: a summary line that expands to the whole draft.
- **D5. Replies must show their content.**

## Builder's recommendations, inside Mike's "or recommended timeframe" (flagged for Mike's test review)

- **R1. Days at each step:** 5 a day for the first **5 sending days**, 10 a day for the next **5**, then 20 a day. A sending day is a UK weekday on which the inbox had at least one email accepted (as today). Full warm-up ≈ 3 working weeks, a common cold-email ramp.
- **R2. The step to 20 is automatic only on a clean record:** today's check passing, not paused, and over the inbox's last 14 UK days: bounces under 2% of its cold emails, no complaints, no failed daily check (the OUT-19 G measures and evidence, `outreach_boost.evidence`). **And it must have actually been sending: at least 20 cold emails accepted in those 14 days** (Codex review 1: no sending is not a clean record). Unsubscribes do not hold the warm-up (they are normal in cold email; the boost still measures them). Otherwise it stays at 10 and the dashboard says why.
- **R3. 30/40 a day:** the existing OUT-19 G boost, **unchanged** (Mike approved its rules on 30 Oct): the owner opts in once the inbox has had 28 days at 20 with at least 200 clean cold emails and a genuine reply; each later step 14 days; drops back automatically. The only change: an inbox that reached 20 by itself qualifies (the boost no longer needs `health_reviewed_by`). So 30 a day is about 6 weeks after 20.
- **R4. Trust to switch on automatic sending:** 5 emails in the business approved by an owner and accepted by the provider (any campaign, any inbox). Not counted: automatic sends, failed or unknown outcomes, imported history, anything approved by a non-owner, another business's emails.

## Part A (RED, tests first)

**A1. The warm-up ladder** (`services/outreach_warmup.py`, called from `outreach_setup._apply_health` on a passing **daily** check, under the existing lock).
- 5 → 10: unchanged (the commit path in `metering.settle_outreach_usage`).
- 10 → 20: when `sending_days >= 10` and R2 holds, set `warmup_stage = 20`, `health_reviewed_at = moment`, `health_reviewed_by = NULL` (an automatic step; the column already allows NULL). A by-hand review is no longer required: `mailbox_daily_cap`, `reserve_outreach_usage` and `outreach_boost._evaluate` accept stage 20 with `health_reviewed_at` set and `sending_days >= 10`.
- Each step is recorded once in the settings document, `outreach_warmup_log[mailbox_id] = [{"to": 20, "at": iso}]`, for the summary.
- If R2 fails: no change; `outreach_warmup.status()` reports the unmet measure.
- A complaint or pause already resets a boosted inbox to 20 (OUT-19 G); unchanged.

**A2. No hidden caps.**
- `register_mailbox` with no `daily_cap` registers **20** (no extra limit; the warm-up decides). The wizard stops sending 5.
- A new campaign with no `daily_cap` gets **20**.
- A recheck without a cap still never changes the owner's limit (unchanged).
- **Existing rows are not changed by code** (a 5 the wizard chose can't be told from a 5 the owner chose): the Settings screen shows which limit is binding and offers one tap, "Let the warm-up decide (20)" (B3). Mike taps it for MSC's two inboxes after merge.

**A3. One switch for the whole business** (`outreach_autopilot`, settings key `outreach_autosend = {"on": true, "granted_by", "granted_at"}`).
- `grant_business(owner)`: only the active owner, only once R4 holds; refused 409 "Approve N more emails yourself first".
- While on, **every** campaign in status `ready` with owner-approved wording sends automatically. Wording edits don't switch it off (OUT-28 E3). The existing per-campaign grants keep working.
- **Re-read at every send** (as OUT-11): the grantor is still the active owner, the business is entitled, outreach not paused, the switch still on.
- Switching on **withdraws the waiting cards Aria raised** (this business's `send_outreach` cards in `proposed`, `proposed_by IS NULL`, no `raised_by`, no `automation`) by dismissing them, so automatic sending can take those emails. Cards the owner raised are left.
- **Switching off is off:** it also removes every OUT-11 per-campaign grant (Codex review 1), so nothing sends automatically afterwards. Aria goes back to raising cards (A4). Who may switch off: as `revoke` today.
- **Re-read at the claim, under its lock** (as OUT-11's `aria_actions` path does for campaign grants): a switch-off, the owner leaving, lost entitlement or Pause all that happens during the reply search stops that send. A switch-off during a send is never undone by the pace write.
- **Replies are never automatic** (unchanged).
- Aria asks once: when R4 first holds and the switch is off, `status_business()` returns `offer: true` until the owner says yes or "not now" (`outreach_autosend_offer_dismissed_at`; offered again after 7 days).

**A4. Cards only for today's room.** `_prepare_cards` raises, per inbox, at most `room = mailbox_daily_cap − cold emails held or sent today on that inbox − open send cards on that inbox`, and never more than the brand's remaining day; the longest-waiting email (`next_due_at`) first. No room (weekend, before today's check, cap 0): no cards. The rest wait, unchanged, for a later day. With automatic sending on (A3 or a campaign grant), no cards at all (unchanged rule, now business-wide).

**A5. The gap.** Automatic sends: at least **90 seconds** apart plus a random 0–30 seconds (`MIN_GAP = 90s`, `RANDOM_GAP = 30s`); `claim_pace` enforces the minimum at the claim. The scheduler calls `run_due` every loop (about 60 seconds), not every 2 minutes.

**A6. Specific refusals.** No refusal on the send path says "Outreach is not currently eligible". Each condition in `reserve_outreach_usage` and `mailbox_daily_cap`'s callers has its own message, naming the inbox:
- not registered: "This inbox isn't set up for outreach";
- off or paused: "<inbox> is paused: <reason>";
- today's check not passed yet: "Today's inbox check for <inbox> hasn't run yet: it runs from 7am on weekdays";
- a failing record: "<inbox> failed today's check: <SPF|DKIM|DMARC|domain|From address>";
- the day's limit: "<inbox> has sent today's <n> (warm-up limit)" / "(your limit for this inbox)" / "(this campaign's limit)" / brand / month, each saying it goes again tomorrow.
Status codes unchanged (409).

**A7. Reply content** (opt-out handling, therefore RED).
- Providers gain `fetch_body(account, provider_message_id) -> {"body_text", "body_html"}` (Gmail `format=full`, reusing `assistant_tools._extract_gmail_body`; Graph already stores bodies).
- In `outreach_replies` capture, **before** the lock, each candidate message (from a contacted prospect's address, in this business) with no `body_text` has its body fetched through the provider of **the account it arrived in** (`outreach_send.get_provider_for_account`) and stored on its `email_messages` row (12,000 characters at most). Only candidates: no other mail is fetched. **Opt-out detection and classification read the whole fetched text**, before it is cut for storage.
- Then opt-out detection and classification run on the real body, as designed. A fetch that fails leaves the body NULL and the reply goes to the owner as today ("Reply needs owner review"), never guessed.
- `outreach_replies.original(session, business, reply_id, fetch=None)`: the reply detail (`outreach_read`, API and Aria's tool) calls it when the stored body is missing (replies captured before this fix, or while the provider was down). It fetches once and stores; **if the body now shows an opt-out, the prospect is suppressed then and any waiting email to them withdrawn**, exactly as at capture. On failure: "Couldn't load this email from <provider> just now" instead of "Original content unavailable".
- Gmail `fetch_body`: `format=full`; the `text/plain` part of a multipart message; HTML-only turned into text; attachments ignored.

## Part B (AMBER, UI)

**B1. Home: outreach cards as summary lines.** One "Outreach: N emails ready for you (M left today)" panel; each email is one line (name, company, subject, first line) with **Show full email** to expand the whole draft, and Approve / Skip. No full cards.

**B2. Home: the daily summary** once automatic sending is on (from a new `outreach_dashboard.today()`): sent today per inbox against its limit, replies, bounces, any step up ("ops@ now sends 20 a day") or hold ("staying at 10: 1 bounce in 14 days"), next step and when; **Open outreach** link. The per-email "sent automatically" lines collapse into it.

**B3. Outreach settings.** The business-wide switch (with Aria's one-time ask on Home). Per inbox: today's limit and what sets it (warm-up, your limit, provider), the step and sending days, the next step and roughly when, the one-tap "Let the warm-up decide (20)", and **Choose 30 / 40 a day** when the boost allows it. The per-campaign switch moves out of the wizard. Number fields refuse an empty or out-of-range value inline (the 422 in the logs was an empty field sent as 0).

## Part C (GREEN, logging)

- Log to **stdout**, so Railway marks INFO as info.
- `httpx`, `httpcore`, `twilio.http_client` at WARNING: no request lines, so no prospect addresses in the logs.

## Tests (written first; `backend/tests/test_out29_*.py`)

Part A, each on the OUT-6 harness (fake provider, pinned clock, the real `aria_actions` path):
1. Ladder: 4 sending days → cap 5; 5 → 10; a passing daily check at 10 sending days with a clean record → stage 20, cap 20, logged once; a second check doesn't log again.
2. R2: a 2% bounce rate, a complaint, a failing check or a pause at 10 sending days → stays 10, `status()` names why.
3. Stage 20 reached automatically sends 20 (send 20 accepted, 21st refused with the warm-up message); a by-hand review is not needed.
4. Boost: an automatically reached 20 counts towards the unchanged boost (28 days, 200 clean cold emails), not before.
5. Hidden caps: registering without a cap stores 20; a campaign without a cap stores 20; an owner's explicit 5 still binds and its message says so.
6. Business switch: refused before 5 hand-approved accepted sends (any campaign); granted by the active owner only; staff/admin refused; with it on, a second campaign with no grant sends automatically; revoked → the next send is refused; a former owner's switch is void.
7. Switching on dismisses Aria's waiting cards and leaves an owner-raised card.
8. A4: with room 2 and 5 due enrolments, 2 cards are raised; with 2 already open, none; weekend and before today's check, none; with the switch on, none.
9. A5: two automatic sends 60 s apart → the second waits; 90 s → it goes; the scheduler gate is 60 s.
10. A6: each refusal condition gives its own message; none is "Outreach is not currently eligible".
11. A7: a Gmail reply stored without a body → capture fetches and stores the body; "please remove me" in the body suppresses the prospect; a question is classified; a fetch failure hands it to the owner with the body still NULL; no non-candidate message is fetched; the reply detail backfills once.
12. Replies are never sent automatically with the switch on.

Part B/C: vitest for the summary line (collapsed by default, expands to the full draft) and the settings field validation; a pytest that `db.py` logs to stdout and the three noisy loggers are at WARNING.

## Out of scope

- The WhatsApp "Email action required" alert cadence (LOG-1).
- Per-inbox (rather than per-business) automatic-send pacing.
- Raising the per-brand daily limit above 20 independently of the boost.

## Verification

`./check.sh full` green; the Part A tests fail first only because the behaviour is missing (Codex checks), then pass. Mike's click-through after merge: Settings → MSC ops@ → "Let the warm-up decide (20)"; Home shows the summary lines; the next morning's check moves ops@ to 20 once it has 10 sending days; a reply shows its text.

## Status

- Codex test reviews 1–3: CHANGES REQUESTED, each answered (`audits/OUT-29-CODEX-REVIEW-1..3.md`). Review 3's findings answered in 283eefd; Mike asked for a fourth check (10 Dec 2026).
- **Mike, 10 Dec 2026: "yes, tests do describe what I want."** (RED gate 2.)
