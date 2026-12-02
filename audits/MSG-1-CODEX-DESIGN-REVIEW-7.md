# MSG-1 Codex design review 7 (§4.3a v3)

Reviewed commit e3f466a, 2 Dec 2026. Verbatim.

CHANGES REQUESTED

1. **P2 — First-brief windows remain incomplete (review 6 finding 1).** [docs/MSG-1-DESIGN.md:103](/Users/michaelrickards/dev/bh2-MSG-1q/docs/MSG-1-DESIGN.md:103): `money_in`, `calls_summary` and `job_done` use “since the previous brief”, but only `chase_done` defines the first-brief fallback. Builders could report all history or nothing. **Fix:** specify a shared initial window and timestamp boundaries for all four types.

2. **P2 — Sent emails can qualify as awaiting a reply.** [docs/MSG-1-DESIGN.md:105](/Users/michaelrickards/dev/bh2-MSG-1q/docs/MSG-1-DESIGN.md:105): the predicate excludes messages with a *later* outgoing reply, but never excludes outgoing messages themselves. A synced, important sent email with no later reply therefore qualifies, potentially as urgent. **Fix:** require an inbound candidate, excluding the account’s own sent messages; test an incoming email followed by a synced outgoing reply produces no awaiting item.

3. **P2 — Brief-ready pushes lack a compatible delivery identity.** [docs/MSG-1-DESIGN.md:119](/Users/michaelrickards/dev/bh2-MSG-1q/docs/MSG-1-DESIGN.md:119): daily briefs containing unchanged overdue invoices qualify for push, while line 123 prohibits pushing the same event/state again. No separate brief-notification identity distinguishes these cases. **Fix:** key brief-ready pushes by business/user/brief date, explicitly separate them from event pushes and their cap, and test consecutive briefs alongside once-per-state urgent alerts.

Review 6 findings **2–5 are resolved**; finding **1 remains partial**. `done` matches the real action lifecycle. No further conflict found with R1–R7, privacy, standing permissions or the policy-document row.

Read-only; no tests run. This exhausts the stated repair cycle: escalate these remaining design decisions to Mike.

