# MSG-0 — Codex PACKET review 1 (verbatim)

Reviewed docs/MSG-0-TICKET.md v1 on bbb11f5.

**REQUEST CHANGES** — reviewed packet `bbb11f5` against AGENTS.md §6 and the design’s §5.4/§11. No P0 findings.

The baseline claims are substantially correct: `turn` performs one round, never executes tools, records attempts, and handles `Rejected` and tool truncation as described. Neither adapter streams; no existing `cache_control` implementation was found. The packet nevertheless leaves important costing and lifecycle contracts undefined.

1. **P1 — Cache usage is discarded before the proposed costing changes.**  
   **Where:** Ticket lines 26–27; `backend/services/ai_router.py:223`, `ai_chat.py:246`, `ai_text.py:135`.  
   Anthropic’s `_anthropic_usage` retains only input/output tokens. `_record` independently calculates ledger pence, while `ai_text` also consumes the shared adapters and token helpers. Updating `_tokens` and `_pence` alone cannot deliver correct cache accounting across these paths.  
   **Change:** Specify preservation of cache usage through parsing, exceptions, ledger recording and reservation settlement. Include `ai_router` and `ai_text` in the impact assessment. Require tests asserting actual recorded pence and token totals for both `turn` and affected text callers, including malformed replies carrying usage.

2. **P1 — Partial streaming usage can be mistaken for final billable usage.**  
   **Where:** Ticket lines 21, 24, 33–36.  
   “Usage if reported” is insufficient: Anthropic reports usage at message start and cumulative updates thereafter. Cancellation or failure can leave valid integer counts that are only a lower bound. OpenAI’s final usage chunk can be missing on interruption. [Anthropic streaming](https://platform.claude.com/docs/en/build-with-claude/streaming), [OpenAI streaming](https://developers.openai.com/api/reference/resources/chat/subresources/completions/streaming-events).  
   **Change:** Define final versus provisional usage explicitly. Incomplete usage must trigger the conservative estimated-cost policy, not be recorded as complete actual usage. Test cancellation after `message_start`, failure after intermediate usage, cumulative updates without double counting, OpenAI’s empty-choices usage chunk, and interruption before that chunk.

3. **P1 — Full input price is not a conservative cache-write fallback.**  
   **Where:** Ticket lines 21, 26, 36–37; `ai_chat.py:448`.  
   Anthropic’s default five-minute cache writes cost **1.25×** base input; one-hour writes cost **2×**. Existing `_worst` pricing has no cache-write uplift. The proposed unknown-cache-rate fallback therefore undercounts writes and can under-reserve budget. Read rates also differ by model. [Anthropic cache pricing](https://platform.claude.com/docs/en/build-with-claude/prompt-caching).  
   **Change:** Specify the supported TTL, per-model rates and a conservative unknown-write policy. Include cache-write premiums in missing-usage estimates and admission reservations. Require hand-calculated tests for cold writes, warm reads, mixed usage, unknown cache prices and cancellation without final usage.

4. **P1 — Cached-token arithmetic and price configuration need explicit contracts.**  
   **Where:** Ticket line 26; `ai_costs.py:93–154`.  
   Anthropic’s ordinary input excludes cache reads/writes; OpenAI’s cached tokens are part of its prompt total. Applying one arithmetic rule to both will omit or double-count tokens. Existing pricing also supports long-context thresholds and `AI_PRICES_JSON` overrides. [Anthropic usage accounting](https://platform.claude.com/docs/en/build-with-claude/prompt-caching), [OpenAI caching](https://developers.openai.com/api/docs/guides/prompt-caching).  
   **Change:** State provider-specific formulas, total-token meter semantics, threshold selection using total prompt size, and compatibility with existing price overrides. Add tests for zero/missing cache fields, invalid counts, threshold boundaries and overridden prices. Specify handling of any additional billable cache fields reported by supported models.

5. **P1 — Cancellation is not defined for stalled streams or threaded callers.**  
   **Where:** Ticket lines 19–21, 35; existing caller `backend/assistant_chat.py:880`.  
   A `threading.Event` is appropriate, but checking only between chunks cannot promptly stop a blocked read. Cancelling an await of `asyncio.to_thread` does not itself stop the worker. Callback exceptions or an event-loop shutdown can also interrupt accounting unless cleanup is guaranteed.  
   **Change:** Define callback thread ownership, safe delivery to the event loop, bounded cancellation latency, worker cleanup and cancellation precedence. Require tests for pre-set cancellation, stalled reads, cancellation between providers and immediately before return, cancelled async callers, callback failures and close failures. Every started attempt must settle once; cancellation must neither trigger fallback nor trip the provider breaker.

6. **P1 — Valid JSON alone does not prove a complete tool call.**  
   **Where:** Ticket lines 20, 24, 31, 34.  
   A stream can end after syntactically valid arguments but before a legitimate completion marker. Calls can also have missing IDs/names, conflicting indices or non-object arguments. The existing return contract uses **JSON strings** for `arguments`; “parsed” leaves the new return type ambiguous.  
   **Change:** Require provider completion evidence, complete identities and object-valued arguments before returning calls, while preserving the existing string representation. Test interleaved calls, fragmented names/arguments, premature EOF after valid JSON, missing metadata, arrays/scalars and a later failure after one call’s fragments finish. No calls from a failed attempt may escape.

7. **P1 — The required tests do not establish the promised failure parity.**  
   **Where:** Ticket lines 23 and 43; `ai_chat.py:475–518`.  
   Merely naming `Rejected`, `Truncated` and settlement does not specify their expected outcomes. Existing `turn` skips unavailable providers, does not trip on `Rejected` or `Truncated`, returns text-only truncation, and preserves unrecorded spend after ledger failure.  
   **Change:** Add an outcome matrix and assertions for each path: billing, estimated flag, breaker state, fallback, reservation release and terminal result. Include all providers exhausted, missing keys, budget refusal before a call, ledger failure, concurrent admissions and exactly-once recording with the SDK profit hook installed. A failure after streaming begins must not become an unbilled request rejection.

8. **P1 — Anthropic caching conflicts with unchanged tests and can break shared JSON callers.**  
   **Where:** Ticket lines 25, 27, 38–39; `ai_chat.py:389–408`; `backend/tests/test_ai_chat.py:136`.  
   The existing test requires a string `system` and tools without cache markers. The proposed block-level caching necessarily changes those assertions. `_anthropic(json_object=True)` also concatenates a string onto `system`; converting it to blocks without adapting this path breaks `ai_text` callers.  
   **Change:** Explicitly permit request-shape test updates while preserving behavioural guarantees. Specify a text system block and marker on the last translated tool, including empty system/tools and JSON-only requests. Test both sync/stream bodies, unchanged conversation content and no mutation of caller-owned inputs.

9. **P2 — The event contract differs from the design and contains contradictory criteria.**  
   **Where:** Ticket lines 20, 22, 32–33; design §5.4 and §11.  
   The design names `tool_call_complete` and `error`; the packet omits them and adds `attempt_failed`. Concatenating *all* emitted deltas cannot equal final content after a fallback. The §11 MSG-0/1 follow-ups lack a complete ownership allocation.  
   **Change:** Document the interface adjustment and MSG-1 mapping explicitly. Define event payloads, ordering, attempt identity, reset semantics and terminal behaviour. Restrict concatenation equality to the successful attempt. Assign durable cancellation, reconnect, cumulative authorisation and operation-vocabulary tests explicitly to MSG-1, with the router cancellation contract owned here.

10. **P2 — The task packet lacks required traceability.**  
    **Where:** Ticket lines 3–15; AGENTS.md §6 and North Star rule 2.  
    “Checked on f3fda20” is not file:line, test-name or audit evidence. The packet also names no North Star principle/pillar, and its design pointer incorrectly places cost controls in §5.2 rather than §5.4.  
    **Change:** Add concrete current-evidence references, explicitly state **P7 / Model router**, correct the design reference, and make the compatibility scope and non-goals explicit.

No files modified. `check.sh` was not run: this was a packet review, with no implementation to verify.
