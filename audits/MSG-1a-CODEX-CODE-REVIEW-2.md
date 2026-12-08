**CHANGES REQUESTED — 91ba05d**

Review-1 findings **2, 4 and 6 are resolved**. Findings **1, 3 and 5 remain partially resolved**:

1. **P2 — Existing-table backend grants remain unchecked.** [fingerprint_047.sql:18](/Users/michaelrickards/dev/bh2-MSG-1core/backend/tests/sql/fingerprint_047.sql:18) excludes `service_role` on the four existing tables; VERIFY checks backend access only on new tables. Revoking its existing-table privileges still permits “already applied” and `all_ok = true`. Include those grants in the fingerprint and add regression cases.

2. **P2 — PUBLIC MAINTAIN passes PRE but survives migration.** [047_messenger_core.sql:70](/Users/michaelrickards/dev/bh2-MSG-1core/backend/migrations/047_messenger_core.sql:70) excludes every MAINTAIN grant, while recording and revoking only `anon`/`authenticated`. On PG17, `GRANT MAINTAIN ON public.assistant_messages TO PUBLIC` therefore passes PRE and remains after commit; VERIFY then fails. Reject PUBLIC MAINTAIN before mutation and test this baseline.

3. **P2 — R1 still loses grant options on accepted baselines.** [fingerprint_047.sql:15](/Users/michaelrickards/dev/bh2-MSG-1core/backend/tests/sql/fingerprint_047.sql:15) ignores `is_grantable`; the MAINTAIN comment records only holders. PRE therefore accepts privileges `WITH GRANT OPTION`, but [rollback_r1.sql:44](/Users/michaelrickards/dev/bh2-MSG-1core/backend/migrations/047_messenger_core_rollback_r1.sql:44) restores them without it. Reject unsupported grant options or record and restore them exactly, including MAINTAIN; add round-trip tests.

The sandbox denied the loopback PostgreSQL connection, so **236 passes were not independently reproduced**. No files changed; `check.sh` was not run.
