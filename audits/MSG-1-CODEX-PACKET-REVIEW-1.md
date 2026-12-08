# MSG-1 Codex packet review 1

Reviewed commit cae450d, 2 Dec 2026. Verbatim.

**CHANGES REQUESTED**

1. **P1 — Legacy admin access defeats conversation privacy.** `docs/MSG-1-TICKET.md:57` preserves the old endpoint’s admin bypass, but both endpoints share conversations. `backend/assistant_chat.py:742` allows another user’s conversation, and `:689` loads its history. **Fix:** enforce ownership for messenger conversations through legacy paths too; test a platform admin supplying another user’s messenger conversation ID.

2. **P1 — Authorisation cannot implement its own bulk-chase criterion.** `docs/MSG-1-TICKET.md:61` accepts only explicit targets and a model-generated count before fetching data; `:80` requires exactly three qualifying invoices from “anything over 30 days”. The reply exception at `:64` also needs to bind the selected email to the owner’s named target. **Fix:** specify server-resolved target predicates, ambiguity handling, count derivation and immutable resolved IDs. Test second-reply, wrong-email, wrong-invoice, recipient, date and amount substitutions—not just unsolicited action types.

3. **P1 — Recovery can overlap a surviving worker.** `docs/MSG-1-TICKET.md:71` marks stale turns `unknown`, releasing the active-turn index, without stopping an old worker from committing or starting another call. **Fix:** define heartbeat ownership, fencing and transaction-level serialisation of recovery versus writes; reconcile written rows by operation key. Test a paused worker resuming after sweeping and after another turn starts.

4. **P1 — Durable continuation and deduplication are underspecified.** `docs/MSG-1-TICKET.md:29` stores fingerprints/results but no explicit canonical arguments, provider call IDs or model transcript; `:69` nevertheless promises transcript reconstruction. At `:64`, count checking precedes duplicate lookup, potentially refusing a legitimate replay. **Fix:** specify durable transcript storage, atomic write/result/count accounting, duplicate lookup order, and treatment of `started|failed|unknown` keys. Test commit-before-result-recording crashes and replay at an exhausted count. Clarify that `ai_chat.turn_stream_async` yields completed calls in its final `reply` (`backend/services/ai_chat.py:946`).

5. **P1 — Migration 047 is not yet an exact, safe specification.** `docs/MSG-1-TICKET.md:28` leaves types, nullability, defaults, ownership relationships and deletion rules incomplete. `:31` omits task creator/conversation provenance required by design §5.1; current tasks have neither (`backend/models.py:63`). **Fix:** supply the complete schema and constraint matrix, provenance/backfill rules, explicit grants for every touched table, and rollback procedures both before and after messenger data exists. Restoring the business-wide policy must never expose retained private cards. Preserve 037’s outreach action types and dependent keys; require actual Postgres rehearsal results, not skipped tests.

6. **P1 — Grounding through history is largely missing.** `docs/MSG-1-TICKET.md:68` and `:89` permit stored sources without requiring design §5.14’s typed references, summary preservation, “as of” labels, current-state refetching or access revalidation. **Fix:** add these acceptance criteria and edited/deleted/revoked-source tests, plus tenant/user-scoped read tools for the new data.

7. **P1 — Turn counting replaces the approved credit cap.** `docs/MSG-1-TICKET.md:74` substitutes 200 turns for the hard daily credit cap in `docs/MSG-1-DESIGN.md:247`. Compound turns have different costs. **Fix:** specify atomic per-business admission and bounded accounting across authorisation, rounds, fallback and summaries; test concurrency, retries and UK-day rollover. An alternative cap requires an explicit design decision.

8. **P2 — Disconnect and deletion contradict or omit cancellation requirements.** `docs/MSG-1-TICKET.md:70` continues after disconnect; design `:136` explicitly makes disconnect terminal. Conversation deletion at ticket `:52` does not drain running turns or prevent subsequent cards. **Fix:** follow the approved cancellation semantics or obtain a design amendment; define deletion ordering and test disconnect, delete and cancel races with running tools and approvals.

9. **P2 — Several explicit design obligations are dropped.** `docs/MSG-1-TICKET.md:61` omits §11’s full operation vocabulary, including document updates and job/schedule controls; `:66` substitutes a refusal for §5.3’s suggestion chip. Offline storage at `:102` omits draft handling and encryption where available. **Fix:** specify the complete vocabulary while disabling out-of-scope capabilities, define refusal-to-chip behaviour, and add the missing storage requirements and tests.

10. **P2 — Card and message contracts need concrete mappings.** `docs/MSG-1-TICKET.md:72` says “reply card”, but 037 permits no `draft_reply` action type; `:54` emits task messages while `:27` permits no task kind. **Fix:** explicitly map replies to an existing supported card type and tasks to a defined message payload/kind. Enumerate privacy tests for every existing endpoint and historical card state, including platform admins, revoked members and missing caller identity; `_list_aria_actions` currently receives no user identity (`backend/assistant_tools.py:3063`).

11. **P2 — Undo and RED approval gates are incomplete.** `docs/MSG-1-TICKET.md:81` tests expiry but not the promised refusal after modification. `:114` names Codex test approval without AGENTS §2’s Mike review of failing RED tests. **Fix:** require atomic Undo checks with concurrent edit/repeated-Undo tests, explicit per-action RED approval gates, and each sub-ticket’s completion-evidence field.

12. **P3 — Refresh the evidence citations.** `docs/MSG-1-TICKET.md:12` cites history loading as message saving; the save is `backend/assistant_chat.py:839`. The round limit is `:874`, and provider fallback is `:880`. The 035 policy also admits platform admins, not just members. **Fix:** pin evidence to a commit and correct these references and descriptions.

**§6 answers:**  
1. Yes: no admin bypass for private messenger conversations, including legacy access paths.  
2. Yes to the separate authorisation call through the router; record and bound every attempt’s platform cost. Customer-credit charging can wait for MSG-3.  
3. Mike must confirm the number, but 200 turns does not satisfy the approved credit-cap requirement.

Read-only review; no files changed or tests run. Live database state was not verified.

