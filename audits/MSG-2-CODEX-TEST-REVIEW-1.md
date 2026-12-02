# MSG-2 — Codex TEST review 1 (verbatim)

Tests reviewed before implementation (RED), commit 9dd63d9.

**REQUEST CHANGES.** At `9dd63d9`, the tests do not cover every acceptance criterion or the §4 matrix. Several would pass with disconnected helpers or materially incorrect behaviour. This review supports P3, P8 and P9. No P0 findings.

1. **P1 — Endpoint authorisation is not exercised.**  
   **Where:** [test_assistant_identity.py:138](/Users/michaelrickards/dev/bh2-MSG-2/backend/tests/test_assistant_identity.py:138), [329](/Users/michaelrickards/dev/bh2-MSG-2/backend/tests/test_assistant_identity.py:329).  
   The endpoint test checks route registration and an error-conversion helper, not requests. An endpoint that bypasses owner checks could pass. The role table tests only setting; reset is tested only for staff in PostgreSQL. `ADMIN` is merely another non-member UUID, without platform-admin state. Nothing verifies `_is_active_owner(..., lock=True)` within the write transaction.  
   **Change:** Exercise PUT set/reset through the actual route for every specified role, including a real simulated platform admin and revoked owner; assert 403 and unchanged storage on denial. Verify the locked owner check and GET settings’ resolved name for default, renamed, reset and malformed values.

2. **P1 — Prompt tests cannot establish unchanged rules or safe placement.**  
   **Where:** [test_assistant_identity.py:178](/Users/michaelrickards/dev/bh2-MSG-2/backend/tests/test_assistant_identity.py:178), [198](/Users/michaelrickards/dev/bh2-MSG-2/backend/tests/test_assistant_identity.py:198).  
   Comparing two newly generated chat prompts permits identical regressions in both. Placement after `## Personality` does not mean after the rules. Voice and meeting checks mostly assert substrings or absence. `prompt_line()` could contain the required JSON string plus an unsafe extra instruction. There are no adversarial mocked chat/voice/meeting turns.  
   **Change:** Freeze pre-change baselines and assert exactly the permitted §7/§4a differences. Assert the complete identity sentence, placement and absence of name interpolation in rule text. Exercise the specified instruction-shaped names through mocked turns and compare tools, disclosure and identity rules.

3. **P1 — Meeting snapshot lifecycle is untested.**  
   **Where:** [test_assistant_identity.py:220](/Users/michaelrickards/dev/bh2-MSG-2/backend/tests/test_assistant_identity.py:220), [247](/Users/michaelrickards/dev/bh2-MSG-2/backend/tests/test_assistant_identity.py:247).  
   Manually supplying `assistant_name` to a prompt and transcript helper does not prove meeting creation stores it or subsequent callers supply it. An unused `assistant_name_snapshot()` helper would satisfy its test.  
   **Change:** Start a meeting as Max, inspect persisted `prep_data`, rename to Sam, continue typed and voice turns, and reopen history. Assert Max throughout, including frontend labels; cover legacy meetings and a new meeting using Sam.

4. **P1 — Email rendering, reviewed-card preservation and bypass protection are missing.**  
   **Where:** [test_assistant_identity.py:269](/Users/michaelrickards/dev/bh2-MSG-2/backend/tests/test_assistant_identity.py:269).  
   Calling `sign_off()` directly proves no caller uses the resolver. Searching for two exact source spellings can pass with `sign_off("Aria", ...)`, a constant alias, or removed calls. Checking only `"AI assistant"` permits removal of the remaining disclosure.  
   **Change:** Test rendered chat replies, single/combined chases and outreach, with exact disclosure and no-owner fallback. Mock delivery for draft-Max → rename-Sam → approve, asserting the original sign-off is sent and new drafts use Sam. Test model-supplied sign-off removal and edited-sign-off refusal with the renamed identity.

5. **P1 — Receptionist integration, greeting and session timing are missing.**  
   **Where:** [test_assistant_identity.py:260](/Users/michaelrickards/dev/bh2-MSG-2/backend/tests/test_assistant_identity.py:260), [212](/Users/michaelrickards/dev/bh2-MSG-2/backend/tests/test_assistant_identity.py:212).  
   An isolated identity block can pass while the actual receptionist prompt omits it or adds contradictory disclosure instructions. Neither opening greeting payload is tested. Voice/call identity retention across a rename is absent.  
   **Change:** Snapshot the actual receptionist prompt and opening payload for default/renamed identity × default/custom greeting. Test existing voice sessions and calls retain Max after renaming, while new sessions/calls use Sam.

6. **P1 — Frontend behaviour and tenant isolation have no executable coverage.**  
   **Where:** [test_assistant_identity_frontend.py:36](/Users/michaelrickards/dev/bh2-MSG-2/backend/tests/test_assistant_identity_frontend.py:36).  
   A hook containing the two searched strings but always returning Aria passes the hook test. There is no required component test or coverage of save failure, reset, reload, business switching or authentication lifecycle.  
   **Change:** Add component/hook integration tests for save and refetch, displayed failure, reset and persisted reload; A→B switching with distinct names; sign-in refetch and sign-out clearing. Include delayed responses so A cannot overwrite B’s displayed identity.

7. **P1 — Read-tool, notification and backend-error matrix entries remain unproven.**  
   **Where:** [test_assistant_identity.py:301](/Users/michaelrickards/dev/bh2-MSG-2/backend/tests/test_assistant_identity.py:301), [308](/Users/michaelrickards/dev/bh2-MSG-2/backend/tests/test_assistant_identity.py:308).  
   `assistant_name_for_overview()` can pass without `get_business_overview` returning the field. Likewise, `draft_replies_notice("Max")` does not establish that the notification path resolves the current business’s name. The backend-error allow-list test is absent.  
   **Change:** Invoke the actual overview tool and notification path with separately named businesses. Add the specified backend-error inventory/allow-list test, distinguishing business-scoped and platform messages.

8. **P1 — Chat’s refusal-to-rename criterion is effectively untested.**  
   **Where:** [test_assistant_identity.py:315](/Users/michaelrickards/dev/bh2-MSG-2/backend/tests/test_assistant_identity.py:315).  
   Any occurrence of `"Settings"` passes the prompt assertion, even if unrelated. A mutating tool named `update_preferences` passes the tool-name blacklist. Neither proves the requested link or unchanged state.  
   **Change:** Exercise “call yourself Max” through the chat path, asserting the settings link and unchanged stored name. Check relevant tool execution cannot write this preference, rather than relying on tool-name substrings.

9. **P1 — Concurrency tests do not force the required contention.**  
   **Where:** [test_assistant_identity_pg.py:103](/Users/michaelrickards/dev/bh2-MSG-2/backend/tests/test_assistant_identity_pg.py:103), [132](/Users/michaelrickards/dev/bh2-MSG-2/backend/tests/test_assistant_identity_pg.py:132).  
   The barrier synchronises thread starts, not conflicting database reads; an unlocked implementation can pass when scheduling serialises operations. There is no three-operation contention scenario. The “permission” is synthetic `automations.send_email`, rather than a real standing-permission setting. The first lock test does not prove the rename reached its lock attempt; thread termination is not asserted.  
   **Change:** Use controlled transaction checkpoints and real permission data, testing relevant orderings of rename, generic save and revoke. Capture every worker exception, assert completion, release locks in cleanup, and compare all protected keys. Include a stale save carrying an old name, not only omission.

10. **P2 — Validation expectations diverge from the ticket and omit important cases.**  
    **Where:** [test_assistant_identity.py:87](/Users/michaelrickards/dev/bh2-MSG-2/backend/tests/test_assistant_identity.py:87), [112](/Users/michaelrickards/dev/bh2-MSG-2/backend/tests/test_assistant_identity.py:112).  
    Requiring `"Ｍax"` to become `"Max"` imposes NFKC output normalisation; §3 specifies NFC output and NFKC folding for refusal checks. Missing coverage includes decomposed Unicode, non-Latin letters, non-string writes, refusal normalisation using apostrophes/spaces, and once-only malformed-value logging. A nonempty exception does not prove the message explains why. Resolver isolation uses one named business and one absent row, without rename freshness.  
    **Change:** Correct the NFC expectation and add these cases, including two populated businesses and repeated reads after renaming using the specified session API.

11. **P2 — Frontend allow-list is broader than approved and can hide violations.**  
    **Where:** [test_assistant_identity_frontend.py:13](/Users/michaelrickards/dev/bh2-MSG-2/backend/tests/test_assistant_identity_frontend.py:13), [30](/Users/michaelrickards/dev/bh2-MSG-2/backend/tests/test_assistant_identity_frontend.py:30).  
    Entire admin pages and the hook are exempt, although §4 does not grant those file-wide exemptions. Any line containing “Reset to Aria” exempts every other literal on that line.  
    **Change:** Allow only specific approved literals/contexts. Test the scanner against allowed and forbidden examples, including unrelated Aria copy beside reset text and business-specific admin-page text.

12. **P2 — Tests prescribe several APIs the ticket does not specify.**  
    **Where:** [test_assistant_identity.py:78](/Users/michaelrickards/dev/bh2-MSG-2/backend/tests/test_assistant_identity.py:78), [247](/Users/michaelrickards/dev/bh2-MSG-2/backend/tests/test_assistant_identity.py:247), [329](/Users/michaelrickards/dev/bh2-MSG-2/backend/tests/test_assistant_identity.py:329).  
    These include `validate`, `set_name`, exception classes, `assistant_name_snapshot`, `receptionist_identity_block`, `draft_replies_notice`, `assistant_name_for_overview`, `assistant_name_http_error`, optional-session resolution, and new helper arguments. The exact 422 status and reset-by-key-deletion are also additional assumptions.  
    **Change:** Internal seams are acceptable implementation choices **when supplemented by public-behaviour tests**; they are not acceptable substitutes for those tests or mandatory ticket contracts. Document chosen conventions or loosen assertions where equivalent implementations satisfy the ticket. `name(session, business_id)` and `prompt_line(name)` are explicitly specified.

Static review only; I did not run `check.sh` or PostgreSQL tests, and modified no files. Expected failures before implementation are not findings—the missing and ineffective assertions above are the approval blockers.
