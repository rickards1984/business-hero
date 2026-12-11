# OUT-30: outreach you can read at a glance — today first, one daily limit, no stray Approve buttons

**Tier:** Part A is **RED** (automatic sending, sending limits). Part B is AMBER (UI). Part C is a dependency note only. **Builder:** Claude (tests: Opus; implementation: Sonnet). **Reviewer:** Codex. **Tests first** for Part A; Mike reviews the failing tests before any implementation.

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

OUT-29 A2 stopped *new* campaigns getting 5 (`outreach_setup.py:1153`) and added "Let the warm-up decide (20)" for **inboxes**, but deliberately left existing rows alone. The MSC campaign was created before OUT-29 with `daily_cap = 5`, and nothing offers to lift it. So the dashboard's "ops@: 5 of 10 sent today" really means "finished for today", and nothing says so.
- Settings copy says "after that you can choose 30 or 40", but every limit field accepts 1–20; Research says "up to40" (missing space).

**F2. The counts disagree.** Aria home: "In the last week I sent 5 outreach emails automatically". Outreach Results, this week: 15 emails sent, 1 person contacted. Pipeline: 26 contacted. Each may be right for its own definition (automatic only / provider-accepted / first email in period / furthest stage), but the owner sees four numbers for one question.

**F3. The header says manual while automatic sending is on.** Every outreach tab: "Aria prepares; you decide. Every email needs your individual approval." Settings, same page: "Automatic sending: On".

**F4. The Approve error (code reading; no card was showing at walkthrough time).** With automatic sending on, `outreach_autopilot` (`run_due`, ~line 392) **proposes** a `send_outreach` card with `automation=MARKER` and then immediately **approves it itself** (`user_id=None`). If that approve raises, the card is dismissed. But if it returns a status other than done/executing, or the process stops between propose and approve, **the card stays `proposed`**. The owner's Home and Outreach "Needs you" list it with an Approve button. A human tap reaches `aria_actions.approve` (~line 769), where `payload.automation and not automatic` → 403 "Outreach is sent only when the owner approves it." The refusal is correct (an automation card must not be approved by a person under the automation's authority), but the card should never have been offered to a person.
- Other refusals with the same message: cards with `raised_by` (raised by a staff member under an owner's permission) or `authority_snapshot`.

**F5. Nothing about today on the Outreach page.** No "sent today", no next send time, no queue of who's next, no sign of research or follow-ups running. Today's numbers exist only in the Aria home card. Research activity is one "Latest:" line deep in Settings.

**F6. Developer noise on owner screens.** Raw UUIDs (`id`, `brand id`, `mailbox id`, `prospect id`, the first mailbox listed by UUID instead of its address), ISO timestamps (`2026-11-18T15:59:58+00:00`), booleans (`pause all: false`), "Unknown / unavailable", "retention policy version: 1", "sequence version". Replies: "Outreach reply · unknown", "Confidence: 0". Seen on Prospects, Replies, Opt-outs, Settings, Knowledge and Campaign settings.

**F7. Layout and brand.** Outreach is full-width while the header and Aria home are centred. Nearly monochrome; buttons are plain text ("Save daily limit", "Pause all"). Settings is one long page mixing safety switches, five kinds of limit, CC, the knowledge base, research budget, Hunter and mailbox migration. Each tab shows "Loading…" for 3–8 s.

## Diagnostic for Mike (read-only; run in the Supabase SQL editor, not by an agent)

```sql
-- Open outreach cards for MSC and why a person can or can't approve them
SELECT a.id, a.status, a.created_at,
       a.payload->>'automation'          AS automation,
       a.payload->>'raised_by'           AS raised_by,
       (a.payload ? 'authority_snapshot') AS has_authority_snapshot,
       a.payload->>'campaign_id'          AS campaign_id
FROM aria_actions a
JOIN businesses b ON b.id = a.business_id
WHERE b.name ILIKE 'Multi Skilled%'
  AND a.action_type = 'send_outreach'
  AND a.status = 'proposed'
ORDER BY a.created_at DESC
LIMIT 50;
```

Confirms which of F4's paths produced the cards Mike saw. The tests below cover every path either way.

## Decisions for Mike

- **D1. The campaign limit.** Recommended: **a campaign has no limit of its own by default**; the owner sees **one number per inbox** ("ops@ sends up to 10 today: warm-up step 2 of 3") and may set "my limit for this inbox". The brand and business limits remain as safety ceilings in an Advanced section. Existing campaigns with a cap the wizard set (5) get the same one-tap "Let the warm-up decide" OUT-29 gave inboxes; Mike taps it for MSC. (Alternative: keep per-campaign limits visible on Home. Not recommended: it brings back the muddle.)
- **D2. One definition of "sent".** Recommended: "sent" = emails the provider accepted, cold and follow-ups together, in UK days; "people contacted" = people whose first email went in the period. Aria home, the Outreach Today strip and Results all use `outreach_dashboard` for both. "Automatically" becomes a detail, not a separate count.
- **D3. What "about to be sent" shows.** Recommended: the next 10 in order (company, role, which email of the 3, roughly when) and "N more waiting for tomorrow". Names on tap, not in the list (shoulder-surfing on a phone).
- **D4. Colour.** Recommended: the login page's blue→indigo as the accent; green = sent/healthy, amber = waiting/held, red = failed/opted out; numbers in large type. No new palette.

## Part A (RED, tests first)

**A1. A person is never offered a card only the automation may approve.**
- Every list that offers Approve (Home "Needs you", Outreach "Needs you"/approvals count, Aria's own card list, the API that feeds them) excludes `send_outreach` cards that a person can't approve: `automation` set, `raised_by` set, or `authority_snapshot` present. They are counted separately as "queued to send automatically".
- **Stranded automation cards are cleared.** An automation card still `proposed` more than **10 minutes** after it was raised is dismissed by `outreach_autopilot` (on its next loop, under the card's lock), its pace token released, and the enrolment left due so the next run can take it. Logged once per card.
- `run_due`: a non-done approve result dismisses the card it raised, as a refusal already does.
- The 403 in `aria_actions.approve` is unchanged (it's correct); its message becomes: "Aria is sending this one automatically; there's nothing for you to approve." If someone does reach it, the reply says so.
- Switching automatic sending **off** turns any still-proposed automation cards into ordinary cards only by dismissing them; Aria raises fresh owner cards (OUT-29 A4) on the next run. A card never changes authority in place.

**A2. One daily limit (per D1).**
- `outreach_limits.today(session, business, moment)` → per inbox: `limit`, `sent`, `left`, `binding` (`warmup | owner_inbox | campaign | brand | business | provider | paused | check_not_run | weekend`), `next_step` (`{"to": 20, "after": "<date>"}` or the reason it's held), and per campaign whether its own cap binds. One function; Home, Outreach and Aria's tool all read it.
- Campaign one-tap: `PATCH` campaign `daily_cap: null` → "no limit of its own" (the inbox decides). Owner only. Refused while the campaign is being sent (existing lock). Lowering stays possible.
- Limit fields: range and copy agree. If boost steps (30/40) are available for an inbox, its field allows them; otherwise 1–20 and the text doesn't promise more.

**A3. One count of "sent" (per D2).** `outreach_dashboard.build` and the Aria home summary compute "sent" and "contacted" from the same function; Aria's "In the last week I sent N" uses it and says "including N automatically" only as detail.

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

**B5. Look and feel.** Same centred width as the rest of the app; D4 colours; real buttons (primary/secondary); skeletons instead of "Loading…"; numbers large, labels small; one accent per card.

## Part C (dependency, not built here)

Positive reply → push to Mike's phone messenger with Aria's suggested reply as a card (never sent without his tap). Needs MSG-1c (messenger delivery). Recorded in `docs/MSG-1-TICKET.md` follow-ups; OUT-30 only exposes `outreach_replies` positive events in a form MSG-1c can subscribe to (no new delivery code).

## Tests (written first)

Part A, `backend/tests/test_out30_*.py`, on the OUT-6/OUT-29 harness (fake provider, pinned clock, real `aria_actions`):
1. An automation card left `proposed` is not in Home's or Outreach's approval list or count; it is in "queued automatically".
2. Same for a `raised_by` card and an `authority_snapshot` card.
3. A stranded automation card older than 10 minutes is dismissed on the next autopilot loop, its pace token released, the enrolment still due; younger than 10 minutes, untouched; one log line.
4. `run_due` with an approve that returns a non-done status dismisses the card it raised.
5. A person approving an automation card: 403 with the new message; nothing sent.
6. Switching off: still-proposed automation cards are dismissed; the next run raises owner cards within today's room; no card changes authority.
7. `outreach_limits.today` names the binding limit for each of: campaign 5, owner inbox limit, warm-up, brand, business, paused, check not run, weekend; `left` never negative.
8. Campaign `daily_cap: null` by the owner → the inbox decides (sends up to the warm-up limit); by staff → 403; existing explicit caps unchanged by code.
9. Field ranges: a 30 is refused unless the inbox's boost allows it.
10. One count: a week with 3 owner-approved and 5 automatic accepted sends → Aria home says 8 (5 automatically), Outreach Results says 8, contacted counts first emails only.

Part B, Playwright: Outreach Home, Emails and Settings at 375 px have no horizontal scroll (`scrollWidth <= clientWidth`). Part B, vitest: owner screens render no UUID (`/[0-9a-f]{8}-[0-9a-f]{4}-/`) or ISO timestamp (`/\d{4}-\d\d-\d\dT/`) outside "Technical details"; the header copy follows the mode; Today strip shows "Done for today" when `left = 0`; sections collapsed by default.

## Out of scope

- Comms, Finance, Quotes, AI Hub polish (each gets its own walkthrough and ticket).
- The positive-reply push (Part C, MSG-1c).
- Voice.

## Verification

`./check.sh full` green; Part A tests fail first only because the behaviour is missing (Codex checks), then pass. Mike's click-through after merge: MSC → Outreach → Home shows today; Settings → Daily limits → campaign "Let the warm-up decide"; no Approve button on any automatic card; Aria home and Outreach agree on this week's count.

## Status

- Packet drafted 11 Dec 2026 (Claude). Next: Codex packet review → Mike's decisions D1–D4 → tests.
