# OUT-30 — Codex test review 1 (verbatim)

Run 11 Dec 2026 against 4f0332e, `codex exec -s read-only`. Final message, unedited:

Reviewed `4f0332eae76fd13c07393c2ece50a6efdb4ffd56` against the accepted packet. **The tests are not ready to approve:** several reject correct behaviour, and important safety cases can pass without exercising their intended protection. This review serves P2, P4 and P9.

**Blocking findings**

1. **P1 — Test 11 passes without any sweep occurring.**  
   In [test_out30_cards.py:297](/Users/michaelrickards/dev/bh2-OUT-30/backend/tests/test_out30_cards.py:297), `clear_stranded` and the callback assertion run inside `provider.search_from`. The real search wrapper catches every `Exception` and converts it to “reply search unavailable”. Consequently, even the current missing `clear_stranded` produces the expected zero-send result. I reproduced that false pass in the in-memory diagnostic run.

   Advancing the clock ten minutes also expires the attempt’s pace token, providing another independent reason to refuse. Assert outside the callback that dismissal actually occurred, that `prepare` was reached and refused because the card was dismissed, and that the enrolment remained unchanged. Add the required PostgreSQL race.

2. **P1 — Several limits oracles inherit a campaign cap of 5.**  
   The seed sets `CAMPAIGN.daily_cap = 5`; `inbox()` does not change it. Therefore:
   
   - Boost test: the inbox has room for 30, but that campaign admits **5**.
   - Held/unknown test: campaign usage is 2, leaving **3**, not 8.
   - Transition test: inbox headroom correctly changes 5 → 9 after the first send, but the campaign still stops at **5 total**.

   See [test_out30_limits.py:150](/Users/michaelrickards/dev/bh2-OUT-30/backend/tests/test_out30_limits.py:150), [line 220](/Users/michaelrickards/dev/bh2-OUT-30/backend/tests/test_out30_limits.py:220) and [line 280](/Users/michaelrickards/dev/bh2-OUT-30/backend/tests/test_out30_limits.py:280). Explicitly set the campaign to 20 in these fixtures.

   Two additional harness defects remain:
   
   - The transition sends once before calling `go()`, whose assertion compares **all provider calls** with only the calls counted inside `go()`. Even after fixing the cap, it compares 10 with 9. Compare provider-call deltas.
   - [FakeProvider.send_outreach](/Users/michaelrickards/dev/bh2-OUT-30/backend/tests/test_outreach_send.py:264) requires exactly one reserved event **globally**. The held/unknown fixture already contains two reserved events; the next valid claim makes three. The fake raises before recording a send. Scope its durability assertions to the current dispatch.

3. **P1 — Test 12’s SQLite monkeypatch recursively invokes itself.**  
   In [test_out30_cards.py:329](/Users/michaelrickards/dev/bh2-OUT-30/backend/tests/test_out30_cards.py:329), `inner` remains empty until the nested `clear_stranded()` returns. That nested sweep calls the same patched `dismiss`, sees an empty `inner`, and starts another nested sweep. A correct implementation using the mandated `aria_actions.dismiss` cannot pass this test. Set a re-entry guard **before** invoking the competing sweep.

   The PostgreSQL test’s start barrier does not guarantee both sweepers selected the proposed card before either dismissed it. It can pass with sequential execution and never exercise the losing 409 path.

4. **P1 — The safety assertions are substantially weaker than the packet requires.**  
   [test_out30_cards.py:263](/Users/michaelrickards/dev/bh2-OUT-30/backend/tests/test_out30_cards.py:263) checks one successful send, but not its final enrolment step/due time, usage, job and pace state. Tests 9–10 snapshot the ledger around the sweep but never run the sender afterwards: accidentally freeing an enrolment for another send can escape.

   Also missing:
   
   - A sweep containing another tenant’s eligible stranded cards.
   - An exception after approval has committed `executing`, `done` or `failed`, proving conditional cleanup preserves that outcome.
   - Exception cleanup while a newer attempt owns the pace token.
   - A scheduler test proving `run_due` actually invokes clearing; most tests call the helper explicitly.

   A correct standalone helper with no scheduler integration could satisfy most clearing tests.

5. **P1 — Test 21 does not prove use of the shared business lock.**  
   [test_out30_rls.py:64](/Users/michaelrickards/dev/bh2-OUT-30/backend/tests/test_out30_rls.py:64) accepts *any* database session waiting on SQL containing `FOR UPDATE`. The admission also locks the campaign, so an implementation that omits the required business lock and waits only on the campaign can pass. Capture connection PIDs and verify the specific blocker and business-row lock. Use `finally` to release paused threads.

6. **P2 — Some tests impose expectations outside, or contrary to, the accepted contract.**
   
   - The `owner_left` case calls approve using the **departed owner**, although it creates a replacement owner. Existing owner authorization correctly rejects that caller before kind-specific wording. Use the replacement owner for the kind-message assertion; separately retain a departed-owner refusal test. [Cards:151](/Users/michaelrickards/dev/bh2-OUT-30/backend/tests/test_out30_cards.py:151)
   - The home-source test requires the literal identifier `outreach_last_7_days` or `outreachWeek`. A correct implementation consuming `summary.outreach`—the frontend test’s own contract—fails. Test the actual response-to-render behaviour. [Counts:160](/Users/michaelrickards/dev/bh2-OUT-30/backend/tests/test_out30_counts.py:160)
   - Resolve the packet’s exception-contract inconsistency: A1 says self-approve exceptions are re-raised, whereas Test 11 and `go()` expect an `ActionRefused` to become a returned waiting result. A literal implementation of that A1 sentence fails those tests.

**Hand-computed limits expectations**

These calculations use the actual seed, not the proposed implementation. Ordinary all-mail ceilings are cold limit + 20, subject to the provider ceiling.

| Oracle case | Calculation and result |
|---|---|
| Warm-up 5 | `min(campaign 20, inbox 5, brand 20) = 5`; correct. |
| Warm-up 10 | `min(20, 10, 20) = 10`; correct. |
| Owner inbox limit 3 | `min(20, 3, 20) = 3`; correct. |
| Provider 7 | Cold limit and ceiling both 7; **7** admitted; provider refusal is consistent with admission’s check order. |
| Campaign 5 | Campaign headroom **5**, inbox headroom **10**; correct. |
| Boost 30 | Inbox cold limit/headroom **30**, brand follows boost to **30**; seeded campaign remains **5**, so actual campaign capacity **5**, not 30. |
| Two campaigns capped at 2 | `min(inbox 10, 2 + 2) = 4`; correct. |
| Campaigns capped at 2 and 20 | `min(10, 2 + 10) = 10`; correct. |
| Brand 20, two warm-up-5 inboxes | `min(20, 5 + 5) = 10`; correct. |
| Brand 8, two warm-up-10 inboxes | Each inbox conditionally has **8**; combined capacity **8**. The first campaign’s cap of 5 does not prevent the second supplying the balance. |
| Reserved + unknown | Brand used **4**, brand daily room **16**; BOX cold used **2**, inbox headroom **8**. Seeded campaign used **2** of **5**, so achievable capacity **3**. The provider harness currently prevents reaching this oracle correctly. |
| Open owner card | It consumes no usage. Ten additional eligible recipients remain; capacity **5**; correct. |
| Nine bespoke replies, ceiling 10 | `min(campaign 5, cold 10, ceiling 10 − 9, brand 20) = 1`; correct, binding ceiling. |
| One monthly slot | October 2026 has **22 weekdays**: `4 × 5 + Thursday + Friday`. Monthly allowance `20 × 22 = 440`; `440 − 439 = 1`; correct. |
| Warm-up transition | Before: inbox **5**. First acceptance increments sending days 4 → 5 and stage 5 → 10; remaining inbox room **9**. Actual campaign total remains **5** until its fixture cap is raised. Intended corrected total: **10**, comprising 1 + 9. |
| Paused / outside hours / weekend / unchecked / failed check | **0** admitted, headroom **0**; correct. |
| Unregistered inbox | Zero sending capacity, but the test permits the inbox to disappear entirely, so it does not require the specified `not_registered` presentation. |
| Seven used against warm-up 5 | Inbox `max(0, 5 − 7) = 0`; campaign `max(0, 5 − 7) = 0`; brand daily room **13**, monthly room **433**. Assertions are correct but only check nonnegative brand allowance. |
| Cap raised 5 → 20 | Inbox remains 10; sufficient unblocked recipients exist; **10** admitted. |
| Cap lowered 20 → 3 | **3** admitted; correct. |

The non-transition warm-up fixtures are not one sending day short of a step. Advancing by 121 seconds is sufficient and stays inside hours for these runs. The shared clock patches are effective: `autopilot.now()` delegates to the patched `outreach_send.now()`.

The written BST expectations are correct: 22:59 UTC on 22 October is 23:59 UK; 23:01 UTC is 00:01 UK on 23 October. The DST weekly case is also correct: the seven UK dates ending 28 October start at **21 October 23:00 UTC**, so exactly one of its two messages belongs. However, it does not cover accepted messages around UK midnight **after** the offset change, as requested.

**Numbered-test coverage**

“Partial” means a plausible incorrect implementation can satisfy the present assertions.

| Packet test | Assessment / required gap |
|---|---|
| 1 | Payload matrix is useful; missing entitlement-loss integration and complete grant-invalidation coverage. Passing `grant_valid=False` does not test its derivation. |
| 2 | Partial: checks card fields, **not Home approval/automatic counts** or exclusion of stopped/invalid cards from those counts. |
| 3 | Partial: service calls, not HTTP; departed-owner fixture issue above; malformed automation/populated snapshot variants are not exercised through approve. |
| 4 | Wrong scenario: tests automatic → stopped, not an owner card fetched before grant activation and replacement. No UI re-read interaction. |
| 5 | Covers the three proposed-card kinds in `open_card_enrolments`; does not establish executing-card and other duplicate-guard preservation. |
| 6 | Timing boundaries covered; log age and full no-prospect-data requirement are not asserted. |
| 7 | Helper covered for selected kinds; next-loop integration and full invalid-kind coverage missing. |
| 8 | Same enrolment and one call checked; final ledger and subsequent-loop duplicate-send assertions missing. |
| 9–10 | Sweep preserves an existing outcome; no subsequent sender attempt and no approve-versus-dismiss race. |
| 11 | False pass and expired-token confound described above; no PostgreSQL case. |
| 12 | Recursive SQLite patch; PostgreSQL collision not deterministically established. |
| 13 | Useful newer-token/`last_claim_at` preservation check; lacks the complete surrounding ledger assertion. |
| 14 | Models lost worker token, but explicitly calls the helper; does not prove restart-loop wiring or final ledger correctness. |
| 15 | Early generic exception and returned outcomes covered; late exceptions, newer-token protection and full ledger missing. |
| 16 | Both revoke paths covered; no exhausted-room case or full ledger assertions. Calls `_prepare_cards` directly rather than proving next-run wiring. |
| 17 | Broad cases present, but defective fixtures/helper/provider described above. Reserved/unknown daily aggregate consistency and all-level counters are not fully asserted. |
| 18 | Missing before-07:00 unchecked case; unregistered case is optional; not all `left` fields are checked nonnegative. |
| 19 | Does not snapshot `first_batch_review_id` or review rows, nor all campaign fields. Clearing first-batch review could pass. No actual PUT interaction. |
| 20 | Missing admin case. Model construction and route registration do not prove HTTP 422/403/404 behaviour, missing-body handling or route-to-service wiring. Entitlement refusal is also untested. |
| 21 | PostgreSQL test exists, but does not identify the required business lock/blocker. |
| 22 | Useful definitions and correct time arithmetic; missing post-DST midnight boundaries and multiple in-period emails to one person proving distinct contacted counts. |
| 23 | **Never calls Aria’s outreach tool.** Tests a home helper rather than its integration into the actual home response. Identifier assertion is brittle. |
| 24 | Basic order comparison exists; cap/brand waiting cases are not compared with actual sender refusals. Suppression case also stops the enrolment, so ignoring suppression passes. No independent opt-out case, detail/privacy test, complete held/paused/outside-hours reasons, or strict next-10/overflow checks. Foreign fixture is not independently sendable. |
| 25 | Research cases are useful. Missing warm-up steps/holds, received replies, latest research-time assertion, UK-midnight research boundaries and record-level grounding. Checking whether text contains `"3"` and `"2"` does not prove the stated send counts. |

**Part B and Mike’s decisions**

[Out30.test.tsx](/Users/michaelrickards/dev/bh2-OUT-30/frontend/client/src/components/Out30.test.tsx:57) mostly tests exported formatting functions, not their use on owner screens.

- **B1:** No rendered section-order, progress, grounded pace countdown, expandable draft, Needs-you counts, result-period controls, or collapsed pipeline/spend tests.
- **B2:** A correct unused `headerLine()` can pass while the visible header remains wrong; “Replies always wait for you” is not required by the assertion.
- **B3:** None of the seven required screens is rendered with fixtures. Counting `<RecordText` and `<TechnicalDetails` occurrences proves no containment. A formatter can pass while screens continue exposing UUIDs. Missing-value hiding, useful identity replacement and the confidence threshold also need behavioural coverage.
- **B4:** No tests for collapsed settings sections, summaries, Advanced placement or Pause all on every tab.
- **B5/B6/D4:** Visual requirements need the agreed walkthrough evidence; none was established in this review. No Playwright addition is needed.
- **B7:** No protection against fabricated trends/new rates, or evidence that displayed KPI/sequence figures come from the defined sources.
- **D1:** Campaign wording and tooltip interaction have tests, but no button click proving PUT `{daily_cap: 20}`, refreshed live values, or reuse of the pattern for other limits.
- **D3:** No grounded overflow/waiting totals, prohibition of speculative clock times, or detail expansion test.

These gaps allow the original visible defects and ungrounded numbers to remain while helper tests pass.

**Execution evidence**

The checkout was clean; I changed no files.

- Normal pytest execution was blocked by the read-only sandbox’s inability to create fixture databases.
- A diagnostic run using the same schema/seed with an **in-memory SQLite fixture substitution** produced **102 failed, 8 passed, 2 skipped**. This is not an unmodified-suite result or concurrency proof. Most failures expose missing OUT-30 functions/fields; Test 11’s pass is demonstrably for the wrong reason.
- PostgreSQL tests skipped because `RLS_LOCAL_DATABASE_URL` was unset. I did not verify their execution.
- Vitest could not start: bundled configuration required a forbidden temporary write; the runner-loader fallback failed on `__dirname`.

The claim that every failure is RED only because intended behaviour is missing is therefore not supportable. Fix the harness defects and add the missing behavioural assertions before implementation approval.

CHANGES REQUESTED
