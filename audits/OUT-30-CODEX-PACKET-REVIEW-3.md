# OUT-30 — Codex packet review 3 (verbatim)

Run 11 Dec 2026 against 5f1f5d5, `codex exec -s read-only`. Final message, unedited:

Reviewed `5f1f5d503abc48210101dc4323f14779d05df3f3`. Static packet/code review only; no files changed, tests run or production queries executed.

| Review-2 finding | Status | Evidence |
|---|---|---|
| Owner classification requires absent `automation` key | **Resolved** | [A1](/Users/michaelrickards/dev/bh2-OUT-30/docs/OUT-30-TICKET.md:92) explicitly requires key absence, matching [prepare_claim](/Users/michaelrickards/dev/bh2-OUT-30/backend/services/outreach_send.py:375). |
| “Others” incorrectly counted as automatic | **Resolved** | [A1](/Users/michaelrickards/dev/bh2-OUT-30/docs/OUT-30-TICKET.md:99) counts only `automatic`; stopped/invalid cards count nowhere. |
| 1. Capacity oracle | **Partial** | [A2](/Users/michaelrickards/dev/bh2-OUT-30/docs/OUT-30-TICKET.md:115) adds conditional headroom, campaign binding and full-path tests. The new equations still have counterexamples below. |
| 2. Coming-up ordering | **Resolved at packet-design level** | [A4](/Users/michaelrickards/dev/bh2-OUT-30/docs/OUT-30-TICKET.md:130) now specifies campaign order, ready/running campaigns, within-campaign due order, repeated loops and shared capacity consumption. These match the sender’s ordering structure. |
| 3. Research completion/date grounding | **Resolved** | [A4](/Users/michaelrickards/dev/bh2-OUT-30/docs/OUT-30-TICKET.md:131) uses `last_summary_at`, displays only the latest stored prose and tests stale/crashed/multiple-audience cases. This matches [_record_summary](/Users/michaelrickards/dev/bh2-OUT-30/backend/services/outreach_research.py:1582) and the [claim-before-run behaviour](/Users/michaelrickards/dev/bh2-OUT-30/backend/services/outreach_research.py:1629). |

**The selection logic can be shared with a read-only `plan()` generator.** [run_due](/Users/michaelrickards/dev/bh2-OUT-30/backend/services/outreach_autopilot.py:448) traverses sorted campaign IDs and stops after the first successful send; [_due_enrolment](/Users/michaelrickards/dev/bh2-OUT-30/backend/services/outreach_autopilot.py:344) selects the first due active enrolment without an open card, ordered by `next_due_at, id`. A projection must restart campaign traversal after each simulated success and track simulated consumption; flattening every campaign’s enrolments once would not reproduce it. Selection can be extracted without moving proposal creation, pace reservations or claim mutations into the read path. The lock-time admission checks must remain authoritative.

Only new approval-blocking problems:

1. **P2 — Oracle (c) equates brand allowance with achievable sending capacity.**

   [A2](/Users/michaelrickards/dev/bh2-OUT-30/docs/OUT-30-TICKET.md:120) requires two inboxes together to admit exactly brand `left`. Consider a brand with 20 remaining slots and two healthy inboxes at warm-up 5, with sufficient eligible campaigns and prospects. [mailbox_daily_cap](/Users/michaelrickards/dev/bh2-OUT-30/backend/services/metering.py:699) permits five per inbox; [_cold_limits](/Users/michaelrickards/dev/bh2-OUT-30/backend/services/metering.py:900) enforces those separately. Total admission is **10, not 20**. Two campaigns capped at two each similarly admit four even if their inboxes and brand have more room.

   Specify (c) as the capacity achievable after consuming campaign, inbox and brand constraints, or explicitly restrict equality to fixtures where downstream capacity can exhaust brand `left`. Preserve brand `left` as allowance rather than implying it is a send forecast.

2. **P2 — Cold-only `used` cannot establish full-path headroom; monthly and all-mail remaining capacity need explicit treatment.**

   [A2](/Users/michaelrickards/dev/bh2-OUT-30/docs/OUT-30-TICKET.md:115) defines every `used` as today’s cold usage. Admission additionally checks:

   - **Monthly brand usage**, including previous dates: [_cold_limits](/Users/michaelrickards/dev/bh2-OUT-30/backend/services/metering.py:890).
   - **All-mail inbox usage, including bespoke replies**, against `mailbox_ceiling`: [reserve_outreach_usage](/Users/michaelrickards/dev/bh2-OUT-30/backend/services/metering.py:829).

   Concrete counterexample: warm-up 10, provider ceiling 10, zero cold sends and nine accepted bespoke replies today. `mailbox_daily_cap` returns 10 and cold `used` is zero, but only **one** further cold email can be admitted. Likewise, ten daily slots with only one monthly slot remaining admit one.

   Define inbox room explicitly as the minimum of remaining cold capacity, remaining all-mail ceiling and applicable brand daily/monthly room. Keep the distinct counters grounded in their actual sources and define the safety-ceiling binding reason. Add mixed reply/cold usage and nearly exhausted monthly fixtures; testing only a provider’s configured ceiling does not establish agreement with admission.

   The full-path oracle also needs stated fixture conditions: sufficient eligible due enrolments, valid grants, successful provider/search responses, and a controlled clock advancing past pace between sends while remaining inside sending hours. Otherwise “admitted until refused” can stop at pacing after one send, independently of headroom.

CHANGES REQUESTED
