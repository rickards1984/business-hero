# OUT-29 — Codex code review 3 (verbatim)

Commit e1a565d. Codex CLI, read-only sandbox, 10 Dec 2026.

---

Reviewed `2a5e678..e1a565d` for the North Star correctness and safety prerequisites.

Review-2 findings:

- **6 — Resolved through safe handover.** Classification receives the whole recipient text up to 12,000 characters; longer replies bypass classification and go to the owner. Opt-out detection still checks the whole text first.
- **7 — Resolved.** Aria receives the recorded warm-up steps, including timestamps and available reasons.
- **9 — Resolved.** Header-like text and signatures no longer discard subsequent recipient words.
- **10 — Resolved.** HTML text following the quoted element survives.
- **11 — Resolved.** Max flow handles shared inbox, campaign and brand limits without greedy ordering. It matched exhaustive minimum-cut calculations on 1,000 generated graphs.

The conservative `own_words/_our_lines` approach is consistent with your stated tradeoff: ambiguous unquoted history remains eligible for opt-out detection. I am not treating resulting false positives as defects.

New finding:

12. **P1 — Reply text overwrites the inbox-address set, causing subsequent opt-outs to be skipped.** [outreach_replies.py:388](/Users/michaelrickards/dev/bh2-OUT-29/backend/services/outreach_replies.py:388). `own` initially holds the business’s inbox addresses, but this assignment replaces it with the current reply’s text. On the next iteration, `sender in own` at line 362 becomes a substring check against that previous reply. Reproduced two messages from the same prospect: first, “My email is person@example.invalid. Can you call me?”; second, “Please remove me from your list.” The second message produces **no reply record and no suppression** during that scan. Suppression is deferred until another scan happens to process it. Use separate variables for inbox addresses and recipient text, and add a multi-message regression test.

Verification: **64 targeted tests passed** using in-memory SQLite, plus the batch reproduction and max-flow checks. The builder’s **6,084-pass `check.sh full`** result was not independently rerun. No files changed.

**CHANGES REQUESTED.**
