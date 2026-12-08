# MSG-1 Codex packet review 3

Reviewed commit bcc80ed, 2 Dec 2026. Verbatim.

**CHANGES REQUESTED**

Review-2 findings **1, 2, 5–9 are addressed**. **3 and 4 remain incomplete** below. Current-evidence claims broadly match the code; the approval/deletion barrier is a substantial improvement.

1. **P1 — Cancellation can release money still being spent.** [MSG-1-TICKET.md:141](/Users/michaelrickards/dev/bh2-MSG-1core/docs/MSG-1-TICKET.md:141) settles ordinary endings from recorded charges; cancellation at line 186 settles immediately. `ai_chat.turn_stream_async` can return cancellation while its provider thread survives and records usage later (`backend/services/ai_chat.py:990`). Only sweeper settlement reserves the full amount. **Fix:** durably register attempts before dispatch; on cancellation/deadline, retain or conservatively settle outstanding attempt costs. Test cancellation before a delayed charge, followed by another admission at the cap.

2. **P1 — Ledger reconciliation can double-count costs.** [MSG-1-TICKET.md:137](/Users/michaelrickards/dev/bh2-MSG-1core/docs/MSG-1-TICKET.md:137) calls `_record` and subsequently records success. `_record` commits independently; a crash between those steps makes reconciliation repeat an additive meter write (`backend/services/ai_chat.py:246`, `backend/services/ai_costs.py:251`). Streaming already calls `_record` internally at `ai_chat.py:867`, creating another double-counting risk. **Fix:** specify one accounting owner and an attempt-level idempotency key, or atomically update meters and the charge’s recorded marker. Test crashes after the meter commit and repeated reconciliation.

3. **P1 — The deletion deadline does not actually establish a fence.** [MSG-1-TICKET.md:196](/Users/michaelrickards/dev/bh2-MSG-1core/docs/MSG-1-TICKET.md:196) permits purge after `deadline_at`, relying on the sweeper. But line 179 sweeps only expired leases; a surviving worker can keep renewing its lease. Deadline expiry therefore does not prevent an already-started transaction from committing after purge. **Fix:** before purge, explicitly lock the turn, revoke its token and make its terminal transition durable, serialised with tool commits. Test a worker that keeps heartbeating past the deadline and resumes after deletion.

4. **P1 — Legacy writes into messenger conversations remain unspecified.** [MSG-1-TICKET.md:128](/Users/michaelrickards/dev/bh2-MSG-1core/docs/MSG-1-TICKET.md:128) changes only legacy ownership checks. The legacy endpoint accepts the owner’s messenger conversation ID, writes messages without a turn, and proposes cards without conversation provenance (`backend/assistant_chat.py:31`, `:839`). Those new cards remain business-wide; retained tombstones also remain writable unless explicitly rejected. **Fix:** reject messenger-origin conversations on legacy writes or route them through the turn engine. Apply deletion barriers to legacy conversation writes too, including in-flight requests. Test private-card creation and tombstone resurrection through `/v1/assistant/chat`.

**§6:** Removing admin access matches the approved privacy model. The 150-credit/£3 caps remain Mike’s decision after accounting fixes and measured worst-case admission costs.

This completes repair cycle three: escalate these remaining defects to Mike. Read-only review; no files changed, tests run or live database verification performed.

