# QUOTE-1 v3: Codex packet review 3 (verbatim)

Reviewed: docs/QUOTE-1-TICKET.md at 39fd045. Command: codex exec -s read-only.

**REQUEST CHANGES**

Review-2 findings **1, 2, 3, 8, 10 and 11 are resolved at packet level**. Finding **5 remains blocking**. The remaining details below can be settled within their PRs’ test-first packets and do not independently block approval.

1. **P1 — The research “bound” is an estimate, changing D5’s budget commitment.**  
   [Ticket:361](/Users/michaelrickards/dev/bh2-QUOTE-1/docs/QUOTE-1-TICKET.md:361) derives search-content allowance from eval measurements; [ticket:362](/Users/michaelrickards/dev/bh2-QUOTE-1/docs/QUOTE-1-TICKET.md:362) expressly permits actual spending above it. Closing the draft afterwards cannot constrain charges from attempts already running. The ledger charges actual input, output and searches ([ai_costs.py:151](/Users/michaelrickards/dev/bh2-QUOTE-1/backend/services/ai_costs.py:151)). Reservations and exactly-once settlement are now specified, but **review-2 finding 5’s enforceable upper bound remains unresolved**. Either refuse research whose maximum charge cannot be bounded within the remaining budget, or obtain Mike’s explicit amendment of D5 to an estimated admission threshold with overrun exposure. This is a spending-policy decision, not an implementation detail.

2. **P2 — Correct the existing-rate backfill’s field and currency units in 1b.**  
   [Ticket:284](/Users/michaelrickards/dev/bh2-QUOTE-1/docs/QUOTE-1-TICKET.md:284) migrates `{role, rate}` directly into `pence`. Existing records use **`daily_rate` in pounds**, as shown by [QuotesPage.tsx:74](/Users/michaelrickards/dev/bh2-QUOTE-1/frontend/client/src/pages/QuotesPage.tsx:74) and [quoting_api.py:1231](/Users/michaelrickards/dev/bh2-QUOTE-1/backend/quoting_api.py:1231). Require a real-format migration fixture: `{role: "Roofer", daily_rate: 250}` becomes 25,000 pence and still displays £250/day, including rollback mirroring. Review-2 finding 7’s ownership/storage decisions are otherwise addressed.

3. **P2 — Extend direct-client bypass tests to existing quote tables in 1b.**  
   [Ticket:300](/Users/michaelrickards/dev/bh2-QUOTE-1/docs/QUOTE-1-TICKET.md:300) explicitly revokes access on new tables, but the tests at line 304 cover only those tables. Existing quote and line policies permit member writes ([028_baseline_live_state.sql:742](/Users/michaelrickards/dev/bh2-QUOTE-1/supabase/migrations/028_baseline_live_state.sql:742), [line 754](/Users/michaelrickards/dev/bh2-QUOTE-1/supabase/migrations/028_baseline_live_state.sql:754)). Test that a client cannot alter checked prices or revision state without invalidating the check. The backend-only policy is already decided; its enforcement and live-state verification belong in the migration packet. Review-2 finding 6 is otherwise resolved.

4. **P2 — Complete processor retention coverage before 1d approval.**  
   [Ticket:435](/Users/michaelrickards/dev/bh2-QUOTE-1/docs/QUOTE-1-TICKET.md:435) now requires an approved processor list, but [ticket:444](/Users/michaelrickards/dev/bh2-QUOTE-1/docs/QUOTE-1-TICKET.md:444) describes application retention only. `PROCESSORS.md` should document provider-side retention and applicable settings, explicitly covering whole-image uploads at line 441. Review-2 finding 9 can close through the already-required 1d approval gate.

5. **P2 — Test additional scope, not just excluded scope, in 1a.**  
   [Ticket:172](/Users/michaelrickards/dev/bh2-QUOTE-1/docs/QUOTE-1-TICKET.md:172) accepts a section containing every required inclusion and no explicit exclusion. It still admits additional priced work absent from both lists. Require complete scope classification or compare only the matching subtotal; test an extra-work fixture. Review-2 finding 4’s VAT, specification and regional-factor corrections are otherwise resolved.

Read-only review; no files changed. `check.sh` was not run.
