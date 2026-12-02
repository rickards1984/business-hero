# MSG-0 — Codex PACKET review 3 (verbatim)

**REQUEST CHANGES** — reviewed `ff66844`. No P0 findings.

Review-2 finding **2 is resolved**: success and text-only truncation retain the reply, using final usage when available or `_worst` with `estimated=True`. This matches `ai_chat.turn` at lines 511–513.

1. **P1 — The revised caller-cancellation guarantee lacks a supporting interface.**  
   **Where:** [Ticket §5, lines 80–83](/Users/michaelrickards/dev/bh2-MSG-0/docs/MSG-0-TICKET.md:80), [§2 threading contract](/Users/michaelrickards/dev/bh2-MSG-0/docs/MSG-0-TICKET.md:38).  
   Moving the one-second bound from worker termination to caller release is reasonable, but §2 still specifies only synchronous `turn_stream` and `queue_events(loop, queue)`. That callback helper receives neither the cancellation event nor the awaiting task. Suppressing queue events cannot release a coroutine awaiting the worker; the existing caller pattern awaits `asyncio.to_thread` directly ([assistant_chat.py:880](/Users/michaelrickards/dev/bh2-MSG-0/backend/assistant_chat.py:880)). Before headers arrive, there may be no callback at all. Review-2 finding 1 therefore remains incomplete.

   **Change:** Specify an async wrapper or explicit caller protocol that independently monitors cancellation, releases the waiter within one second with the defined exception, suppresses subsequent events, and retains responsibility for worker completion and exactly-once settlement. Align §2’s signature and §6’s acceptance criteria with that contract. Test cancellation through this actual interface before headers and with ineffective/failed closure—not through a test-only cancellation mechanism.

No other defects identified in the v3 changes. Resolved findings were not reopened.

No files modified. `check.sh` was not run: this was a documentation-only packet review.
