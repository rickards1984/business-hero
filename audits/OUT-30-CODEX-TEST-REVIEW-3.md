# OUT-30 — Codex test review 3 (verbatim)

Run 11 Dec 2026 against d44530e, `codex exec -s read-only`. Final message, unedited:

Reviewed `d44530e`. This review serves P2, P4 and P9. **No new approval-blocking problems found.**

| Review-2 finding / claimed fix | Status | Evidence |
|---|---|---|
| **P1: `all_used` checked before its source row exists** | **Resolved** | [Limits:258](/Users/michaelrickards/dev/bh2-OUT-30/backend/tests/test_out30_limits.py:258) now inserts and commits the daily aggregate before `today()`. Expected usage remains 2 and remaining admissions 8. |
| **Test 11: refusal must come from the dismissed card** | **Partial** | [Cards:428](/Users/michaelrickards/dev/bh2-OUT-30/backend/tests/test_out30_cards.py:428) now requires `ActionRefused` with 404/409, excluding arbitrary exceptions. However, 409 also covers other eligibility refusals; the assertion does not uniquely establish dismissal as the cause. The existing dismissal, zero-send, unchanged-ledger and token-release assertions remain. |
| **Test 8: completed job and nothing more due** | **Partial** | [Cards:336](/Users/michaelrickards/dev/bh2-OUT-30/backend/tests/test_out30_cards.py:336) now requires exactly one `completed` job. The due-time assertion at line 339 compares against the date-only string `"2026-10-23"`: `"2026-10-23T00:00:00"` passes despite already being due. Exact final due-time and pace coverage remain incomplete. This is the previously identified coverage gap, not a new blocker. |
| **Two-audience research: latest timestamp** | **Resolved** | [Counts:357](/Users/michaelrickards/dev/bh2-OUT-30/backend/tests/test_out30_counts.py:357) explicitly checks the latest stored timestamp alongside the latest summary and exclusion of the earlier summary. |
| **PostgreSQL approval/dismiss race: replace sleep with demonstrated blocking** | **Resolved in test construction; execution unverified** | [Postgres:161](/Users/michaelrickards/dev/bh2-OUT-30/backend/tests/test_out30_rls.py:161) waits for the approval holder PID to block the dismissal query, checks dismissal has not finished, then releases approval and requires dismissal’s 409 plus one send. This matches the existing conditional-dismiss SQL. |

Rendered Part B screens, HTTP-level route tests and review-row preservation remain deferred to code review as the ticket states; I have not treated them as new test-approval blockers.

No files changed. PostgreSQL test execution reported **3 skipped** because `RLS_LOCAL_DATABASE_URL` is unset. This is a source review, not a full-suite or concurrency-pass claim. Approval is for this test-review stage.

APPROVED
