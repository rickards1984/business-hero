**CHANGES REQUESTED — 15a0555**

1. **P1 — PRE falsely accepts post-migration drift.** [047_messenger_core.sql:89](/Users/michaelrickards/dev/bh2-MSG-1core/backend/migrations/047_messenger_core.sql:89): existing new tables are checked only for existence. Disabling their RLS, adding client grants, or dropping required indexes still returns “already applied.” Validate the complete post-state before returning; add regression cases. Include effective privileges through `PUBLIC`, currently excluded from the ACL check.

2. **P1 — R1 can delete surviving messenger data.** [rollback_r1.sql:12](/Users/michaelrickards/dev/bh2-MSG-1core/backend/migrations/047_messenger_core_rollback_r1.sql:12): no turns does not prove every new table is empty. Daily usage survives user/conversation deletion; job-owned tool calls also need no turn. R1 nevertheless drops both tables. Check every table being dropped and every populated provenance column; acquire appropriate locks before checking so concurrent writes cannot invalidate the guard.

3. **P2 — VERIFY does not establish the promised exact schema.** [047-PROD-RUNBOOK.md:168](/Users/michaelrickards/dev/bh2-MSG-1core/audits/047-PROD-RUNBOOK.md:168): counting names accepts incorrectly defined constraints/indexes, and constraint counts are not schema/table scoped. Columns, defaults, FKs and service-role grants are not verified. Compare definitions and ownership against explicit expected lists. Preserve the actual before-snapshot alongside its hash.

4. **P2 — Backfill verification races ordinary chat traffic.** [047-PROD-RUNBOOK.md:184](/Users/michaelrickards/dev/bh2-MSG-1core/audits/047-PROD-RUNBOOK.md:184): STEP 2 compares against messages committed after STEP 1, while existing `save_message()` never updates `last_message_at`. A successful migration can therefore report failure. Verify the backfill inside the migration transaction while writes are blocked, or explicitly quiesce chat through verification.

5. **P2 — R1 is not grant-exact across accepted PG17 baselines.** [rollback_r1.sql:34](/Users/michaelrickards/dev/bh2-MSG-1core/backend/migrations/047_messenger_core_rollback_r1.sql:34): PRE ignores `MAINTAIN`, but `GRANT ALL` restores it on PG17 even when absent beforehand. Validate and restore the precise version-specific privilege set; test PG17 baselines both with and without it. [PostgreSQL privilege documentation](https://www.postgresql.org/docs/17/sql-grant.html).

6. **P2 — Rollback execution instructions are incomplete.** [047-PROD-RUNBOOK.md:214](/Users/michaelrickards/dev/bh2-MSG-1core/audits/047-PROD-RUNBOOK.md:214): R1 omits `statement_timeout`; the R2 rehearsal sets neither timeout. There is no production R2 transaction recipe, despite its file saying the runbook supplies one. Add bounded, atomic execution instructions and distinguish rehearsal from production rollback.

**Explicit verdicts:**

- **(a) APPROVE the test amendment.** Unchanged table grants and existing-column grants, plus `attacl IS NULL` on new columns, preserve the intended assertion. PostgreSQL exposes table privileges per column in this view. [Documentation](https://www.postgresql.org/docs/15/infoschema-column-privileges.html).
- **(b) APPROVE moving API privacy verification to MSG-1b**, with the stated merge prerequisite. Owner filtering must remain effective after R2 disables messenger access.
- **Operation-key pre-claiming: MSG-1b blocker.** Preserving existing task grants is consistent with 1a, but client-written keys/provenance cannot establish trusted completion or authorisation. Require adversarial collision tests, including another tenant, and never return an unverified task as a successful retry.

Read-only review. Sandbox denied the loopback PostgreSQL connection; the claimed **212/647 passes were not independently reproduced**, and `check.sh` was not run.
