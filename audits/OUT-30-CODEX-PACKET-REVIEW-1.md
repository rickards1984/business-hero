# OUT-30 — Codex packet review 1 (verbatim)

Run 11 Dec 2026 against f1e551e, `codex exec -s read-only`. Final message, unedited:

Reviewed commit `f1e551e30cfbd3874d796bc663c08292f82fd8e9`. The packet needs changes before its tests can define a safe implementation. No files changed, production queries run, or tests executed; this was a static packet/code review.

1. **P1 — A2 cannot use the existing campaign PATCH as described.**  
   [CampaignPatch](/Users/michaelrickards/dev/bh2-OUT-30/backend/outreach_manage.py:44) explicitly rejects null. The recorded schema makes `daily_cap` **NOT NULL, 1–20**, and `outreach_boost.follow()` calls `int(limit)`. Research capacity and campaign copying also assume an integer.

   Choose explicitly between:
   - Mapping API `null` to the existing stored `20` sentinel, which already follows the boost; or
   - Actual nullable storage, requiring a RED migration/runbook and changes to every consumer.

   More importantly, [edit_campaign](/Users/michaelrickards/dev/bh2-OUT-30/backend/services/outreach_manage.py:72) pauses the campaign, increments its version and clears its first-batch review. It does **not** call `_in_flight`, which rejects executing cards elsewhere. Its transaction lock does not remain held throughout provider transport. Consequently, “existing lock” does not establish the promised refusal, and a successful one-tap change would currently stop automatic sending and stale existing cards/grants.

   Specify cap-only update semantics, version/grant handling, executing/unknown-send refusal, and what “lowering stays possible” means. Add tests for those behaviours, omitted versus explicit-null PATCH, stale versions, foreign tenants and inactive owners—not just owner/staff.

2. **P1 — A1 needs an explicit cleanup transaction and outcome matrix.**  
   [send_next](/Users/michaelrickards/dev/bh2-OUT-30/backend/services/outreach_autopilot.py:390) reserves pace, proposes, then approves. However:
   - Only `ActionRefused` is caught for immediate dismissal; unexpected exceptions can strand a proposed card.
   - A real returned `failed` result is already terminal. It does **not** imply that the card stayed proposed.
   - `executing` includes unknown provider outcomes and must remain protected. Test 4’s blanket “non-done” wording incorrectly includes it.

   The existing [claim path](/Users/michaelrickards/dev/bh2-OUT-30/backend/services/outreach_send.py:362) commits reservations, dispatch job and `executing` before transport. Cleanup must preserve that boundary: conditional dismissal of a still-proposed card; no resetting enrolments, deleting jobs, releasing usage reservations or retrying unknown outcomes.

   “Under the card’s lock” is insufficient when cleanup also releases pace: send approval locks business state **before** the card. Taking those locks in reverse order can deadlock. Also, the card does not persist its pace-token association or previous pace value; those currently live in the attempt’s local/session state. Specify how a restarted sweeper identifies its own token and preserves newer reservations and `last_claim_at`.

   Required tests: cleanup wins during reply search; approval wins first; provider accepted/unknown/crashed; two sweepers; newer pace token; exactly ten minutes; restart after proposal; and cleanup with automation off or no remaining grants. Assert provider-call counts, unchanged enrolment step/due time, usage/job state and retained pacing—not only card status.

   **The existing claim guards can prevent double sends; the packet must explicitly retain them.** Hiding cards must not alter `open_card_enrolments()` or `_OPEN`, which are operational duplicate guards.

3. **P1 — Rejected authority payloads are not automatically queued work.**  
   [propose](/Users/michaelrickards/dev/bh2-OUT-30/backend/services/aria_actions.py:476) rejects `send_outreach` with `raised_by`, and accepts automation only for the exact marker with a valid grant. `raised_by` means an automation raised a tap card generally; it does not establish F4’s claimed staff provenance. `authority_snapshot` likewise does not make an outreach card eligible for automatic approval.

   A1/tests 1–2 would hide these cards and label them “queued automatically”, although neither person nor autopilot can approve them. They can continue blocking their enrolments until expiry. Define separate handling for valid automatic cards, revoked/stale automatic cards, and invalid authority payloads. Do not silently convert invalid payloads into automatic authority.

   Keep the human refusal intact and test direct API approval, stale cached cards, malformed markers, `raised_by`, and both empty and populated `authority_snapshot`. The checks differ: `_approve_outreach` uses truthiness, while `prepare_claim` rejects **presence** of `authority_snapshot`.

   The proposed replacement message is misleading for invalid or revoked cards: Aria may not be sending them. It needs condition-specific wording.

4. **P2 — A2’s limit model does not match the enforcement model.**  
   [Metering](/Users/michaelrickards/dev/bh2-OUT-30/backend/services/metering.py:858) applies `business_daily_cap` **per brand**. F1’s business cap and brand ceiling are two presentations of the same setting, not independent daily ceilings.

   Define `limit`, `sent` and `left` precisely for multiple campaigns sharing an inbox and multiple inboxes sharing a brand. Include reserved/unknown usage, waiting cards, monthly allowance, provider/all-mail ceiling, failed health checks and sending hours. A single campaign’s cap must not incorrectly cap the entire inbox.

   Test 7 omits provider limits despite including them in the contract. It also needs shared-capacity cases and agreement with actual send admission. `left = 0` cannot always mean “Done for today”: paused and unchecked inboxes also have zero capacity.

   Allowing numeric 30/40 needs a separate storage/enforcement decision: mailbox fields are currently constrained to 1–20, and `follow()` treats **every value ≥20 as following the current boost**. Simply allowing 30 would not reliably express “my maximum is 30” at boost 40.

5. **P2 — A3 and the new queue/timeline need stronger grounding contracts.**  
   [Home](/Users/michaelrickards/dev/bh2-OUT-30/backend/services/home_summary.py:151) counts automatic completed actions over a rolling seven-day interval. [Results](/Users/michaelrickards/dev/bh2-OUT-30/backend/services/outreach_dashboard.py:159) counts accepted live messages over seven UK calendar dates and currently includes bespoke replies. Today’s counters exclude bespoke replies and use usage-event send dates.

   D2 must decide whether bespoke replies count and define the period boundary. Test accepted timestamps versus claim dates, UK midnight/DST, first contact before the period with follow-ups inside it, imported/failed/unknown messages, brand filters and tenant isolation.

   B1/D3 also need defined, tenant-scoped sources for queue ordering, estimated send times, tomorrow’s backlog and research events, with Aria read access and database-grounding tests. A calendar date for warm-up advancement cannot be guaranteed from sending-day counts and conditional health evidence.

The remaining “What we found” checks:

| Claim | Verification |
|---|---|
| **F1: campaign 5 binds** | Correct if that row is 5. Setup now defaults new campaigns to 20; existing explicit caps remain. Campaign settings already permit manually raising it, so “nothing offers to lift it” overstates the gap: the missing feature is the explanatory one-tap action. MSC’s actual values were not independently verified. |
| **F2: differing counts** | Different definitions are confirmed. The production figures themselves remain walkthrough evidence. Pipeline is the current furthest-stage distribution, not a period send count. |
| **F3: manual header** | Confirmed: unconditional copy in [OutreachPage](/Users/michaelrickards/dev/bh2-OUT-30/frontend/client/src/pages/OutreachPage.tsx:49). |
| **F4: proposal/approval/refusal** | Core mechanism confirmed, with the exception/result and provenance corrections above. It occurs in `send_next`, called by `run_due`. |
| **F5: no Today panel** | Confirmed for Outreach. But research activity is also displayed on its Home through `ResearchSummary`; it is not only deep in Settings. |
| **F6: developer fields** | Confirmed by generic `RecordText` rendering, including UUIDs, raw dates, booleans and missing-value text. |
| **F7: presentation** | Loading text and uncontained controls/layout are supported by source. Exact production appearance and 3–8-second timings were not verified. |

**Approve surfaces need correcting in the packet.** Outreach “Needs you” shows an approval **count linking to Home**, not individual Approve buttons. Actual card renderers include Home, Outreach campaign settings, Assistant chat and Realtime Voice. Aria’s `list_aria_actions` tool reports history rather than rendering buttons; its “awaiting owner approval” meaning still needs correction. Filtering only the list API leaves cached/chat/voice cards able to display controls; cover the shared `ApprovalCard` and individual-card reconciliation too.

**The diagnostic SQL is schema-correct and read-only.** `businesses.name` and JSONB `aria_actions.payload` support the query. However, it cannot prove how an earlier card was stranded: it only shows currently proposed rows. Include `business_id`, `expires_at` and actual authority value; identify the exact MSC business rather than relying solely on a name prefix. Key presence is not equivalent to the approval guard’s truthiness check. No production execution was performed.

The RED classification, independent review and tests-first gate align with AGENTS.md and OUT-29. Before test approval, resolve the decisions above and add the packet’s missing budget/repair-cycle and affected-system boundaries. Specify executable Vitest/Playwright commands alongside `check.sh full`, and cover all promised Outreach screens at both widths. The current ten backend test bullets omit the decisive races and contain expectations that conflict with existing state semantics.

CHANGES REQUESTED
