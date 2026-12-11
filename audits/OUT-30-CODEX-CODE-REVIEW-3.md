# OUT-30 — Codex code review 3 (verbatim)

Run 11 Dec 2026 against de43e5c, `codex exec -s read-only`. Final message, unedited:

Reviewed HEAD **de43e5c** against review 2. This review serves North Star P8/P9 and correctness.

- **Opened-detail withholding — Resolved.** Rows carry the applicable first-email deadline at [outreach_autopilot.py:637](/Users/michaelrickards/dev/bh2-OUT-30/backend/services/outreach_autopilot.py:637), and details at [outreach_dashboard.py:673](/Users/michaelrickards/dev/bh2-OUT-30/backend/services/outreach_dashboard.py:673). Browser-clock filtering now handles top-level detail responses at [useOutreachData.ts:14](/Users/michaelrickards/dev/bh2-OUT-30/frontend/client/src/hooks/useOutreachData.ts:14) and cached company/role rows at [OutreachHomeParts.tsx:65](/Users/michaelrickards/dev/bh2-OUT-30/frontend/client/src/components/OutreachHomeParts.tsx:65). The fake-clock regression crosses the deadline after disabling successful responses: [Out30Review2.test.tsx:65](/Users/michaelrickards/dev/bh2-OUT-30/frontend/client/src/components/Out30Review2.test.tsx:65).

- **Detail contract — Resolved.** Tenant-scoped lookups, retention withholding, and the contacted/notified exception are present at [outreach_dashboard.py:653](/Users/michaelrickards/dev/bh2-OUT-30/backend/services/outreach_dashboard.py:653). The route retains authenticated business context and entitlement enforcement at [outreach_setup_api.py:469](/Users/michaelrickards/dev/bh2-OUT-30/backend/outreach_setup_api.py:469). Tests now exercise deadlines, accepted/imported/reply history, claimed/unknown outcomes, foreign history, membership and entitlement: [test_out30_review2.py:107](/Users/michaelrickards/dev/bh2-OUT-30/backend/tests/test_out30_review2.py:107), [test_out30_review2.py:153](/Users/michaelrickards/dev/bh2-OUT-30/backend/tests/test_out30_review2.py:153).

- **Switch-off clearing with `reserved_at` — Resolved.** Claimed cooldowns no longer exempt waiting cards; an unclaimed reservation exempts only cards created at or after its reservation: [outreach_autopilot.py:403](/Users/michaelrickards/dev/bh2-OUT-30/backend/services/outreach_autopilot.py:403), [outreach_autopilot.py:422](/Users/michaelrickards/dev/bh2-OUT-30/backend/services/outreach_autopilot.py:422). Both cooldown and in-flight distinctions have regressions at [test_out30_review2.py:264](/Users/michaelrickards/dev/bh2-OUT-30/backend/tests/test_out30_review2.py:264).

- **Legacy pace records — Resolved.** Missing `reserved_at` grants no exemption, with and without `last_claim_at`: [outreach_autopilot.py:408](/Users/michaelrickards/dev/bh2-OUT-30/backend/services/outreach_autopilot.py:408), [test_out30_review2.py:289](/Users/michaelrickards/dev/bh2-OUT-30/backend/tests/test_out30_review2.py:289).

**Intermittent PostgreSQL failure:** test-isolation collision is the supported diagnosis; the reported run does not establish a product defect. OUT-30 imports the same fixture, whose setup and teardown delete both fixed tenants’ records: [test_out30_rls.py:16](/Users/michaelrickards/dev/bh2-OUT-30/backend/tests/test_out30_rls.py:16), [test_outreach_send_rls.py:51](/Users/michaelrickards/dev/bh2-OUT-30/backend/tests/test_outreach_send_rls.py:51). Furthermore, the fake provider asserts database-wide counts equal one at [test_outreach_send.py:264](/Users/michaelrickards/dev/bh2-OUT-30/backend/tests/test_outreach_send.py:264). Concurrent activity can fail those assertions; dispatch catches that exception and maps the unknown outcome to `executing` at [outreach_send.py:567](/Users/michaelrickards/dev/bh2-OUT-30/backend/services/outreach_send.py:567). Run these suites serially or against separate databases before treating their results as concurrency evidence. The exact failing interleaving remains unconfirmed.

**Vitest timeout:** consistent with load-sensitive test startup. The test dynamically imports the whole page before three synchronous assertions at [Out30.test.tsx:107](/Users/michaelrickards/dev/bh2-OUT-30/frontend/client/src/components/Out30.test.tsx:107). A load-only five-second timeout is not evidence of incorrect header behaviour.

**New approval-blocking problems: none found.**

Verification: **25 backend regressions passed**, with only SQLite fixture storage adapted in memory to accommodate the read-only environment. Vitest could not start: its normal loader required a prohibited write; the alternate loader failed on `__dirname`. No green `check.sh full` or browser verification is claimed. No files changed.

**I cannot reach Postgres; live schema, RLS and PostgreSQL lock/race behaviour remain unverified.**

APPROVED
