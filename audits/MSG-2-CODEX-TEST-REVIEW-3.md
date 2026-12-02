# MSG-2 — Codex TEST review 3 (verbatim)

Tests reviewed before implementation (RED), commit bc381ad. Repair cycle 3 of 3.

**REQUEST CHANGES** on `bc381adcbe773ab1e85efae4133b6a0ae8e757e6`. Test review 3 of 3; serves P3, P8 and P9.

1. **P1 — The real-tool test still bypasses several meaningful execution paths.**  
   **Where:** [test_assistant_identity_pg.py:332](/Users/michaelrickards/dev/bh2-MSG-2/backend/tests/test_assistant_identity_pg.py:332), assertions at line 343.  
   Every tool receives the same arguments. Invoice chasing lacks `invoice_id`; calendar creation lacks `date` and `start_time`; email drafting lacks `email_id`; quote lookup lacks `quote_number`. These fail validation or lookup before exercising their intended paths. The assertion that *any* INSERT occurred can be satisfied by another tool, and no individual tool result is checked. Consequently, regressions behind those early exits remain undetected.

   **Fix:** Supply valid, tool-specific arguments and synthetic prerequisite rows, retaining the injected `assistant_name`. Assert each tool’s expected result and persisted approval/draft where applicable, alongside unchanged settings. Mock external effects only. Assert explicit policy refusals for deliberately prohibited paths. The returned model wording can remain a staging check; the exact prompt policy already covers the automated portion.

2. **P2 — The real-page test has an incomplete HTTP fixture and an ambiguous Save selector.**  
   **Where:** [useAssistantName.test.tsx:209](/Users/michaelrickards/dev/bh2-MSG-2/frontend/client/src/hooks/useAssistantName.test.tsx:209), fetch fixture at line 42.  
   The fixture returns 404 for `/v1/automations/invoice-chasing`, which the real page requires. Its existing loading/error guard can therefore hide a correctly mounted field. If implementation places the field outside that guard, the test exercises an automation-load failure rather than the normal settings page. Once a successful automation response is provided, `/^save/i` matches both the required **Save** button and existing **Save rules** button.

   **Fix:** Return a complete successful invoice-chasing settings response, wait for the normal page to load, and select the rename button with `/^save$/i` or within the name field’s container. Assert the resulting PUT targets `/v1/business/assistant-name`.

Review-2 disposition:

| Finding | Result |
|---|---|
| 1 — Chat no-write coverage | **Partially resolved:** real dispatcher and source guards added; finding 1 above remains. |
| 2 — Logging test order | **Resolved:** fresh business IDs isolate process-wide deduplication. |
| 3 — Reset allow-list | **Resolved:** exact component entry and scanner self-test agree. |
| 4 — Protected settings | **Resolved:** all listed categories and unrelated settings are seeded and compared. |
| 5 — Refetch/page integration | **Partially resolved:** held-response GET assertion addresses refetch; finding 2 above affects page coverage. |
| 6 — Adversarial voice | **Resolved:** complete session configuration compared, allowing only the identity-line change. |
| 7 — Optional Vitest gate | **Resolved:** unconditional execution, missing-binary failure and zero-tests failure. |

**Both fixes can be folded in without another standalone test-review cycle**, provided the specified assertions are added without weakening existing coverage. Record their execution evidence for the independent implementation review. This verdict does not approve the current tests unchanged.

Verification: the three scanner self-tests passed; `bash -n check.sh` passed. I did not run `check.sh`, Vitest or PostgreSQL tests. Expected failures from absent implementation are excluded from these findings. No files were changed; the pre-existing untracked `data.db` was untouched.
