# MSG-1a Codex test review 1

Reviewed commit 81d0b7c, 2 Dec 2026. Verbatim.

**CHANGES REQUESTED**

1. **P1 — Business deletion is not proved, and linked tasks can block it.** `backend/tests/test_047_schema_rls.py:461` seeds neither cards nor tasks; rounds/charges are also empty. The baseline `supabase/migrations/028_baseline_live_state.sql:113` gives tasks no business FK, so NO ACTION alone cannot make a referenced task disappear during business deletion. Resolve that dependency explicitly; test a fully populated graph and inspect every FK’s delete action.

2. **P1 — R2 can pass after destroying private data.** `backend/tests/test_047_schema_rls.py:635`: invisible cards may simply be deleted; seeded tasks/turns are never checked afterwards. Messenger is never enabled before testing its shutdown. Seed enabled businesses, assert retained rows/ownership/content, all proposed private cards expired, other states preserved, owner visibility, and all client privileges still revoked. Record API privacy verification separately—the test exercises only SQL.

3. **P2 — Valid charge inserts collide.** `backend/tests/test_047_schema_rls.py:342`: `"round"` and `"title"` both receive `seq=15`. A correct unique constraint fails the test before subsequent assertions. Use distinct enumerated sequence numbers.

4. **P2 — Schema coverage is incomplete.** `backend/tests/test_047_schema_rls.py:144`, `:205`, `:272`: numeric precision/scale, UUID defaults/primary keys, timestamp defaults, negative `settled_credits`, negative `output_tokens`, and several valid enum/boundary cases are untested. Add catalog assertions and positive/negative controls. Verify exact unique keys/predicates and all FK targets/actions, including explicitly FK-free fields; current duplicate tests can accept overly restrictive keys.

5. **P2 — No migration-transition verification.** `backend/tests/test_047_schema_rls.py:227` inserts rows **after** migration despite its name. Nothing tests legacy-row preservation, newest-message backfill, orphan VERIFY reporting, repeat application, or PRE drift rejection. Add a pre-047 populated fixture, apply/reapply, and compare data/catalog snapshots; exercise deliberate PRE drift.

6. **P2 — Security-state comparisons are partial.** `backend/tests/test_047_schema_rls.py:478`, `:530`, `:571`: tasks’ grants/policies/RLS are unchecked; action grants and policy definition are only partially checked. Table-privilege checks also miss column grants. Compare complete expected security metadata and test a private owner without business membership and a private card without a conversation.

7. **P2 — R1 checks can accept unrelated failures and incomplete restoration.** `backend/tests/test_047_schema_rls.py:598` accepts any PostgreSQL error. `:608` does not compare a complete before-snapshot, including existing data, indexes, constraints, policy roles/commands and grants. Require the intended guard error for each populated case and exact restoration against the pre-migration snapshot.

8. **P2 — Rollback SQL guard rejects valid procedural SQL.** `backend/tests/test_047_schema_rls.py:584` rejects `BEGIN` inside `DO … BEGIN … END`, although that is not transaction control. Validate top-level transaction statements while allowing procedural blocks.

9. **P2 — Harness does not replay 047.** `scripts/rls-local.sh:98` stops at 046, contradicting the test’s header. Explicitly append the forward 047 file and add its policies to the pruning allowlist at `:237`; exclude rollback files.

10. **P2 — Reconcile the executable contract with §2.** `backend/tests/test_047_schema_rls.py:8` pins undocumented constraint/policy names and rollback filenames; `:347` requires a nonnegative `pence` check absent from the packet. `docs/MSG-1-TICKET.md:29` also needs an explicit daily-usage exception for `id`/`created_at`; `:96` must distinguish nullable provenance from defaulted columns; `:99` must include the assistant-policy/grant changes in VERIFY. Document these decisions before implementation.

The grant-revocation amendment is supported by the census and is sound. NO ACTION is appropriate for statement-level cascades, but its business-deletion claim needs finding 1 resolved.

Read-only review; no files changed or tests run. The reported red results were not independently reproduced.

