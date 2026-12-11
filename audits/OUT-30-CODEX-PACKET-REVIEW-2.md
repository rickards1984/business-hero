# OUT-30 — Codex packet review 2 (verbatim)

Run 11 Dec 2026 against ddb1344, `codex exec -s read-only`. Final message, unedited:

Reviewed `ddb13443c6a10ac58189353d48351c0c2b763838`. Static packet/code review only; no files changed, tests run or production queries executed. **Three new approval blockers remain.**

| Review-1 finding | Status | Evidence |
|---|---|---|
| **1. Campaign PATCH/null and update semantics** | **Resolved** | [A2](/Users/michaelrickards/dev/bh2-OUT-30/docs/OUT-30-TICKET.md:118) specifies a separate cap-only PUT, stored `20`, retained version/grants and serialized admissions. This fits [mailbox_cap](/Users/michaelrickards/dev/bh2-OUT-30/backend/services/outreach_manage.py:152). The [preview binding](/Users/michaelrickards/dev/bh2-OUT-30/backend/services/outreach_send.py:218) excludes `daily_cap`, so changing only that field need not stale cards. |
| **2. Cleanup transaction and outcome matrix** | **Resolved** | [A1](/Users/michaelrickards/dev/bh2-OUT-30/docs/OUT-30-TICKET.md:103) preserves executing/terminal cards, reservations, jobs and enrolments; specifies restart-safe cleanup without pace mutation; and adds race tests. This respects the [claim commit before dispatch](/Users/michaelrickards/dev/bh2-OUT-30/backend/services/aria_actions.py:820). |
| **3. Invalid authority is not automatic work** | **Resolved in the classification/cleanup design** | [Kinds and tests](/Users/michaelrickards/dev/bh2-OUT-30/docs/OUT-30-TICKET.md:89) distinguish valid, stopped and invalid authority without converting it. This matches the combined approval/claim guards discussed below. The broad “others” wording at line 99 must follow test 2’s narrower rule: only `automatic` counts as being sent automatically. |
| **4. Limits/enforcement model** | **Partial** | [A2](/Users/michaelrickards/dev/bh2-OUT-30/docs/OUT-30-TICKET.md:114) resolves the duplicate brand/business setting, usage states and deferred 30/40 fields. The new oracle and shared-capacity contract still conflict with [actual enforcement](/Users/michaelrickards/dev/bh2-OUT-30/backend/services/metering.py:858); blocker 1 below. |
| **5. Counts, queue and timeline grounding** | **Partial** | [D2/A3](/Users/michaelrickards/dev/bh2-OUT-30/docs/OUT-30-TICKET.md:81) now define acceptance dates, periods, bespoke replies and isolation tests. A4’s new queue and research contracts are not supported by the code; blockers 2–3 below. |
| **Approve surfaces** | **Resolved** | [A1](/Users/michaelrickards/dev/bh2-OUT-30/docs/OUT-30-TICKET.md:99) covers shared `ApprovalCard`, list/get, cached-card reconciliation and tool wording, correcting review 1’s count-versus-button distinction. |
| **Diagnostic SQL** | **Resolved** | [Diagnostic](/Users/michaelrickards/dev/bh2-OUT-30/docs/OUT-30-TICKET.md:57) scopes by business ID, includes all recent statuses, raw authority values and expiry, and explicitly disclaims proving the original exception. |
| **Packet fields and verification commands** | **Resolved** | Boundaries, budget and repair limit are specified; [verification](/Users/michaelrickards/dev/bh2-OUT-30/docs/OUT-30-TICKET.md:191) gives executable commands and a recorded visual walkthrough. [check.sh](/Users/michaelrickards/dev/bh2-OUT-30/check.sh:72) does run Vitest. |

The requested design-claim checks:

- **Dismissal locking: confirmed for the specified standalone cleanup.** [dismiss](/Users/michaelrickards/dev/bh2-OUT-30/backend/services/aria_actions.py:981) performs an ordinary scoped read, a conditional UPDATE and commit. It acquires no business lock while holding the action lock, so it introduces no reverse lock dependency with approve.
- **Unreleased stranded pace token: safe.** Reservations use 90 seconds plus less than 30 seconds of normal random jitter. [_reserve_pace](/Users/michaelrickards/dev/bh2-OUT-30/backend/services/outreach_autopilot.py:284) replaces an elapsed reservation while retaining `last_claim_at`; [claim_pace](/Users/michaelrickards/dev/bh2-OUT-30/backend/services/outreach_autopilot.py:321) rejects expired/superseded tokens and enforces the minimum claim gap. A stranded token cannot permanently block sending.
- **Duplicate guards: preservation requirement is correct.** [_OPEN/open_card_enrolments](/Users/michaelrickards/dev/bh2-OUT-30/backend/services/outreach_send.py:157) are authority-independent. Precisely, they include unexpired proposed cards and all executing cards.
- **Shared business lock: confirmed.** [start](/Users/michaelrickards/dev/bh2-OUT-30/backend/services/outreach_manage.py:13) takes the settings locks through `_start`, then locks `businesses FOR UPDATE`; [prepare_claim](/Users/michaelrickards/dev/bh2-OUT-30/backend/services/outreach_send.py:393) follows that order.
- **Cap-only PUT without in-flight refusal: supported.** Existing reservations remain counted; subsequent admissions read the cap under the shared locks. There is no transport/content mutation requiring an executing-card refusal.
- **Authority presence/truthiness: confirmed against both guards together.** [_approve_outreach](/Users/michaelrickards/dev/bh2-OUT-30/backend/services/aria_actions.py:751) uses truthiness for `raised_by` and its initial authority rejection. [prepare_claim](/Users/michaelrickards/dev/bh2-OUT-30/backend/services/outreach_send.py:366) additionally rejects any `authority_snapshot` key and any manual `automation` key—even false/null. Thus “no automation” in the owner classification must mean **key absent**.
- **Research storage: fields exist, but the proposed interpretation is unsafe.** `last_run` records a scheduled-day claim; `summary` and `last_summary_at` are written separately. See blocker 3.

Only new approval-blocking problems:

1. **P2 — The new capacity oracle has no consistent expected result.**  
   [A2/test 17](/Users/michaelrickards/dev/bh2-OUT-30/docs/OUT-30-TICKET.md:115) requires the refusal to name `binding`, but its enum omits `campaign`, while explicitly testing a binding campaign cap. [_cold_limits](/Users/michaelrickards/dev/bh2-OUT-30/backend/services/metering.py:867) checks campaign capacity first.

   Shared capacity also needs an allocation definition: two inboxes sharing eight remaining brand slots can each independently admit eight, but cannot jointly promise sixteen. Specify whether per-inbox `left` is conditional headroom or allocated capacity, and define the campaign/inbox order used by the oracle. Include `campaign` or explicitly separate its refusal contract. Exercise the complete claim path for sending-hours/paused scenarios: `reserve_outreach_usage` alone does not enforce all those gates.

2. **P2 — “Coming up” cannot match the existing sender order or justify its today/backlog numbers.**  
   [A4](/Users/michaelrickards/dev/bh2-OUT-30/docs/OUT-30-TICKET.md:126) specifies global `next_due_at, id` order and only `ready` campaigns. [run_due](/Users/michaelrickards/dev/bh2-OUT-30/backend/services/outreach_autopilot.py:421) instead iterates sorted campaign IDs, includes `ready` **and `running`**, and sends at most once per business; [_due_enrolment](/Users/michaelrickards/dev/bh2-OUT-30/backend/services/outreach_autopilot.py:343) orders within each campaign.

   Consequently, the required order-comparison test fails with two campaigns whose due dates oppose their ID order. Taking the first aggregate `left` also misallocates slots across capped campaigns/inboxes, and “next weekday” is unsupported for monthly exhaustion or unresolved holds. Specify a projection of the existing scheduler and capacity constraints, with conditional wording for unscheduled work. Test opposing campaign order, running campaigns and shared/campaign caps.

3. **P2 — Today’s research timeline can report yesterday’s results as today’s.**  
   [A4](/Users/michaelrickards/dev/bh2-OUT-30/docs/OUT-30-TICKET.md:127) uses `last_run == today` with the stored summary. However, [run_due](/Users/michaelrickards/dev/bh2-OUT-30/backend/services/outreach_research.py:1629) commits `last_run` **before** executing research, without clearing the previous summary. A crash—or no eligible audiences—can leave today’s claim paired with yesterday’s numbers.

   Require a matching UK date from `last_summary_at` before presenting completed research results; otherwise show pending/unavailable status. The stored [summary](/Users/michaelrickards/dev/bh2-OUT-30/backend/services/outreach_research.py:1547) is prose, not structured found/kept totals, and successive audiences overwrite it. Display its supported facts as the latest recorded summary, or explicitly specify additional grounded storage. Add crash-after-claim, stale-summary and multiple-audience tests.

CHANGES REQUESTED
