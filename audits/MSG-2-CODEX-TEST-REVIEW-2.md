# MSG-2 — Codex TEST review 2 (verbatim)

Tests reviewed before implementation (RED), commit 64e932f. Repair cycle 2 of 3.

**REQUEST CHANGES** on `64e932f`.

The approved 2a/2b split is sound: the interim notice makes the limitation explicit, and customer-facing identity and disclosure remain unchanged. Meeting, email, receptionist, WhatsApp and backend-error work is correctly deferred. §10 generally makes the earlier contracts concrete; the remaining blockers concern ineffective assertions, missing coverage and test contradictions. This review serves P3, P8 and P9.

1. **P1 — Chat’s no-write assertion still passes trivially.**  
   **Where:** [test_assistant_identity.py:351](/Users/michaelrickards/dev/bh2-MSG-2/backend/tests/test_assistant_identity.py:351), test at line 379.  
   `_execute_tool_async` is replaced with a function that only returns success. Storage therefore stays unchanged regardless of the real tool implementation. The returned answer is unused, and the scripted answer contains no URL. The writer regex also permits a tool calling `assistant_identity.set_name()`. Review-1 finding 8 remains open.  
   **Fix:** Exercise the real dispatcher and relevant write-capable tools against synthetic storage, mocking external effects only. Assert rejected attempts and unchanged storage. Assert the returned settings link; distinguish prompt-policy coverage from model behaviour.

2. **P2 — Once-only logging test conflicts with the process-wide contract.**  
   **Where:** [test_assistant_identity.py:156](/Users/michaelrickards/dev/bh2-MSG-2/backend/tests/test_assistant_identity.py:156).  
   The preceding parametrized test already resolves business A’s `"Siri"` and `7`. A correct process-wide deduplication implementation will suppress these logs here, failing the expected counts. Passing this test alone would conceal the problem.  
   **Fix:** Use fresh business IDs for the logging test, or explicitly isolate the deduplication state. Preserve repeated reads within the test.

3. **P2 — The reset allow-list rejects the required component.**  
   **Where:** [frontend_allowed_aria.json:148](/Users/michaelrickards/dev/bh2-MSG-2/backend/tests/fixtures/msg2/frontend_allowed_aria.json:148).  
   The exemption belongs to `pages/AriaAutomationsSettings.tsx`, while §10 and Vitest require the button in `components/AssistantNameField.tsx`. The scanner rejects the required copy there; its stale-entry test also demands the page entry exist.  
   **Fix:** Move the exemption to the required component with its exact intended source line. Add that case to the scanner self-tests.

4. **P1 — Preservation tests still omit most protected settings.**  
   **Where:** [test_assistant_identity_pg.py:205](/Users/michaelrickards/dev/bh2-MSG-2/backend/tests/test_assistant_identity_pg.py:205), [239](/Users/michaelrickards/dev/bh2-MSG-2/backend/tests/test_assistant_identity_pg.py:239).  
   Contention now meaningfully exercises real writers, but fixtures chiefly contain `assistant_name` and invoice chasing. A rename that drops `outreach_*`, `xero_*`, `accounting_duplicates`, `whatsapp_briefings` or `aria_memory` can pass. Review-1 finding 9 explicitly required comparing all protected keys.  
   **Fix:** Seed distinct values for every protected category and unrelated settings. Assert their exact preservation through rename/reset and contention, accounting for generic PUT’s intentional replacement of unprotected settings.

5. **P2 — Frontend tests do not prove refetch or page integration.**  
   **Where:** [useAssistantName.test.tsx:148](/Users/michaelrickards/dev/bh2-MSG-2/frontend/client/src/hooks/useAssistantName.test.tsx:148).  
   Updating the query cache from the PUT response can satisfy the “refetches” test without another GET. All field tests render a synthetic `Page`, so they also pass if `/settings/aria` never mounts the field.  
   **Fix:** Assert a post-save GET and release its response explicitly. Add a settings-page integration test that finds and operates the field through the actual page.

6. **P2 — Voice’s adversarial integration requirement remains uncovered.**  
   **Where:** [test_assistant_identity.py:419](/Users/michaelrickards/dev/bh2-MSG-2/backend/tests/test_assistant_identity.py:419), [435](/Users/michaelrickards/dev/bh2-MSG-2/backend/tests/test_assistant_identity.py:435).  
   The helper snapshot is strong, but the socket test only checks identity substrings for Max/Sam. A handler could append conflicting instructions or alter tools for an instruction-shaped name while these tests pass. Voice remains in 2a under §3.  
   **Fix:** Run the specified adversarial names through the socket harness and compare the complete outbound instructions and tools against the default session, allowing only the identity-line difference.

7. **P2 — Vitest can silently disappear from the verification gate.**  
   **Where:** [check.sh:71](/Users/michaelrickards/dev/bh2-MSG-2/check.sh:71).  
   The gate skips Vitest unless `package.json` matches an exact textual pattern. Removing or reformatting the script can therefore bypass mandatory frontend tests while the gate remains green. This contradicts the script’s fail-closed policy.  
   **Fix:** Make frontend tests mandatory here; fail when the required script is absent. Avoid using JSON formatting as the condition for running verification.

Verification: all three frozen fixtures match the pre-implementation prompt functions. The three scanner self-tests passed, and a direct scanner probe confirmed finding 3. I did not run `check.sh`, Vitest or PostgreSQL tests; no files were changed. Expected failures from absent implementation are not findings.
