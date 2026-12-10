# OUT-29 — Codex code review 2 (verbatim)

Commit 2a5e678. Codex CLI, read-only sandbox, 10 Dec 2026.

---

Reviewed `47c5c46..2a5e678` against the first review and AGENTS.md. This review serves the North Star correctness and safety prerequisites.

**Original eight findings:**

1. **P1 — Resolved: quoted unsubscribe footer causes suppression.** [outreach_replies.py:162](/Users/michaelrickards/dev/bh2-OUT-29/backend/services/outreach_replies.py:162). The original positive-reply reproduction now retains the recipient’s words and creates no suppression. However, the stripping introduces the separate false negatives below.

2. **P1 — Resolved: body committed before suppression.** [outreach_replies.py:277](/Users/michaelrickards/dev/bh2-OUT-29/backend/services/outreach_replies.py:277), [outreach_replies.py:367](/Users/michaelrickards/dev/bh2-OUT-29/backend/services/outreach_replies.py:367). Fetching no longer persists anything. Both `original()` and `scan()` store the body and apply safety consequences in the same transaction under the business lock. The failure/retry regression passes. No new transaction defect identified; PostgreSQL concurrency was not independently exercised.

3. **P1 — Resolved: settings show “Off” while legacy grants send.** [outreach_autopilot.py:221](/Users/michaelrickards/dev/bh2-OUT-29/backend/services/outreach_autopilot.py:221), [OutreachPage.tsx:146](/Users/michaelrickards/dev/bh2-OUT-29/frontend/client/src/pages/OutreachPage.tsx:146). Valid legacy grants are surfaced, with a Switch off action that revokes them. The regression passes.

4. **P2 — Resolved: allocation ignores all-mail ceiling.** [outreach_research.py:1392](/Users/michaelrickards/dev/bh2-OUT-29/backend/services/outreach_research.py:1392). Mailbox room now incorporates reserved, accepted and unknown all-mail usage through the send path’s `mailbox_ceiling()`. The exhausted-provider-ceiling regression passes.

5. **P2 — Resolved original overcount; replacement has a new defect.** [outreach_research.py:1441](/Users/michaelrickards/dev/bh2-OUT-29/backend/services/outreach_research.py:1441). Shared brand and campaign limits now constrain the result, fixing the original brand-limit-of-one example. See finding 11 for undercounting.

6. **P2 — Not resolved: classification still loses fetched text.** [outreach_replies.py:178](/Users/michaelrickards/dev/bh2-OUT-29/backend/services/outreach_replies.py:178). `_bounded()` retains only the first and last 6,000 characters. Reproduced a question between 6,500 leading and 6,500 trailing characters disappearing from classifier input. The new end-of-message test passes, but A7 explicitly requires classification to read the whole fetched text.

7. **P2 — Not fully resolved: Aria still cannot inspect the warm-up log.** [outreach_dashboard.py:528](/Users/michaelrickards/dev/bh2-OUT-29/backend/services/outreach_dashboard.py:528). `sending_today` now exposes permissions, current limits and progress, with grounding coverage. However, it reduces `status["steps"]` to today’s destination stages. Previous transitions, timestamps and recorded reasons remain unavailable through this tool. Asking why an inbox increased yesterday still cannot retrieve its recorded explanation.

8. **P3 — Resolved: repeated settings queries in `_today_room`.** [outreach_research.py:1377](/Users/michaelrickards/dev/bh2-OUT-29/backend/services/outreach_research.py:1377). Boost settings and mailboxes are loaded once; campaign and brand calculations reuse them. The repeated database lookups identified previously are removed.

**New P1/P2 defects:**

9. **P1 — Plain-text stripping discards genuine opt-outs after header-like text or signatures.** [outreach_replies.py:156](/Users/michaelrickards/dev/bh2-OUT-29/backend/services/outreach_replies.py:156). Both:
   - `From: Alex at Example Ltd\nPlease remove me from your list.`
   - `Sent from my iPhone\nPlease remove me from your list.`

   produce empty classifier text and **zero suppressions** in the service harness. `break` discards every subsequent line without establishing that it belongs to quoted history. The reply is paused/handed over, but the permanent opt-out is lost. Preserve unquoted recipient text, including text after signatures.

10. **P1 — HTML stripping deletes recipient text after the quoted element.** [google_gmail.py:414](/Users/michaelrickards/dev/bh2-OUT-29/backend/providers/google_gmail.py:414). The `gmail_quote` regex consumes everything through the end of the document. Reproduced `<div class="gmail_quote"><blockquote>Previous offer</blockquote></div><div>Please remove me.</div>` converting to an empty string. A bottom-posted opt-out is therefore unavailable to suppression. Remove only the quoted subtree and preserve subsequent siblings.

11. **P2 — “Left today” depends on campaign ID order and undercounts feasible capacity.** [outreach_research.py:1447](/Users/michaelrickards/dev/bh2-OUT-29/backend/services/outreach_research.py:1447). With inboxes X/Y and brands A/B each allowing five, and campaigns ordered X→A, Y→A, X→B, the greedy calculation returns **5**. Sending five through Y→A and five through X→B permits **10** under those same limits. Calculate feasible shared capacity without consuming resources according to arbitrary campaign IDs.

Verification: **26 targeted tests passed**, using in-memory SQLite to accommodate the read-only sandbox, plus the additional reproductions above. The builder’s **6,075-pass `check.sh full`** result was not independently rerun. No files changed.

**CHANGES REQUESTED.**
