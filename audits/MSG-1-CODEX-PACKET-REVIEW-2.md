# MSG-1 Codex packet review 2

Reviewed commit a779374, 2 Dec 2026. Verbatim.

**CHANGES REQUESTED**

Review-1 findings **1, 9, 10 and 12 are resolved**. **2–8 remain partly resolved** as below. **11’s Undo and approval gates are addressed**, but explicit per-sub-ticket completion-evidence fields remain absent. Current-evidence claims broadly match the code, including 035/037 and MSG-0’s final-reply tool-call delivery.

1. **P1 — Conversation deletion breaks card retention/privacy.** [MSG-1-TICKET.md:39](/Users/michaelrickards/dev/bh2-MSG-1core/docs/MSG-1-TICKET.md:39): `ON DELETE SET NULL` leaves `owner_user_id` populated, violating the paired-null CHECK. Clearing both would make retained private cards business-wide under line 43. **Fix:** define retained private ownership independently of conversation existence, or retain a conversation tombstone. Test deletion and R2 rollback with every card state, checking API and RLS visibility afterwards.

2. **P1 — Bulk authorisation permits repeated use of one target.** [MSG-1-TICKET.md:106](/Users/michaelrickards/dev/bh2-MSG-1core/docs/MSG-1-TICKET.md:106): an operation-wide count of three permits three different-argument cards for the same authorised invoice, rather than one for each invoice. The operation key changes when wording changes. **Fix:** enforce atomic per-operation, per-target allowances alongside the aggregate count; test repeated invoice/reply targets with changed bodies across fallback.

3. **P1 — The pence ceiling is neither fully bounded nor recoverable.** [MSG-1-TICKET.md:79](/Users/michaelrickards/dev/bh2-MSG-1core/docs/MSG-1-TICKET.md:79): the calculation omits summaries, title generation and nested calls—`draft_email_reply` calls `ai_text.complete` at `backend/assistant_tools.py:2905`. `_worst` depends on the growing transcript; `_record` can fail and has no turn/attempt identifier. Settlement also needs a durable claim date and exactly-once guard. **Fix:** specify bounded inputs and every chargeable attempt, durable attempt attribution, conservative crash settlement, and provider admission fencing. Test ledger failure, crash during billing, late billing after sweeping, and duplicate settlement.

4. **P1 — Deletion lacks a barrier against card approval.** [MSG-1-TICKET.md:121](/Users/michaelrickards/dev/bh2-MSG-1core/docs/MSG-1-TICKET.md:121): marking the conversation deleting blocks turns, but existing approval claims do not inspect or lock that barrier (`backend/services/aria_actions.py:628`). A new send can start while deletion drains. **Fix:** serialise deletion with approval claims; only claims won before the barrier may finish. Define the turn deadline and terminal-transition locking, then require deterministic approval/cancel/delete race tests.

5. **P1 — Migration 047 still lacks an exact schema contract.** [MSG-1-TICKET.md:35](/Users/michaelrickards/dev/bh2-MSG-1core/docs/MSG-1-TICKET.md:35): rounds/calls omit several types, keys, defaults and nullability; ownership relationships are unspecified. The deletion flag and stored summary have no declared storage. Task writes omit `created_via` at line 106. “Grants unchanged” also does not establish design §5.2’s required client-access boundary. **Fix:** complete the column/constraint matrix, ownership enforcement, summary/barrier storage and provenance; assert expected grants/RLS on every touched table and abort on drift. Include populated-data R2 rehearsal, not only R1.

6. **P2 — Authorisation inputs and operation mappings remain ambiguous.** [MSG-1-TICKET.md:87](/Users/michaelrickards/dev/bh2-MSG-1core/docs/MSG-1-TICKET.md:87): tapped references are required, but the request contains only `{client_turn_id, text}`. Resolution is missing for two advertised predicates, targetless tasks and `undo_task`; the latter is absent from the capability list. Multiple date/person targets can also inflate “one per named target.” **Fix:** define the request and fingerprint, typed per-operation schemas, complete resolution rules and exact tool mappings. Add booking-date substitution, targetless-task, tapped-reference and Undo-authorisation tests.

7. **P2 — Reply metadata is not supported by the existing card pipeline.** [MSG-1-TICKET.md:125](/Users/michaelrickards/dev/bh2-MSG-1core/docs/MSG-1-TICKET.md:125): `_email_payload` drops `in_reply_to`, and `_execute` does not forward it (`backend/services/aria_actions.py:161`, `:850`). **Fix:** explicitly scope preservation and validation through proposal, edit and approval; define originating mailbox/thread behaviour and test approval of the resulting reply card.

8. **P2 — Grounding requirements still omit read tools for the new data.** [MSG-1-TICKET.md:130](/Users/michaelrickards/dev/bh2-MSG-1core/docs/MSG-1-TICKET.md:130): source revalidation is specified, but no tenant/user-scoped tools expose conversations, turn outcomes or beta usage, as required by North Star §8 and design’s per-ticket rule. **Fix:** enumerate those tools and their safe outputs, with cross-user, revoked-membership and database-grounding tests.

9. **P2 — In-memory encryption loses offline drafts on reload.** [MSG-1-TICKET.md:162](/Users/michaelrickards/dev/bh2-MSG-1core/docs/MSG-1-TICKET.md:162): IndexedDB survives reload, but its sole decryption key does not. **Fix:** define recoverable key handling for the authenticated session, or explicitly obtain acceptance of draft loss. Test reload/browser restart with queued messages and drafts, alongside sign-out purging.

**§6 decisions:** removing admin access is consistent with the approved privacy model. One credit per MSG-1 turn now matches §5.9’s units; 150 credits/£3 remains Mike’s decision, conditional on enforceable accounting and measured worst-case admission costs.

Read-only review; no files changed or tests run. Live database state was not verified.

