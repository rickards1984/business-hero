# MSG-0: Codex code review 3 (verbatim)

Reviewed: ticket/MSG-0-streaming at 2f5be34. Command: codex exec -s read-only.

**REQUEST CHANGES** — reviewed `2f5be34`.

1. **P2 — Async cancellation can still discard a committed reply.** At [ai_chat.py:1006](/Users/michaelrickards/dev/bh2-MSG-0/backend/services/ai_chat.py:1006), when cancellation and `queue.get()` complete together, the completed getter’s result is discarded. If it contains the reply, `committed_reply()` finds an empty queue and raises `Cancelled`. Reproduced using the existing OpenAI fixture with a brief event-loop delay: final billing `(100, 20, estimated=False)`, but no reply delivered. Preserve a completed getter’s reply when handling cancellation and add a regression test for simultaneous completion. **Review-2 finding 1 remains partially unresolved.**

Review-2 findings **2 and 3 are resolved**. No P1 defects found.

Requested tests: **143 passed, 11 setup errors**, all due to the read-only sandbox preventing temporary-directory creation. No files changed.

The allowed repair cycles are exhausted; **escalate to Mike**.
