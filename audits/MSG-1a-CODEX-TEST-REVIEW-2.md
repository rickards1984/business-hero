# MSG-1a Codex test review 2

Reviewed commit 67115fc, 2 Dec 2026. Verbatim.

**CHANGES REQUESTED**

Review-1 findings 3, 9 and 10 are resolved; 1, 2, 4–8 remain partially unresolved. Replacing orphan reporting with the existing-FK explanation is reasonable. Policy-reference updates may remain in the implementation commit.

1. **P1 — Deletion assertions contradict SET NULL.** `backend/tests/test_047_schema_rls.py:443` and `:450` still require conversation deletion to fail for cards/tasks, contradicting §2 and the FK assertions at `:623`. Replace these with successful deletion, retained rows, cleared links and preserved ownership/privacy. Keep the turn’s NO ACTION test separately.

2. **P1 — Transaction guard still rejects procedural SQL and misses commits.** `backend/tests/test_047_schema_rls.py:757`: a conventional `DO … END; …` is rejected, while `SELECT 1; COMMIT;` and `COMMIT AND CHAIN;` pass (independently reproduced). Parse top-level statements while respecting strings, comments and dollar quoting; test valid procedural blocks and transaction-control variants.

3. **P2 — R1 guard cases mask each other.** `backend/tests/test_047_schema_rls.py:794`: every case inherits a messenger-origin conversation. An R1 checking only that condition passes every case. Start with a legacy conversation and seed each blocker independently; include separate `deleting_at` and `deleted_at` cases.

4. **P2 — Exact unique-key coverage remains missing.** `backend/tests/test_047_schema_rls.py:293`, `:325`, `:338`, `:370`: duplicate rejection still accepts overly restrictive keys—for example, charges unique globally by `seq`. Assert exact index keys and predicates, with positive controls varying each scope component. Extend FK inspection at `:631` to referenced schema/columns and composite FKs; currently those are omitted.

5. **P2 — Reapplication checks an incomplete, unpopulated snapshot.** `backend/tests/test_047_schema_rls.py:825`; `backend/tests/sql/snapshot_047.sql:4`: new tables contribute only existence flags, and no data is compared. Seed populated messenger data, reapply, and compare all rows plus complete metadata for all nine tables. Otherwise destructive reapplication can pass.

6. **P2 — R2 retention remains under-tested.** `backend/tests/test_047_schema_rls.py:907–937`: tasks retain only two checked fields, turns only their state; messages, rounds, charges, tool calls and usage are unpopulated. Seed these and compare complete retained content, allowing only documented changes. Include a private card without a conversation and a legacy proposed card.

7. **P2 — Column-grant checks miss new tables and R2.** `backend/tests/test_047_schema_rls.py:704`, `:938`: new tables and post-R2 checks cover table privileges only. Column-level SELECT/UPDATE grants can survive these assertions. Check effective column privileges for both client roles on all seven restricted tables, before and after R2.

Read-only review; no files changed. PostgreSQL results were not independently reproduced.

