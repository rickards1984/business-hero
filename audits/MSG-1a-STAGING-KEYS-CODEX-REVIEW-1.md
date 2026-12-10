# MSG-1a 047 staging key fix — Codex code review 1 (verbatim)

Commit e04c518. Codex CLI, read-only sandbox, 10 Dec 2026.

---

1. **P2 — Refresh the rollback baseline after repairing staging keys.** [audits/047-PROD-RUNBOOK.md:192](/Users/michaelrickards/dev/bh2-MSG-1core/audits/047-PROD-RUNBOOK.md:192) tells Mike to repair the keys and immediately retry STEP 1. However, STEP 0b has already recorded snapshot **B**, which includes all existing constraints, indexes and column nullability. Adding `assistant_conversations_pkey` changes that snapshot; R1 deliberately preserves the repaired key. Consequently, the later requirement to recover exactly B fails even when migration and rollback work correctly. After the repair, rerun STEP 0b and explicitly replace the recorded baseline before applying 047.

2. **P3 — The PRE error directs Mike to a nonexistent file.** [backend/migrations/047_messenger_core.sql:63](/Users/michaelrickards/dev/bh2-MSG-1core/backend/migrations/047_messenger_core.sql:63) names `audits/047-run/staging-add-missing-keys.sql`; the generated file is `staging-fix-keys.sql`. This affects precisely the missing-key failure being addressed and is also embedded in `3-apply.sql`. Correct the hint and regenerate.

Other review conclusions:

- The `conkey` comparison correctly checks for a single-column primary key on `id`; both sides use attribute-number arrays. [PostgreSQL catalog documentation](https://www.postgresql.org/docs/17/catalog-pg-constraint.html).
- The repair skips existing primary keys, rejects null/duplicate IDs, and rolls back earlier additions if a later table fails. It changes neither grants nor RLS. Production with the expected keys is a no-op, but there is **no project guard**: a production database missing a key would be modified.
- Adding these keys does **not** change PRE/VERIFY fingerprints, which exclude existing `id` columns and their constraints/indexes. The full STEP 0b snapshot is different, as finding 1 explains.
- `auth.users(id)` remains an external FK prerequisite outside the new PRE check; `assistant_turns(id)` is created with its key inside 047. Missing `auth.users` uniqueness would still fail atomically. This repair does not establish full staging/production constraint parity.
- The generated apply, R1, production R2 and repair files have transaction wrappers. Read-only queries need none. The R2 rehearsal is an exact copy, intentionally without explicit transaction control; its transaction guard precedes seeding, and its terminal exception rolls back the rehearsal.

Verification: **3 generated-file tests passed**, including freshness checks. No files changed. Database execution, Supabase editor behaviour and `check.sh` were not verified in this read-only review.

**CHANGES REQUESTED**
