# OUT-30 — Codex test review 2 (verbatim)

Run 11 Dec 2026 against 302577a, `codex exec -s read-only`. Final message, unedited:

Reviewed `302577a5e7a2ee65724beb8fc1953aa97d6b2726`. This review serves P2, P4 and P9. No files changed.

**One new approval-blocking problem**

**P1 — The held/unknown test checks `all_used` before seeding its source row.**  
[Limits:258](/Users/michaelrickards/dev/bh2-OUT-30/backend/tests/test_out30_limits.py:258) calls `today()`, then [line 265](/Users/michaelrickards/dev/bh2-OUT-30/backend/tests/test_out30_limits.py:265) requires `all_used == 2`. The corresponding `outreach_daily_usage` row is inserted only afterwards, at [line 266](/Users/michaelrickards/dev/bh2-OUT-30/backend/tests/test_out30_limits.py:266).

Admission’s safety-ceiling check reads that daily aggregate, as the packet requires. At the assertion’s snapshot, that table is empty—I confirmed this using the fixture in memory. A correct implementation using admission’s source therefore reports zero and fails this test.

Move the daily-usage insertion and commit **before** calling `today()`. The subsequent eight-send expectation is correct.

**Review-1 blocking findings**

| Finding | Status | Evidence |
|---|---|---|
| 1. Test 11 false pass / expired token | **Partial** | [Cards:407](/Users/michaelrickards/dev/bh2-OUT-30/backend/tests/test_out30_cards.py:407) now sweeps outside the search wrapper, without advancing the sender’s clock; lines 422–428 assert dismissal, prepare failure, unchanged ledger and token release. Those defects are fixed. It still accepts any prepare exception rather than checking the dismissal refusal. The PostgreSQL case tests approval winning, not clearing during search. |
| 2. Limits caps / provider counts / global reservations | **Resolved** for the original defects | [Limits:85](/Users/michaelrickards/dev/bh2-OUT-30/backend/tests/test_out30_limits.py:85) tolerates pre-existing reservations; [line 124](/Users/michaelrickards/dev/bh2-OUT-30/backend/tests/test_out30_limits.py:124) compares call deltas. Campaign caps are corrected at lines 184, 249 and 319. The new aggregate-order defect above is separate. |
| 3. Recursive sweep / nondeterministic PG collision | **Resolved** | [Cards:440](/Users/michaelrickards/dev/bh2-OUT-30/backend/tests/test_out30_cards.py:440) sets the guard before recursion. [Postgres:192](/Users/michaelrickards/dev/bh2-OUT-30/backend/tests/test_out30_rls.py:192) puts the barrier inside `dismiss`, with two arrivals required. |
| 4. Incomplete safety coverage | **Partial** | Added tenant isolation, scheduler wiring, late-`done` exception and newer-token cases at [Cards:368](/Users/michaelrickards/dev/bh2-OUT-30/backend/tests/test_out30_cards.py:368), [383](/Users/michaelrickards/dev/bh2-OUT-30/backend/tests/test_out30_cards.py:383), [514](/Users/michaelrickards/dev/bh2-OUT-30/backend/tests/test_out30_cards.py:514) and [536](/Users/michaelrickards/dev/bh2-OUT-30/backend/tests/test_out30_cards.py:536). Test 8 still omits final due-time/pace and exact job-status assertions; late exceptions cover `done` only. |
| 5. Business-lock proof | **Resolved** for the original campaign-lock false pass | [Postgres:85](/Users/michaelrickards/dev/bh2-OUT-30/backend/tests/test_out30_rls.py:85) captures the holder PID; lines 106–114 require its blocker relationship and a `businesses … FOR UPDATE` query. `finally` releases the holder. The waiter PID itself is not captured. Execution remains unverified. |
| 6. Owner caller / brittle source test / exception contract | **Resolved** | Replacement owner and departed-owner cases: [Cards:165](/Users/michaelrickards/dev/bh2-OUT-30/backend/tests/test_out30_cards.py:165), [182](/Users/michaelrickards/dev/bh2-OUT-30/backend/tests/test_out30_cards.py:182). Actual tool invocation replaces the identifier assertion at [Counts:174](/Users/michaelrickards/dev/bh2-OUT-30/backend/tests/test_out30_counts.py:174). Exception handling is explicit at [Ticket:117](/Users/michaelrickards/dev/bh2-OUT-30/docs/OUT-30-TICKET.md:117). |

**Review-1 numbered coverage findings**

These are carry-forward assessments, not additional new blockers.

| Tests | Status | Evidence and remaining gap |
|---|---|---|
| 1–2 | **Partial** | Entitlement derivation added at [Cards:192](/Users/michaelrickards/dev/bh2-OUT-30/backend/tests/test_out30_cards.py:192); Home helper counts added at [Frontend:165](/Users/michaelrickards/dev/bh2-OUT-30/frontend/client/src/components/Out30.test.tsx:165). Full grant-invalidation coverage and stopped-card Home exclusion remain absent. |
| 3–4 | **Partial** | Malformed approvals and owner→automatic replacement added at [Cards:144](/Users/michaelrickards/dev/bh2-OUT-30/backend/tests/test_out30_cards.py:144) and [203](/Users/michaelrickards/dev/bh2-OUT-30/backend/tests/test_out30_cards.py:203). Still service calls, without HTTP or UI re-read interaction. |
| 5 | **Resolved** | Executing-card duplicate guard added at [Cards:244](/Users/michaelrickards/dev/bh2-OUT-30/backend/tests/test_out30_cards.py:244). |
| 6–7 | **Partial** | [Cards:279](/Users/michaelrickards/dev/bh2-OUT-30/backend/tests/test_out30_cards.py:279) adds age/privacy assertions; [383](/Users/michaelrickards/dev/bh2-OUT-30/backend/tests/test_out30_cards.py:383) adds scheduler wiring. Privacy checks remain selected strings; immediate clearing does not cover every invalid-kind variant. |
| 8–10 | **Partial** | [Cards:329](/Users/michaelrickards/dev/bh2-OUT-30/backend/tests/test_out30_cards.py:329) adds settlement and later-loop assertions; [361](/Users/michaelrickards/dev/bh2-OUT-30/backend/tests/test_out30_cards.py:361) retries after `executing`/`done`. Full final-state assertions remain incomplete. The new PG dismiss race uses a sleep at [Postgres:160](/Users/michaelrickards/dev/bh2-OUT-30/backend/tests/test_out30_rls.py:160), so it does not establish actual blocking. |
| 11–12 | **Partial / Resolved** | As assessed above. |
| 13–16 | **Partial** | Newer-token, restart, exception and no-room cases exist at [Cards:451](/Users/michaelrickards/dev/bh2-OUT-30/backend/tests/test_out30_cards.py:451), [466](/Users/michaelrickards/dev/bh2-OUT-30/backend/tests/test_out30_cards.py:466), [491](/Users/michaelrickards/dev/bh2-OUT-30/backend/tests/test_out30_cards.py:491), [598](/Users/michaelrickards/dev/bh2-OUT-30/backend/tests/test_out30_cards.py:598). Complete ledger assertions and revoke→next-loop owner-card wiring remain incomplete. |
| 17 | **Partial** | Original harness defects fixed; new aggregate-order blocker above. |
| 18 | **Resolved** | Before-07:00 and mandatory unregistered presentation added at [Limits:339](/Users/michaelrickards/dev/bh2-OUT-30/backend/tests/test_out30_limits.py:339), [355](/Users/michaelrickards/dev/bh2-OUT-30/backend/tests/test_out30_limits.py:355); nonnegative allowance fields checked at line 378. |
| 19–20 | **Partial** | Full campaign-row snapshot and review pointer at [Limits:397](/Users/michaelrickards/dev/bh2-OUT-30/backend/tests/test_out30_limits.py:397); admin/entitlement cases at lines 442 and 462. Review rows and actual HTTP request/response behaviour remain untested. |
| 21–22 | **Resolved**, PG execution pending | Lock correction above; post-DST midnight and distinct-person cases at [Counts:90](/Users/michaelrickards/dev/bh2-OUT-30/backend/tests/test_out30_counts.py:90). |
| 23 | **Partial** | Actual Aria tool now called at [Counts:181](/Users/michaelrickards/dev/bh2-OUT-30/backend/tests/test_out30_counts.py:181). Real Home-response integration remains untested. |
| 24 | **Partial** | Active address-only suppression, overflow and campaign-cap send-total comparison added at [Counts:270](/Users/michaelrickards/dev/bh2-OUT-30/backend/tests/test_out30_counts.py:270), [292](/Users/michaelrickards/dev/bh2-OUT-30/backend/tests/test_out30_counts.py:292), [234](/Users/michaelrickards/dev/bh2-OUT-30/backend/tests/test_out30_counts.py:234). Capped-case order/refusal comparison, shared-brand actual sends, detail privacy and independently sendable foreign fixtures remain absent. |
| 25 | **Partial** | Exact send counts, warm-up step, received replies and research midnight added at [Counts:359](/Users/michaelrickards/dev/bh2-OUT-30/backend/tests/test_out30_counts.py:359). Holds and complete record-level grounding remain absent; the two-audience test still omits its latest-time assertion. |

**Highlighted correctness checks**

- The revised provider works for these fixtures: it expects existing reserved events plus the current reservation. Its assertions remain global counts, rather than dispatch-ID checks.
- Diagnostic admission runs produced **30 boosted sends, 8 held/unknown sends, and 10 transition sends**, with matching provider-call counts.
- Overflow expectations are correct: **16 due, room 10 → `(0, 6)`**, then **room 12 → `(2, 4)`**.
- The warm-up log uses the real mailbox-keyed list structure. Today/yesterday reply timestamps support the expected count of one.
- The basic plan comparison has nine due recipients and compares eight actual sends in order. The new campaign-cap comparison correctly compares total sends, but does not prove their order or refusal reason.

**Part B carry-forward findings**

B1–B4, B7 and D1/D3 remain **partial**: the helper tests and callback assertion do not establish rendered-screen integration, HTTP PUT/refetch behaviour or all grounded display requirements. Evidence: [Frontend:97](/Users/michaelrickards/dev/bh2-OUT-30/frontend/client/src/components/Out30.test.tsx:97), [107](/Users/michaelrickards/dev/bh2-OUT-30/frontend/client/src/components/Out30.test.tsx:107), [146](/Users/michaelrickards/dev/bh2-OUT-30/frontend/client/src/components/Out30.test.tsx:146). The revised ticket explicitly defers rendered-screen coverage to implementation review. B5/B6/D4 walkthrough evidence remains **unresolved**, also deferred.

Execution: normal pytest could not start because temporary-file writes are forbidden. The admission diagnostics used an **in-memory fixture substitution**, not an unmodified-suite run. PostgreSQL reported **3 skipped** because `RLS_LOCAL_DATABASE_URL` is unset. Vitest failed during configuration loading because `.vite-temp` writes are forbidden. No full-check or concurrency pass is claimed.

CHANGES REQUESTED
