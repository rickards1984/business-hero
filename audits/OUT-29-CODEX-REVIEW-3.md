# OUT-29 tests — Codex review 3 (verbatim)

Commit fd51d08. Codex CLI, read-only sandbox, 10 Dec 2026.

---

Review-2 disposition, by inspection:

| Finding | Status |
|---|---|
| #1 Tenant isolation | **Partially resolved.** Foreign-account capture and foreign reply-ID refusal are added; scheduler and warm-up gaps remain below. |
| #2 Inactive owner / fresh audit snapshot | **Partially resolved.** Deactivation during search is covered; regrant during search is not. |
| #3 Provider-message identity | **Resolved.** Capture and backfill use distinct database/provider IDs. |
| #4 Inactivity | **Resolved.** Zero-volume, old-history-only and 19-recent-send cases are covered. |
| #5 `automation`-protected cards | **Resolved.** Included in the preserved set. |
| #6 Shared-brand capacity | **Resolved.** Partially remaining capacity is shared across two inboxes, including an existing card. |

Remaining findings:

1. **P1 — Scheduler isolation still relies on an unsendable foreign campaign.** [test_out29_autosend.py:164](/Users/michaelrickards/dev/bh2-OUT-29/backend/tests/test_out29_autosend.py:164), [test_out29_autosend.py:275](/Users/michaelrickards/dev/bh2-OUT-29/backend/tests/test_out29_autosend.py:275). The inherited B fixture still lacks a prospect, registered outreach mailbox, brand and compliance evidence. The forged-switch test adds B’s business/settings, but leaves those omissions. A scheduler that wrongly applies A’s permission to B could still send nothing because B fails unrelated eligibility checks. Seed a fully sendable B campaign and prove that its permission is the deciding gate.

2. **P2 — Foreign-mailbox promotion can pass through an unscoped lookup without detection.** [test_out29_warmup.py:139](/Users/michaelrickards/dev/bh2-OUT-29/backend/tests/test_out29_warmup.py:139). B’s mailbox has no qualifying recent sending history, so even an unscoped `step()` can leave it at 10 for insufficient volume. Catching every exception and rolling back also permits unrelated failures to satisfy the assertion. Give B qualifying evidence, prove B can promote its own mailbox, then assert A receives the specific tenant refusal without changing B’s stage or settings.

3. **P2 — The business-grant audit snapshot is not tested across an in-flight regrant.** [test_out29_autosend.py:254](/Users/michaelrickards/dev/bh2-OUT-29/backend/tests/test_out29_autosend.py:254). Revocation and regrant happen before `send_next()`. An implementation that rechecks permission under the claim lock but records the grant captured at entry still passes. Revoke/regrant to another owner during `search_before_claim`, then assert the dispatched message records that replacement grant’s owner and timestamp.

Verification: pytest stopped at fixture setup because the sandbox has no writable temporary directory; I continued by reading the code. No additional definite harness defect was identified. Runtime failures cannot be certified as exclusively missing behaviour. No files changed; uncommitted `backend/db.py` was excluded.

**CHANGES REQUESTED.**
