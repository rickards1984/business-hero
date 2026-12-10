# OUT-29 — Codex code review 1 (verbatim)

Commit 47c5c46. Codex CLI, read-only sandbox, 10 Dec 2026.

---

Reviewed `e16857b..47c5c46`. Findings:

1. **P1 — Quoted unsubscribe footers suppress genuine replies.** [outreach_replies.py:333](/Users/michaelrickards/dev/bh2-OUT-29/backend/services/outreach_replies.py:333). Gmail’s fetched body includes quoted history, and every outgoing outreach email contains “Unsubscribe: …”. A positive reply quoting that footer is therefore classified as an unsubscribe and permanently suppressed. Reproduced with “Yes please, can we book a call?” followed by the quoted footer. Detect intent in the recipient’s new text; test plain-text and HTML quotation handling.

2. **P1 — Committing the body before suppression can permanently lose an opt-out.** [outreach_replies.py:215](/Users/michaelrickards/dev/bh2-OUT-29/backend/services/outreach_replies.py:215). `_fetch_body` commits before `original()` starts its safety transaction. If suppression fails or the worker stops, subsequent reads return the cached body immediately without retrying suppression. Reproduced: retry returned `available` with zero suppressions. During capture, a concurrent scanner can also consume the truncated stored body before the worker holding the full text processes an opt-out beyond character 12,000. Persist the body and its safety consequences atomically, or durably track incomplete processing.

3. **P1 — Settings can say “Off” while automatic sending continues.** [outreach_autopilot.py:222](/Users/michaelrickards/dev/bh2-OUT-29/backend/services/outreach_autopilot.py:222), [OutreachPage.tsx:143](/Users/michaelrickards/dev/bh2-OUT-29/frontend/client/src/pages/OutreachPage.tsx:143). Existing campaign grants remain valid, but business status considers only the new business grant. The replacement UI then says “Off” and hides “Switch off”. Reproduced `on=False` alongside a valid campaign grant. Surface legacy permissions and always offer revocation when any automatic permission exists, without implicitly expanding consent.

4. **P2 — Card allocation ignores the inbox’s remaining all-mail ceiling.** [outreach_research.py:1400](/Users/michaelrickards/dev/bh2-OUT-29/backend/services/outreach_research.py:1400). `_today_room` subtracts cold-email usage only. With a provider ceiling of five already consumed by replies, it still reports room for five cold-email cards; reservation subsequently refuses them. Reproduced this discrepancy. Include remaining `outreach_daily_usage` safety capacity when allocating cards.

5. **P2 — “Left today” ignores brand and campaign constraints.** [outreach_dashboard.py:537](/Users/michaelrickards/dev/bh2-OUT-29/backend/services/outreach_dashboard.py:537). Summing inbox room overstates sendable capacity. Reproduced a brand limit of one with five reported remaining. Multiple inboxes sharing a brand compound the error. Calculate capacity across the actual inbox–campaign–brand relationships.

6. **P2 — Classification never receives the whole fetched text.** [outreach_replies.py:349](/Users/michaelrickards/dev/bh2-OUT-29/backend/services/outreach_replies.py:349). Only opt-out matching uses `full`; classification receives the reread, truncated body through `_context`. Reproduced a question after character 13,000 missing from the classifier’s 12,000-character input. This contradicts A7. Preserve the full recipient text for classification separately from bounded storage.

7. **P2 — The new permission and warm-up information is unavailable to Aria.** [outreach_dashboard.py:485](/Users/michaelrickards/dev/bh2-OUT-29/backend/services/outreach_dashboard.py:485). The new projections are exposed through setup HTTP routes, but `get_outreach_dashboard` still calls `build()`, and the settings tool still reports permissions unavailable. Aria cannot inspect the new switch or warm-up log when asked why sending stopped or increased. Add tenant-scoped tool access and grounding coverage, as AGENTS.md requires.

8. **P3 — `_today_room` repeatedly reloads identical settings.** [outreach_research.py:1399](/Users/michaelrickards/dev/bh2-OUT-29/backend/services/outreach_research.py:1399). Measured eight queries for one unboosted inbox, brand and campaign. Query count grows approximately as `5 + stage-20 inboxes + campaigns + 2 × brands`, plus boosted-mailbox lookups. Campaigns sharing an inbox repeatedly fetch the same settings document. Load boosts once and batch/cache inbox and brand calculations.

The **fixture change does not weaken its stated withdrawal assertion**: the executing card is verified unchanged before cleanup, and the recipient assertion remains.

A GET caching fetched content is acceptable here as internal hydration; applying a discovered opt-out is also appropriate. The transactional failure in finding 2 makes the current implementation unsafe.

No additional definite defect found in tenant predicates, claim-time permission/entitlement rechecks, the warm-up eligibility checks, or logging configuration.

Verification: six targeted scenarios reproduced using the existing harness with in-memory SQLite and fake providers. No files changed. The builder’s **6066-pass `check.sh full`** result was not independently rerun in this read-only environment; PostgreSQL concurrency and browser behaviour remain unverified.

**CHANGES REQUESTED.**
