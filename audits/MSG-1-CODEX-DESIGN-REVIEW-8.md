# MSG-1 Codex design review 8 (§4.3a v4, the extra review Mike approved)

Reviewed commit 3e00c2a, 2 Dec 2026. Verbatim.

CHANGES REQUESTED

1. **P2 — The new window can permanently miss payments.** [docs/MSG-1-DESIGN.md:98](/Users/michaelrickards/dev/bh2-MSG-1q/docs/MSG-1-DESIGN.md:98) compares payment dates with brief-generation timestamps. Existing transactions use a date-only field (`backend/accounting.py:35`). A payment dated today but recorded after today’s 07:30 brief falls before tomorrow’s lower boundary and is never reported. Delayed sync creates the same problem. **Fix:** select newly recorded/synced payments using a durable observation cursor and stable payment-ID deduplication; retain payment date for display. Test same-day recording after the brief and late sync.

Review 7’s three requested changes are present. No further conflict found with R1–R7, privacy, standing permissions or the policy-document row. `done` correctly identifies successful actions; `executing` does not.

Read-only review; no files changed or tests run.

