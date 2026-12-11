# OUT-30: outreach you can read at a glance — today first, one daily limit, no stray Approve buttons

**Tier:** Part A is **RED** (automatic sending, sending limits). Part B is AMBER (UI). Part C is a dependency note only. **Builder:** Claude (tests: Opus; implementation: Sonnet). **Reviewer:** Codex. **Tests first** for Part A; Mike reviews the failing tests before any implementation.

**Outcome:** the owner sees what outreach did today and will do next, one daily limit per inbox, and never an Approve button that can't work.
**Dependencies:** OUT-29 (merged). Part C needs MSG-1c.
**Affected systems:** backend (`outreach_autopilot`, `aria_actions` list/get and messages, new `outreach_limits`, `outreach_dashboard`, `home_summary`, `outreach_manage` + router for the cap PUT); frontend (`ApprovalCard`, `OutreachPage`, `OutreachDashboard`, `OutreachToday`, settings and campaign-settings components, a shared owner-field formatter); DB: no schema change; third parties: none new.
**Non-goals:** no change to who may approve, to admission rules or limits' values, to the warm-up or boost rules, to reply handling; no migration.
**Branch:** `ticket/OUT-30-outreach-today`. **Budget band:** L (1–2 days; Part A tests ~half). **Max repair cycles:** 3 per review gate, then Mike.

**North Star:** P2/P3 (Aria proactive: shows what she did and will do, stays quiet otherwise), P4 (consent: automatic sending only under the owner's standing yes; replies never automatic). Builds on OUT-29 (merged, PR #129).

**No migration expected. No production SQL by agents**: the one diagnostic query below is for Mike to run.

## Why (Mike, 11 Dec 2026)

- "I'm still getting approval cards for emails to be sent in the dashboard for outreach, despite it being switched to automatic now?? And I just approved it and got an error message saying 'Outreach is sent only when the owner approves it'. I am the owner!"
- Daily numbers contradict each other: 20 vs 25 vs "10 a day until warmed up to 20", after weeks of sending.
- No summary of today. He wants, first: sent today, about to be sent; then week / month / all time; replies and meetings booked; Aria and the scouts (research, outreach, follow-up) visibly working.
- Summary up front, detail on click. Less noise. More colour, on brand.
- Positive replies pushed to his phone messenger with a suggested reply (Part C).
- After the walkthrough: the rest of the app "looks good, but not quite good enough … certain bits feel buggy, noisy, rushed" (each section gets its own walkthrough later; not this ticket).
- "The messenger app still needs that simplicity, but should somebody click through to the dashboard and open up the remainder of the app on the phone, it needs to look good. So this is foundational work with the UI." OUT-30 therefore sets the shared owner-screen patterns (B3, B5, B6) that later section tickets reuse.

## What we found (look-only walkthrough of MSC in production, 11 Dec 2026; code at origin/main f105b9e)

Screenshots and notes are local only (`~/Documents/BH-walkthrough-2026-12-11/`), not committed: they show prospect data.

**F1. Five limits on four screens; the hidden one binds.** For MSC ops@ today:

| Limit | Shown where | Value |
|---|---|---|
| Business daily cap | Settings, raw field "business daily cap" | 20 |
| Brand ceiling | Settings, "Daily new emails per brand (1–20)" | 20 |
| Inbox warm-up | Settings, per mailbox | 10 (20 from the next check) |
| Owner's inbox limit | Settings, per mailbox | 20 ("no extra limit") |
| **Campaign daily limit** | Emails → "Campaign settings" modal only | **5** |

OUT-29 A2 stopped *new* campaigns getting 5 (`outreach_setup.py:1153`) and added "Let the warm-up decide (20)" for **inboxes**, but deliberately left existing rows alone. The MSC campaign was created before OUT-29 with `daily_cap = 5` (shown in its settings modal). The owner can raise it there, but only through the general campaign edit, which pauses the campaign, bumps its version and clears its first-batch review (`outreach_manage.edit_campaign:72`). Nothing explains that it is the binding limit.
- "Business daily cap" and "brand ceiling" are **one setting**: `metering._cold_limits` applies `business_daily_cap` per brand (OUT-18). The screen shows it twice under two names. So the dashboard's "ops@: 5 of 10 sent today" really means "finished for today", and nothing says so.
- Settings copy says "after that you can choose 30 or 40", but every limit field accepts 1–20; Research says "up to40" (missing space).

**F2. The counts disagree.** Aria home: "In the last week I sent 5 outreach emails automatically". Outreach Results, this week: 15 emails sent, 1 person contacted. Pipeline: 26 contacted. Each may be right for its own definition (automatic only / provider-accepted / first email in period / furthest stage), but the owner sees four numbers for one question.

**F3. The header says manual while automatic sending is on.** Every outreach tab: "Aria prepares; you decide. Every email needs your individual approval." Settings, same page: "Automatic sending: On".

**F4. The Approve error (code reading; no card was showing at walkthrough time).** With automatic sending on, `outreach_autopilot.send_next` (called by `run_due`, ~line 392) reserves a pace token, **proposes** a `send_outreach` card with `automation=MARKER`, then **approves it itself** (`user_id=None`). If that approve raises `ActionRefused`, the card is dismissed. Any **other** exception (a crash, a lost connection, a deploy mid-loop) leaves the card `proposed` (Codex packet review 1). A returned `failed` is already terminal and `executing` covers an unknown provider outcome; neither leaves a card proposed. The shared `ApprovalCard` (Home, Outreach campaign settings, Assistant chat, Realtime Voice) shows Approve on any proposed card. A human tap reaches `aria_actions.approve` (~line 769): `payload.automation and not automatic` → 403 "Outreach is sent only when the owner approves it." The refusal is right; offering the button was wrong. The stranded card also blocks its enrolment (`outreach_send._OPEN`) until it expires.
- `propose` refuses a `send_outreach` card with `raised_by`, or with an automation marker not backed by a valid grant, so the other payloads the 403 names (`raised_by`, `authority_snapshot`) should not exist for outreach; any that do are legacy or invalid, and are neither the owner's nor Aria's to send.
- Outreach "Needs you" shows an approval **count** linking to Home, not buttons. Aria's `list_aria_actions` tool reports history; it calls a proposed card "awaiting owner approval", which is wrong for an automation card.

**F5. Nothing about today on the Outreach page.** No "sent today", no next send time, no queue of who's next, no follow-ups due. Today's numbers exist only in the Aria home card (`OutreachToday`). Research shows as a spend line on Home (`ResearchSummary`) and a "Latest:" line in Settings; neither says what the scouts did today.

**F6. Developer noise on owner screens.** Raw UUIDs (`id`, `brand id`, `mailbox id`, `prospect id`, the first mailbox listed by UUID instead of its address), ISO timestamps (`2026-11-18T15:59:58+00:00`), booleans (`pause all: false`), "Unknown / unavailable", "retention policy version: 1", "sequence version". Replies: "Outreach reply · unknown", "Confidence: 0". Seen on Prospects, Replies, Opt-outs, Settings, Knowledge and Campaign settings.

**F7. Layout and brand.** Outreach is full-width while the header and Aria home are centred. Nearly monochrome; buttons are plain text ("Save daily limit", "Pause all"). Settings is one long page mixing safety switches, five kinds of limit, CC, the knowledge base, research budget, Hunter and mailbox migration. Each tab shows "Loading…" for 3–8 s.

## Diagnostic for Mike (read-only; run in the Supabase SQL editor, not by an agent)

Step 1, find MSC's business id: `SELECT id, name FROM businesses WHERE name ILIKE 'Multi Skilled%';` (expect one row). Step 2, paste it below:

```sql
SELECT a.id, a.business_id, a.status, a.created_at, a.expires_at, a.updated_at,
       a.payload->'automation'                AS automation,
       a.payload->'raised_by'                 AS raised_by,
       a.payload->'authority_snapshot'        AS authority_snapshot,
       a.payload->>'campaign_id'              AS campaign_id,
       a.payload->>'enrolment_id'             AS enrolment_id
FROM aria_actions a
WHERE a.business_id = '<MSC business id>'
  AND a.action_type = 'send_outreach'
  AND a.created_at > now() - interval '14 days'
ORDER BY a.created_at DESC
LIMIT 100;
```

It lists every outreach card of the last 14 days, not only open ones, so stranded-then-expired or dismissed automation cards show too. It cannot prove *why* a card was stranded (no exception is stored); the tests cover every path either way.

## Decisions for Mike

- **D1. Limits the owner sees.** Recommended: **one number per inbox** ("ops@: up to 10 today, warm-up step 2 of 3") plus "my limit for this inbox". The per-brand limit (today shown twice, as "business daily cap" and "brand ceiling") appears once, in an Advanced section. A campaign's own limit is shown only when it is the one binding, with a one-tap **"Let the inbox decide"** that sets it to 20 (A2). Mike taps it for MSC.
- **D2. What "sent" means, everywhere.** Recommended: "emails sent" = outreach emails (first emails and follow-ups) the provider **accepted**, by the UK date of acceptance; **your replies to people are counted separately** ("replies you sent"), not in "emails sent". "People contacted" = people whose first email was accepted in the period. Periods: **Today** (UK date), **Last 7 days** (today and the six UK dates before it, as Results does now), **This month** (from the 1st, UK), **All time**. Aria home's "in the last week I sent N" changes to this definition ("N, M of them automatically").
- **D3. "Coming up".** Recommended: the emails due today in the order they will go (company, role, which email of the 3), at most 10 shown, then "N more due today" and "N waiting for the next weekday". **No clock times** except the next automatic send ("next in about 2 min"), which is real (the pace). Names on tap, not in the list (phones get looked over).
- **D4. Colour.** Recommended: the login page's blue→indigo as the accent; green = sent/healthy, amber = waiting/held, red = failed/opted out; numbers in large type. No new palette.

### Mike's decisions (11 Dec 2026)

- **D1 agreed.** But "Let the inbox decide" may not be clear to a typical user. Builder's wording (for Mike's test review): the button reads **"Remove this campaign's limit"**, with one line under it that says, using live numbers, *"This campaign is limited to 5 emails a day. Remove the limit and it sends as many as ops@ allows today (10 now, rising as the inbox warms up)."* An **ⓘ** beside it **opens on tap** (hover doesn't exist on phones) and explains the inbox warm-up in two sentences. The same pattern (plain button, one live sentence, tap-to-open ⓘ) is used for every limit on the Daily limits screen.
- **D2 agreed across the board.**
- **D3 agreed.**
- **D4 agreed.** And: "take a lot of inspiration from HubSpot / Pipedrive and others for the user-friendly UI" (B7).

## Part A (RED, tests first)

**A1. A person is never offered a card they can't approve, and no card is left stranded.**

*Who can act on a proposed `send_outreach` card* (one function, `outreach_autopilot.card_kind(payload, grant_valid)`):
| Kind | Test | Shown to people as | Approve button |
|---|---|---|---|
| `owner` | **no `automation` key** (absent, not merely falsy: `prepare_claim` refuses any `automation` key on a manual send), `raised_by` absent or falsy, **no `authority_snapshot` key** | as today | yes (owner only, unchanged) |
| `automatic` | `automation == MARKER` exactly, no `raised_by`, no `authority_snapshot` key, grant still valid | "Aria is sending this automatically" | **no** |
| `automatic_stopped` | as `automatic` but the grant is no longer valid (switched off, owner left, entitlement lost) | "Automatic sending stopped; Aria will clear this" | no |
| `invalid` | anything else: `raised_by` set, `authority_snapshot` key present (even empty), an unknown or malformed `automation` value | "This can't be sent; Aria will clear it" | no |

Truthiness vs presence: `invalid` uses **key presence** for `authority_snapshot` (as `prepare_claim` does) and truthiness for `raised_by`. No kind is ever converted into another's authority; `aria_actions.approve`'s checks are unchanged, only its 403 wording becomes kind-specific ("Aria is sending this one automatically: nothing for you to approve" / "Automatic sending was switched off; this card will be cleared" / "This card can't be sent").

*Where:* the cards API (`aria_actions` list and single-card get) returns `kind` and `can_approve`; the shared `ApprovalCard` renders Approve only when `can_approve`, so Home, Outreach campaign settings, Assistant chat and Realtime Voice all follow. A card already on screen re-reads its state before Approve (existing single-card get) and swaps to the new kind. Home's approval count counts only `owner` cards; only `automatic` cards are counted as "N being sent automatically"; `automatic_stopped` and `invalid` are counted nowhere (they are cleared on the next loop). Aria's `list_aria_actions` describes each kind in its own words instead of "awaiting owner approval".

*Duplicate guards untouched:* `outreach_send._OPEN`, `OPEN_CARD_WHERE` and `open_card_enrolments()` keep counting **every** proposed or executing card, whatever its kind. Hiding a button never frees an enrolment.

*Clearing stranded cards* (`outreach_autopilot.clear_stranded(session, business, moment)`, called at the start of each `run_due` loop per business):
- Picks this business's `send_outreach` cards with `status = 'proposed'` that are `automatic` and **older than 10 minutes** (created_at ≤ moment − 10 min; exactly 10 minutes counts), or `automatic_stopped` or `invalid` at any age.
- Clears each through the existing `aria_actions.dismiss`: one conditional `UPDATE … WHERE status = 'proposed'`, no other lock, so it cannot deadlock with approve (which locks business state, then the card). If approval won (the card is `executing`, `done` or `failed`), dismiss returns 409 and the sweep leaves it alone.
- **Touches nothing else:** no enrolment step or due time, no usage reservation, no dispatch job, no message row, and **no pace change**. The pace token of a stranded attempt is not released; it simply expires (`next_at` is at most 120 s ahead). `last_claim_at` and any newer token are never touched. So a restarted worker needs no memory of its token.
- One log line per cleared card (card id, kind, age); no prospect data.
- The enrolment is free again (no open card) and the next `send_next` can take it under all the existing checks.

*In `send_next`:* an `ActionRefused` from the self-approve keeps today's behaviour (dismiss the card, release this attempt's pace token, **return** `{"sent": None, "waiting": <reason>}`). **Any other `Exception`** is handled the same way (if the card is still `proposed`, dismiss it conditionally; release **this attempt's** token only if the pace record still holds it) and is then **re-raised** to the loop's existing error handling (Codex test review 1 asked for this to be explicit). A card the approve already moved to `executing`, `done` or `failed` is never dismissed. A returned `failed` or `executing` result is left exactly as it is.

*Switching automatic sending off* (OUT-29 `revoke_business` and per-campaign revoke): after the switch commits, still-proposed `automatic` cards of this business become `automatic_stopped` by definition and are dismissed by the same `clear_stranded` call made immediately; Aria raises owner cards on her next run (OUT-29 A4, within today's room). No card changes authority in place.

**A2. One daily limit (per D1).**
- **`outreach_limits.today(session, business, moment)`** returns three levels, each read from the same rows and helpers admission reads (`mailbox_daily_cap`, `_cold_limits`, `reserve_outreach_usage`'s ceiling check, `follow`), never its own copy of the rules. Each counter is grounded in the source admission uses (Codex packet review 3):
  - **Brand:** `daily_limit`, `daily_used` (cold events this UK date, reserved + committed + unknown), `daily_left`; `month_limit`, `month_used` (cold events this UK month, as `_cold_limits` counts), `month_left`; `allowance_left` = min(`daily_left`, `month_left`). An **allowance**, shared by the brand's inboxes, never presented as a forecast of what will be sent.
  - **Inbox:** `cold_limit` (`mailbox_daily_cap`: warm-up/boost/owner limit), `cold_used`; `ceiling` (the all-mail `mailbox_ceiling`) and `all_used` (**every** outreach message today on this inbox, bespoke replies included, as `reserve_outreach_usage` counts); `headroom` = min(`cold_limit` − `cold_used`, `ceiling` − `all_used`, brand `allowance_left`), floored at 0. It is conditional ("if no other inbox of the brand sends"). `state` as before; `binding` ∈ `warmup | boost | owner_inbox | ceiling | brand_day | brand_month` (the smallest term; `ceiling` is worded "this inbox's safety ceiling for all mail, replies included").
  - **Campaign:** `limit`, `used`, `headroom` = min(campaign room, its inbox's `headroom`); `binding` adds **`campaign`** (`_cold_limits` checks the campaign first).
  - `next_step` as **conditions, not a date** ("20 a day after 2 more sending days, if the record stays clean").
- **Oracle** (through the **full claim path**, `send_next` / `aria_actions.approve` with the fake provider, so hours, pause, today's check and grants apply). **Fixture conditions, stated in the harness:** more eligible due enrolments than any limit under test; valid grants; the fake provider and reply search always succeed; the clock advanced past the pace (≥ 120 s) between sends and kept inside sending hours; and **limits that cannot change during the run**: each inbox has already had an accepted email today (so today's sending day is counted and settlement cannot step its warm-up mid-run), or its `sending_days` is not one short of a step (Codex packet review 4). A separate **transition case** covers the step: warm-up 5, `sending_days = 4`, nothing sent today, all other limits ample → the first acceptance makes it a 5th sending day and the inbox stage 10 (`settle_outreach_usage`), so the run admits **10**; `today()` before the run reports headroom 5 and `next_step` "10 a day from the next email", and after the first send reports headroom 9. Then, with `capacity` = what remains after consuming campaign, inbox and brand constraints together (computed by the test from the fixture's numbers, independently of the code):
  - (a) one campaign sending alone: admitted until refused == its `headroom`; the refusal message names its `binding`;
  - (b) one inbox, all its campaigns sending: admitted == min(inbox `headroom`, Σ campaign headrooms);
  - (c) two inboxes of one brand, all sending: admitted == min(brand `allowance_left`, Σ inbox achievable), where an inbox's achievable = min(its `headroom`, Σ its campaign headrooms). E.g. brand 20 left, two inboxes at warm-up 5 → **10**, not 20; brand 8 left, two inboxes at 10 → 8.
  - A `reserved` and an `unknown` event already today reduce every level; an open card does not (cards are not usage). In each non-`sending` `state`, the path admits 0 and `headroom` is reported as 0.
- `left = 0` alone never means "done for today": the screen uses `state`.
- **Campaign cap one-tap: `PUT /outreach/campaigns/{id}/daily-cap {"daily_cap": 1..20}`**, modelled on `outreach_manage.mailbox_cap`: `start()` (active owner, entitlement, the business row locked FOR UPDATE, the same lock admission takes), then the campaign row FOR UPDATE, update **`daily_cap` only**. No pause, no version bump, no change to its sequence, first-batch review, grants or cards. Raising calls `growth()` as `mailbox_cap` does. "Remove this campaign's limit" sends 20 (the existing value that follows the boost; no null, no migration). Lowering is the same call with a smaller number.
- In-flight sends need no refusal: an admission already made keeps its reservation; the next admission reads the new cap under the same business lock. Test: an admission paused holding the business lock → the cap change waits on it (blocked_by) → after it commits, the next admission uses the new cap.
- Refused: staff or admin (403), a former owner (403), another business's campaign (404), a value outside 1–20 or not an integer (422; the existing `strict=True` pattern), a missing body (422).
- **No 30/40 fields in this ticket.** Copy fixed instead: "1–20. Above 20 comes with the boost, when Aria offers it." (Storing an owner maximum above 20 needs its own decision: `follow()` treats ≥ 20 as "follow the boost".) "up to40" → "up to 40".

**A3. One count of "sent" (per D2).** `outreach_dashboard.counts(session, business, period, moment, brand_id=None)` is the one source; `build()`, the Outreach Today strip, Aria home (`home_summary`, today seven rolling days of automatic actions) and Aria's outreach tool all call it. Tests: accepted timestamp, not claim date, decides the day; 23:59 vs 00:01 UK, both sides of a DST change; a person first emailed before the period with a follow-up inside it (counted in sent, not contacted); imported, failed and unknown-outcome messages (not sent); a bespoke reply (in "replies you sent", not "emails sent"); brand filter; another business's messages never counted.

**A4. Grounded "Coming up" and "today" timeline** (`outreach_dashboard.today(session, business, moment)`, tenant-scoped; Aria's outreach tool reads the same):
- **Coming up is a projection of the scheduler, not a separate ordering.** `outreach_autopilot.plan(session, business, moment, limit=10)` walks the same selection `run_due`/`send_next` use (campaigns in status `ready` or `running` with a valid grant, in `run_due`'s campaign order; within a campaign `_due_enrolment`'s order; one send per loop), refactored into one shared generator so the two cannot drift, consuming A2's campaign/inbox/brand headroom as it goes. Each planned email is `today` or `waiting` with the reason that stops it (`campaign limit`, `inbox limit`, `brand limit`, `monthly allowance`, `held: <warm-up reason>`, `paused`, `outside hours`), worded conditionally ("waits for tomorrow's room" only when the reason is a daily limit). Shown only while automatic sending is on; when it's off, owner cards are the plan. Company and role only; name and email on the detail call.
- Timeline: today's accepted sends (A3 counts, automatic or approved), warm-up steps or holds from `outreach_warmup_log` and `outreach_warmup.status()`, replies received, and research: **only when `last_summary_at` falls on today's UK date** is the stored `summary` shown, verbatim as "Latest research (10:12): <summary>" (prose; no numbers parsed out of it; the latest audience's summary overwrites earlier ones, so only that one is shown). If `last_run` is today but `last_summary_at` isn't: "Research started today; no results recorded yet". Neither today: "No research today". Each line from a stored row; nothing estimated.
- Tests: another business's rows never appear; a suppressed or opted-out prospect never appears in Coming up; `plan()` equals the order `send_next` actually takes, driven loop by loop, with two campaigns whose due dates oppose their id order, a `running` campaign, a campaign at its cap and two inboxes sharing a brand limit; research: crash after the `last_run` claim (yesterday's summary not shown as today's), a stale summary, two audiences in one day (only the latest shown, with its time).

## Part B (AMBER, UI)

**B1. Outreach Home, today first** (top to bottom):
1. **Today strip**: per inbox "sent X of Y today" with a progress bar; status word (Sending / Done for today / Waiting for 9am / Paused: reason); "next email in about N min".
2. **Coming up** (D3): the next 10, expandable to the draft.
3. **Needs you**: replies waiting (with Aria's suggested answer, as today), only cards a person can act on (A1); "N queued to send automatically" as information.
4. **Aria and the scouts**: a short timeline for today: research ran at 07:10, found N, kept M (why the rest were rejected, on tap); follow-ups due today; automatic sends; any inbox step up or hold.
5. **Results**: Today · This week · This month · All time; sent, people contacted, replies, interested, meetings, won. Pipeline below, collapsed by default.
6. Spend, collapsed.

**B2. Copy follows the mode.** Automatic on: "Aria sends your approved campaigns by herself within each inbox's daily limit. Replies always wait for you." Off: today's text.

**B3. No developer fields on owner screens.** A shared `OwnerField`/formatter: UUIDs never shown (mailboxes by address, prospects by name/company, campaigns by name); dates as "18 Nov, 3:59pm"; booleans as words or switches; missing values hidden, not "Unknown / unavailable". Reply type "unknown" → "Not sorted yet"; confidence hidden below a threshold. Raw records stay available behind "Technical details" for support.

**B4. Settings in sections**, each collapsed with a one-line summary: Automatic sending · Daily limits (A2's one table) · Mailboxes · Research and budget · Hunter · What Aria knows · CC and opt-outs · Advanced (business/brand ceilings, change mailbox, Pause all repeated). Pause all stays at the top of every tab.

**B6. Phone first.** Every Outreach screen works at 375 px wide with no sideways scroll: the Today strip stacks, tables become cards, Settings sections are full-width accordions, tap targets at least 44 px. Checked at 375 and 1280 px.

**B7. Patterns from the best CRMs** (inspiration, not copies: no names, logos, layouts lifted wholesale). Borrow what HubSpot, Pipedrive and similar tools make easy: a row of KPI tiles at the top; the pipeline as stage columns with counts (Pipedrive-style), tap a stage to see the people; a single **activity timeline** per prospect (emails, replies, opt-outs, notes) and for today; sequences shown as steps; empty states that say what to do next; one primary action per screen; filters as chips. Each borrowed pattern is listed in the build notes with the screen it serves.
- **No new figures** (Codex packet review 4): tiles and steps show only numbers that already exist and are defined (A3 counts, the pipeline stages, each step's existing "Sent N · N replied (N%) · N interested" from `outreach_emails`). **Trends and new per-step rates are deferred** to a later ticket that defines their periods, denominators and reply-to-step attribution.

**B5. Look and feel.** Same centred width as the rest of the app; D4 colours; real buttons (primary/secondary); skeletons instead of "Loading…"; numbers large, labels small; one accent per card.

## Part C (dependency, not built here)

Positive reply → push to Mike's phone messenger with Aria's suggested reply as a card (never sent without his tap). Needs MSG-1c (messenger delivery). Recorded in `docs/MSG-1-TICKET.md` follow-ups; OUT-30 only exposes `outreach_replies` positive events in a form MSG-1c can subscribe to (no new delivery code).

## Tests (written first)

Part A, `backend/tests/test_out30_*.py`, on the OUT-6/OUT-29 harness (fake provider counting calls, pinned clock, the real `aria_actions` path, Postgres for the lock tests). Every A1 test asserts **provider-call count, enrolment step and due time, usage events, dispatch jobs and the pace record**, not only the card's status.

A1, kinds and screens
1. `card_kind` for: owner card; valid automatic; automatic with the grant revoked; owner left; entitlement lost; `raised_by` set; `authority_snapshot` present and empty; present and populated; `automation` an unknown string; `automation` not a string.
2. The cards API gives `can_approve` true only for `owner`; Home's approval count counts only `owner`; "being sent automatically" counts `automatic`.
3. Approving each non-owner kind through the API directly (as a stale screen would): 403 with that kind's message; nothing sent; card unchanged.
4. A card fetched as `owner`, then its campaign's grant turned on and the card replaced: the single-card get reports the new state (no stale Approve).
5. `open_card_enrolments()` still includes an enrolment whose only open card is `automatic`, `automatic_stopped` or `invalid`.

A1, clearing
6. `automatic` card 9:59 old → untouched; exactly 10:00 → dismissed; 10:01 → dismissed; one log line each.
7. `automatic_stopped` and `invalid` cards of any age → dismissed on the next loop.
8. After clearing, the next `send_next` takes the same enrolment and sends it once (provider calls = 1 overall).
9. Approval wins first: the card is `executing` (provider outcome unknown) → the sweep leaves it; no second send; usage and job unchanged.
10. Same with the card `done` and with `failed`.
11. Clearing wins during the reply search: the sweep dismisses while the approve is between `search` and `prepare` (paused); `prepare` then refuses; provider calls 0; pace token of that attempt released by `send_next`.
12. Two sweepers at once (two connections): each card dismissed once, the other gets 409, no error.
13. Pace: a newer pace token and `last_claim_at` written by another attempt survive a sweep unchanged.
14. Restart: a card proposed, the worker process gone (no token in hand), 10 minutes pass → cleared; pace record untouched; the enrolment sends on the next loop.
15. `send_next` with the self-approve raising a non-`ActionRefused` exception: card dismissed, this attempt's token released, exception re-raised; with a returned `failed` or `executing`: card left as is.
16. Switching automatic sending off (business-wide and per campaign): proposed automatic cards are dismissed straight away; the next run raises owner cards within today's room; no card's payload changes.

A2, limits
17. `today()` oracle, cases (a)–(c) of A2 through the full claim path under the stated fixture conditions, for: brand 20 left with two inboxes at warm-up 5 (10 admitted); two campaigns capped at 2 each on a roomy inbox (4); warm-up 10 with ceiling 10 and nine bespoke replies already accepted today (1, binding `ceiling`); 10 daily slots with 1 monthly slot left (1, binding `brand_month`); the warm-up transition case (10); warm-up 5 and 10; boost 30; owner inbox limit 3; campaign 5 binding (refusal names `campaign`); brand limit 8 shared by two inboxes (each shows headroom 8; together they admit 8); two campaigns on one inbox (one at 2, the other at 20: the inbox still gives its full limit); one `reserved` and one `unknown` event already today; an open card (does not reduce headroom); provider ceiling; monthly allowance; paused, outside hours and check-not-run (0 admitted, headroom 0).
18. `state` for: paused, check not run (before 07:00), check failed, weekend, after 17:00, not registered, done for today; `left` never negative.
19. Campaign cap PUT: owner raises 5 → 20 → admissions follow the inbox; nothing else on the campaign changes (status, version, sequence, first-batch review, grants, open cards); lowering 20 → 3 binds at 3.
20. Campaign cap PUT refused: staff, admin, former owner (403); another business's campaign (404); 0, 21, "20", 20.5, null, missing body (422).
21. Lock: an admission paused holding the business row lock → the PUT is blocked by it → after commit the next admission sees the new cap.

A3/A4, counts and today
22. The D2 cases in A3 (accepted vs claim date, UK midnight, DST, first email before the period, imported, failed, unknown, bespoke reply, brand filter, another business).
23. Aria home, Outreach Today, Results and Aria's tool give the same numbers for the same period.
24. Coming up: `plan()` equals `send_next`'s actual order loop by loop in the A4 cases; waiting reasons match the refusal `send_next` meets; no suppressed, opted-out, open-card or other-business prospect; names absent from the list, present on detail.
25. Timeline lines each match a stored row; research shown only with `last_summary_at` today (crash-after-claim, stale summary and two-audience cases); another business's research or sends never appear.

Part B, vitest (`cd frontend/client && npx --no-install vitest run`, part of `./check.sh`). Part B is AMBER: these tests pin its contracts (the card's Approve rule, the owner-field formatter, the header and state words, the limit row and its ⓘ, the home lines). Rendered-screen coverage of B1 section order, B3 on each of the seven screens and B4's sections is written **with** the implementation and checked at Codex code review and in the 375/1280 px walkthrough:
- `ApprovalCard` renders Approve only when `can_approve`; each non-owner kind shows its line and no button.
- Owner screens render no UUID (`/[0-9a-f]{8}-[0-9a-f]{4}-/`) or ISO timestamp (`/\d{4}-\d\d-\d\dT/`) outside "Technical details", for Home, Prospects, Emails, Replies, Opt-outs, Settings and Campaign settings with fixture data.
- Daily limits: the campaign row shows "Remove this campaign's limit" only when `binding = campaign`, with the live sentence (fixture numbers); the ⓘ opens on click/tap and closes again.
- Header copy follows the mode; the Today strip shows each `state`'s words, never "done" for paused or unchecked; Settings sections collapsed by default.
- Phone width: there is no Playwright in this repo, and adding it is out of scope. B6 is checked by the builder's look-only Chrome walkthrough at 375 px and 1280 px of every Outreach screen (screenshots kept locally, listed in Completion evidence).

## Out of scope

- Comms, Finance, Quotes, AI Hub polish (each gets its own walkthrough and ticket).
- The positive-reply push (Part C, MSG-1c).
- Voice.

## Verification

`./check.sh full` (pytest, ruff, tsc, vitest, deploy traps); `.venv/bin/python -m pytest backend/tests/test_out30_*.py -v`; the 375/1280 px walkthrough above. `./check.sh full` green; Part A tests fail first only because the behaviour is missing (Codex checks), then pass. Mike's click-through after merge: MSC → Outreach → Home shows today; Settings → Daily limits → campaign "Let the warm-up decide"; no Approve button on any automatic card; Aria home and Outreach agree on this week's count.

## Status

- Packet drafted 11 Dec 2026 (Claude).
- Codex packet review 1: CHANGES REQUESTED (`audits/OUT-30-CODEX-PACKET-REVIEW-1.md`); answered in this revision (table below).
- Codex packet review 2: CHANGES REQUESTED, three P2s (`audits/OUT-30-CODEX-PACKET-REVIEW-2.md`), answered below.
- Codex packet review 3: CHANGES REQUESTED, two P2s on the limits oracle (`audits/OUT-30-CODEX-PACKET-REVIEW-3.md`); answered below. Three packet cycles used; **Mike agreed a 4th Codex check** and decided D1–D4 (11 Dec 2026, above). Codex packet review 4: CHANGES REQUESTED, two P2s (`audits/OUT-30-CODEX-PACKET-REVIEW-4.md`), answered below.
- **Mike, 11 Dec 2026: packet accepted** after review 4's answers ("Approve ticket, write tests"). Next: failing tests (Claude, Opus) → Codex test review → Mike's yes → implementation (Sonnet).
- **Failing tests written** (11 Dec 2026): `backend/tests/test_out30_cards.py` (A1, 46), `test_out30_limits.py` (A2, 37), `test_out30_counts.py` (A3–A4, 27), `test_out30_rls.py` (Postgres locks, 2), `frontend/client/src/components/Out30.test.tsx` (Part B, 25). Every failure is a missing function, module or behaviour; the few that pass today are guards on behaviour that must not regress (the duplicate-card guard, returned failed/executing cards left alone, staff refused, owner cards keep Approve).

### Codex packet review 1: where each finding is answered

| Finding | Answer |
|---|---|
| 1 P1 campaign PATCH rejects null; edit pauses and bumps version | A2: a dedicated cap-only PUT modelled on `mailbox_cap`; "let the inbox decide" stores 20 (no null, no migration); nothing else on the campaign changes; tests 19–21 |
| 2 P1 cleanup transaction and outcome matrix | A1 clearing: conditional dismiss only, no pace/usage/job/enrolment changes, no second lock; any exception in `send_next`; executing/failed untouched; tests 6–16 |
| 3 P1 invalid payloads aren't automatic work | A1 kinds table: `automatic`, `automatic_stopped`, `invalid`, each with its own words and message; presence vs truthiness stated; all cleared, none converted; tests 1–3, 7 |
| 4 P2 limits model | brand and business cap are one setting (F1, D1); `today()` defined from admission's own helpers with an admit-until-refused oracle and shared-capacity cases; `state` separate from `left`; no 30/40 fields; tests 17–18 |
| 5 P2 counts, queue and timeline grounding | D2 defines sent/contacted/periods and excludes bespoke replies; A3, A4 sources named and tenant-scoped; no estimated clock times; tests 22–25 |
| Approve surfaces | F4 corrected; `ApprovalCard` (Home, campaign settings, chat, voice) and the single-card re-read; `list_aria_actions` wording |
| Diagnostic SQL | by business id, last 14 days of all statuses, raw `automation`/`raised_by`/`authority_snapshot` values, `expires_at` |
| Packet fields, commands | Outcome, dependencies, affected systems, non-goals, budget, repair cycles, commands added; no Playwright in the repo, so B6 is a recorded walkthrough |


### Codex packet review 2: where each finding is answered

| Finding | Answer |
|---|---|
| Owner kind: automation key absent | A1 table: `automation` and `authority_snapshot` by key absence |
| "Others" counted as automatic | A1: only `automatic` counted as being sent; stopped/invalid counted nowhere |
| 1 capacity oracle | A2: brand/inbox/campaign levels; inbox headroom is conditional, stated; `campaign` binding added; oracle (a)–(c) through the full claim path; test 17 |
| 2 Coming up order | A4: `plan()` shares `run_due`'s selection generator (ready + running, campaign order, one per loop) and A2 headroom; conditional waiting reasons; test 24 |
| 3 research today | A4: research shown only when `last_summary_at` is today, verbatim, latest only; pending/none wording; crash, stale, two-audience tests; test 25 |

### Codex packet review 3: where each finding is answered

| Finding | Answer |
|---|---|
| 1 oracle (c) brand allowance ≠ capacity | A2: brand figure is an allowance, not a forecast; (c) = min(allowance, Σ inbox achievable); worked examples (20 left, two warm-up-5 inboxes → 10) in test 17 |
| 2 cold-only `used`; monthly and all-mail | A2: brand month counters and `allowance_left`; inbox `ceiling` and `all_used` incl. bespoke replies; `headroom` is the min of all; `ceiling`/`brand_day`/`brand_month` bindings; fixture conditions (enrolments, grants, provider, pace-advancing clock inside hours) stated; mixed reply/cold and nearly-exhausted-month cases in test 17 |

### Codex packet review 4: where each finding is answered

| Finding | Answer |
|---|---|
| 1 limits change mid-run (warm-up step on first acceptance) | A2 fixture conditions exclude step-crossing records; separate transition case (warm-up 5, 4 sending days → 10 admitted, headroom 5 → 9 after the first send) in test 17 |
| 2 B7 ungrounded numbers | B7: no new figures; only existing defined counts; trends and per-step rates deferred to a later ticket |

### Codex test review 1: where each finding is answered

| Finding | Answer |
|---|---|
| 1 P1 test 11 false pass | the sweep runs after `search_before_claim` returns (outside its error handling); the clock doesn't move; asserts the sweep dismissed, `prepare` was reached and refused, enrolment/usage/jobs/messages unchanged, own slot released |
| 2 P1 limits fixtures (campaign cap 5; provider-count; global reserved check) | campaign set to 20 where the inbox must bind (boost, held/unknown, transition); `go()` counts this run's sends; a scoped provider checks this dispatch's durability (reserved = held before + 1). All 13 oracle numbers were confirmed reachable by driving today's admission alone (throwaway check, not committed) |
| 3 P1 test 12 recursion; PG barrier | re-entry flag set before the competing sweep; on Postgres both sweepers must reach `dismiss` for the card (barrier inside `dismiss`) and `reached == 2` |
| 4 P1 weak safety assertions | test 8 checks enrolment step, usage, job and later loops; tests 9–10 run the sender afterwards; new: another business's stranded card untouched; error after commit leaves `done`; a newer slot is never released; `run_due` itself clears (wiring); executing cards still guard; no-room revoke; full ledger in test 15 |
| 5 P1 test 21 lock identity | holder pid captured; the cap change must be in `pg_blocking_pids` of that pid and its query must be the businesses `FOR UPDATE`; `finally` releases; new Postgres test: a dismiss during an in-flight approval waits and gets 409 |
| 6 P2 owner_left, brittle home test, exception contract | the replacement owner approves; separate departed-owner refusal; the source-identifier test replaced by Aria's `get_outreach_dashboard` tool test plus the vitest home lines; A1 now states ActionRefused → returned, other Exception → re-raised |
| Numbered gaps | added: entitlement → stopped (1); home approval count (2, vitest); malformed and populated-snapshot approvals (3); owner card → switch on → re-read (4); log age, no prospect data (6); post-DST midnight, two emails one person (22); Aria tool (23); address-only opt-out, plan vs actual sends at a campaign cap, 10 shown + overflow, no clock times (24); exact sent counts, warm-up step and replies today, research at UK midnight (25); admin, entitlement, first-batch review preserved (19–20); before-07:00 and required `not_registered` (18) |
| Part B breadth | Part B is AMBER; contracts pinned now (plus the limit row's click storing 20 and the home approval count); rendered-screen coverage comes with the implementation and is checked at code review and the walkthrough (stated in Tests) |

### Codex test review 2: where each finding is answered

| Finding | Answer |
|---|---|
| P1 held/unknown reads `all_used` before its source row exists | the inbox's `outreach_daily_usage` row is inserted before `today()` is called |
| Carry-forward partials fixed now | test 11 requires the claim's refusal to be an `ActionRefused` 404/409 (card no longer proposed); test 8 checks the job is `completed` and nothing more is due; two-audience research checks the latest time; the Postgres dismiss race waits on `pg_blocking_pids` instead of a sleep |
| Carry-forward partials left for code review | HTTP-level route tests, rendered screens (Part B), review rows: written with the implementation and checked at Codex code review (stated in Tests) |

### Codex test review 3: APPROVED (11 Dec 2026)

No new blockers (`audits/OUT-30-CODEX-TEST-REVIEW-3.md`). Its one note on test 8 (a date-only comparison) is tightened to a real time comparison. Next: Mike's yes on the failing tests → implementation (Sonnet) → Codex code review.

- **Mike, 11 Dec 2026: yes to the failing tests** ("Yes, build it"). Implementation (Sonnet) next, then Codex code review.

### Codex code reviews

- Review 1: CHANGES REQUESTED, 7 findings (`audits/OUT-30-CODEX-CODE-REVIEW-1.md`), answered with regression tests 3f14920 and fix 12835af.
- Review 2: 6/7 resolved; withholding of opened details (`-2.md`), answered with tests 07f040d and fix de43e5c.
- **Review 3: APPROVED** (`-3.md`, 11 Dec 2026). Notes: the intermittent Postgres failure is a shared-fixture collision when suites run concurrently (run them serially); the vitest header test is load-sensitive at the 5 s default (Mike to decide on a longer timeout). Outstanding before merge: the 375/1280 px walkthrough on a preview deploy (B6).
