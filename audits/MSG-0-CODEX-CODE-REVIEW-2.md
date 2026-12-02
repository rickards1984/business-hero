# MSG-0: Codex code review 2 (verbatim)

Reviewed: ticket/MSG-0-streaming after repair cycle 1. Command: codex exec -s read-only.

**REQUEST CHANGES**

1. **P2 — The async interface ignores the new commit point.** [ai_chat.py:969](/Users/michaelrickards/dev/bh2-MSG-0/backend/services/ai_chat.py:969) raises `Cancelled` even when cancellation arrives during the successful ledger write; [ai_chat.py:962](/Users/michaelrickards/dev/bh2-MSG-0/backend/services/ai_chat.py:962) then drops the committed reply through the stopped queue. Reproduced: final, non-estimated billing, but the consumer receives `Cancelled`. The commit-point amendment is reasonable, but must apply consistently to the interface MSG-1 actually uses. Add an async regression test.

2. **P2 — Cancellation during failure accounting still trips the breaker.** [ai_chat.py:900](/Users/michaelrickards/dev/bh2-MSG-0/backend/services/ai_chat.py:900) records the failure, then trips the breaker without rechecking cancellation. Reproduced by setting cancellation inside `_record`: the caller receives `Cancelled`, but OpenAI is marked down. The amendment exempts successful replies only; this still violates §5 and leaves review-1 finding 1 partially unresolved.

3. **P2 — Whitespace-only Anthropic arguments still bypass validation.** [ai_chat.py:591](/Users/michaelrickards/dev/bh2-MSG-0/backend/services/ai_chat.py:591) strips received fragments and substitutes the initial object when they become empty. Reproduced: `arguments=["   "]`, `initial={}` returns `"{}"`. Preserve initial input when no substantive argument stream was supplied, but reject a whitespace-only JSON payload. Review-1 finding 5 is only partially resolved.

Review-1 findings **2, 3, 4, 6, and 7 are resolved**. Finding **8’s named coverage gaps are addressed**, though the cancellation cases above need tests. The consumer-task amendment retaining `asyncio.CancelledError` is appropriate.

Verification: the exact command failed before collection because no temporary directory was writable. Retrying with `-s` produced **136 passed, 11 setup errors**, all caused by that sandbox restriction. The three reproductions above ran independently. No files changed.
