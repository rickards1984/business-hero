# OUT-30 — Codex code review 2 (verbatim)

Run 11 Dec 2026 against 94279b8, `codex exec -s read-only`. Final message, unedited:

Reviewed HEAD **94279b8**, including fixes in `12835af` and the later fixture correction. This review serves North Star P2, P8 and P9.

1. **Finding 1 — Resolved.** Today has a summary label at [outreach_dashboard.py:337](/Users/michaelrickards/dev/bh2-OUT-30/backend/services/outreach_dashboard.py:337). Both service and HTTP regression tests exercise Today and require grounded counts and “today” wording.

2. **Finding 2 — Resolved.** Campaign headroom now includes that campaign’s own brand allowances at [outreach_limits.py:168](/Users/michaelrickards/dev/bh2-OUT-30/backend/services/outreach_limits.py:168). Tests distinguish daily and monthly exhaustion, preserve the other brand’s capacity, and check admission agrees.

3. **Finding 3 — Resolved.** Per-inbox Today counts use live outbound acceptance timestamps at [outreach_dashboard.py:565](/Users/michaelrickards/dev/bh2-OUT-30/backend/services/outreach_dashboard.py:565). The tests cover both sides of the UK midnight boundary and verify admission retains reservation-date accounting.

4. **Finding 4 — Resolved.** Counts require explicit live origin and skip missing acceptance timestamps at [outreach_dashboard.py:126](/Users/michaelrickards/dev/bh2-OUT-30/backend/services/outreach_dashboard.py:126). Tests reject manufactured acceptance across periods. The later [sent_on_box fixture correction](/Users/michaelrickards/dev/bh2-OUT-30/backend/tests/test_out29_autosend.py:428) supplies the acceptance evidence its “sent” scenario requires; it does not weaken assertions.

5. **Finding 5 — Resolved.** Shared campaign selection filters to `ready`/`running` at [outreach_autopilot.py:486](/Users/michaelrickards/dev/bh2-OUT-30/backend/services/outreach_autopilot.py:486). The retained-legacy-grant test verifies paused campaigns consume no projected capacity. Its companion sending test also passed before the fix; the projection test supplies the regression discrimination.

6. **Finding 6 — Resolved by inspection.** Reply knowledge dates are formatted and the version counter removed at [ApprovalCard.tsx:236](/Users/michaelrickards/dev/bh2-OUT-30/frontend/client/src/components/ApprovalCard.tsx:236). The populated-card test requires the topic and readable date while rejecting ISO timestamps and version counters, so simply deleting the date would fail.

7. **Finding 7 — Partial.** Each expanded row fetches its enrolment’s recipient at [OutreachHomeParts.tsx:40](/Users/michaelrickards/dev/bh2-OUT-30/frontend/client/src/components/OutreachHomeParts.tsx:40). Both enrolment and prospect queries are tenant-scoped; expired retention and unsent first-email deadlines null all four personal fields at [outreach_dashboard.py:653](/Users/michaelrickards/dev/bh2-OUT-30/backend/services/outreach_dashboard.py:653). The [route](/Users/michaelrickards/dev/bh2-OUT-30/backend/outreach_setup_api.py:469) retains authenticated business context and outreach entitlement checks, consistent with owner/staff read access. Browser-side withholding remains incomplete, as described below.

**Deviation 2 — Partial.** [Reservation creation](/Users/michaelrickards/dev/bh2-OUT-30/backend/services/outreach_autopilot.py:307) now records `reserved_at`; [switch-off cleanup](/Users/michaelrickards/dev/bh2-OUT-30/backend/services/outreach_autopilot.py:402) distinguishes a newly recorded, claimed cooldown from an unclaimed reservation. This fixes the ordinary new-format cooldown case. However, legacy pace records without `reserved_at` still skip cleanup, and an unclaimed reservation still exempts every waiting card. No regression test specifically exercises the new distinction.

The regression tests are useful but do **not** establish the entire detail contract. [Backend coverage](/Users/michaelrickards/dev/bh2-OUT-30/backend/tests/test_out30_review1.py:270) checks expired retention and foreign/unknown enrolments, but not the unsent deadline or its contacted-history exception. The [HTTP helper](/Users/michaelrickards/dev/bh2-OUT-30/backend/tests/test_out30_review1.py:56) overrides authentication and entitlement, so removing those protections would escape these tests. The frontend tests mock the data hook and only exercise an already-withheld response.

**New approval-blocking problem — P2: cached recipient details remain visible after withholding becomes due.** Open a recipient just before their deadline, then let the deadline pass while refreshes fail. The [detail response](/Users/michaelrickards/dev/bh2-OUT-30/backend/services/outreach_dashboard.py:670) supplies no `withhold_at`, and its personal fields are top-level. The [hook’s clock-based filtering](/Users/michaelrickards/dev/bh2-OUT-30/frontend/client/src/hooks/useOutreachData.ts:14) only processes `item`/`items`. Consequently, the expanded row continues rendering cached name and email indefinitely. Even a subsequent withheld detail response leaves the parent’s cached company/role visible.

Return the applicable withholding deadline, apply clock-based withholding to this response and its displayed row, and add a fake-clock regression that crosses the deadline with refresh failure. The current static withheld fixture cannot catch this.

Verification: normal pytest was blocked by temporary-file permissions. With only the SQLite storage fixture adapted in memory, **20 backend regressions passed**. Loading the pre-fix service implementations in memory produced **19 failures and one pass**, confirming regression discrimination. Vitest could not start in this environment; an alternate loader also failed. No green `check.sh full` or browser walkthrough is claimed. No files changed.

**I cannot reach Postgres; live schema, RLS and PostgreSQL lock/race behaviour remain unverified.**

CHANGES REQUESTED
