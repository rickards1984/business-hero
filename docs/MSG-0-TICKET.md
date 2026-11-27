# MSG-0: streaming replies in the AI router (and prompt caching)

**ID** MSG-0 (design: `docs/MSG-1-DESIGN.md` §5.4, §5.2 cost controls, §11 MSG-0/1 follow-ups)
**Goal** A chat round can stream its reply word by word from any provider in the chain, with the same failover, costing and safety as today's `ai_chat.turn`, so MSG-1's messenger can show replies as they're written. Plus Anthropic prompt caching, the biggest single cost lever for chat.
**Dependencies** None. No migration, no endpoint change, no UI: MSG-1 is the first caller.
**Affected systems** Backend: `services/ai_chat.py` (adapters, `turn`), `services/ai_costs.py` (cached-token prices), tests.
**Security & data risk** **AMBER.** No data or money moves, but costing is the profit rule: a streamed or cached call that isn't costed correctly undercounts spend.
**Builder** Claude Code. **Reviewer** Codex.
**Branch** `ticket/MSG-0-streaming`. **Budget band** M. **Max repair cycles** 3.

## What exists today (checked on f3fda20)

- `ai_chat.turn(task, *, business_id, messages, tools, …)` makes **one round** on the first provider that answers (`ai_models.resolve(task)`), recording each attempt's cost (`_record`, provider usage or the `_worst` estimate marked estimated), optionally reserving deeper-thinking budget (`RESERVATIONS`, in memory). It **never runs a tool**: it returns `content`, `tool_calls` `[{id, name, arguments}]`, `truncated`, `provider`, `model`. So failing over within a round can't repeat a tool.
- Adapters: `_openai_compatible` (OpenAI SDK `chat.completions.create`, also xAI) and `_anthropic` (httpx POST to Messages API, `anthropic-version: 2023-06-01`, tools translated by `to_anthropic`). Neither streams. `Truncated` is raised when a reply with tool calls hits the output limit. `Rejected` (400/404/413/422) isn't billed and doesn't trip the breaker.
- `_tokens(usage)` reads `prompt_tokens/completion_tokens` or `input_tokens/output_tokens` only. **No prompt caching** anywhere (`cache_control` appears nowhere).

## What it does

1. **`ai_chat.turn_stream(task, *, business_id, messages, tools, on_event, cancel, …)`**: same signature and return value as `turn`, plus:
   - `on_event(event)`: called with typed events: `{"type": "text_delta", "text"}`, `{"type": "attempt_failed", "provider"}` (so the UI can discard partial text: "trying again"), `{"type": "usage", ...}`, `{"type": "done"}`. **No tool-call fragments are emitted**; tool calls are returned only complete, in the final reply, with arguments parsed and validated as JSON. A tool call with unparseable arguments is a `ProviderError` for that attempt.
   - `cancel`: a `threading.Event`. Checked between chunks; when set, the provider stream is closed, the attempt's cost recorded (usage if reported, else the worst-case estimate, marked estimated), and `turn_stream` raises `Cancelled`. No fallback after a cancel.
   - **Fallback:** if a provider fails mid-stream, its partial text is discarded (the `attempt_failed` event), its cost recorded as today, and the next provider starts the round afresh. Since a round never runs tools, nothing is repeated. (Continuing *across* rounds after a committed tool is MSG-1's durable transcript, §5.4.)
   - Breaker, `Rejected`, `Truncated`, `budget_business` reservation and settlement behave exactly as in `turn`.
2. **Adapters:** OpenAI/xAI with `stream=True` and `stream_options={"include_usage": True}`, assembling content and tool-call deltas by index; Anthropic with `"stream": true` over httpx streaming, assembling `content_block_delta` text and `input_json_delta` tool input, usage from `message_start`/`message_delta`.
3. **Prompt caching (Anthropic):** mark the system prompt and the tool definitions with `cache_control: {"type": "ephemeral"}` (the last tool and the system block), in both `turn` and `turn_stream`. OpenAI caches automatically; nothing to send.
4. **Costing cached tokens:** `_tokens` and `_pence` account for `cache_creation_input_tokens` and `cache_read_input_tokens` (Anthropic) and `prompt_tokens_details.cached_tokens` (OpenAI) at their published rates, added to `ai_costs` for each priced model. A provider that reports cached tokens without a known cache rate is costed at the full input rate (cautious side).
5. `turn` stays as it is for every current caller; `turn_stream` is new. Shared code is factored, not duplicated.

## Acceptance criteria

- [ ] `turn_stream` returns the same reply shape as `turn` for the same provider output (text-only, tool calls, both), for OpenAI, xAI and Anthropic (mocked streams).
- [ ] Text deltas concatenate to exactly the final content.
- [ ] A provider failing mid-stream: `attempt_failed` emitted, partial cost recorded, next provider answers, final content is only the second provider's.
- [ ] A tool call's arguments are never emitted partially; malformed arguments fail that attempt.
- [ ] Cancel mid-stream: stream closed, cost recorded, `Cancelled` raised, no further provider tried.
- [ ] Usage missing from a stream: cost recorded at the worst case, marked estimated (same as `turn`).
- [ ] With caching, the recorded pence for a reply with cache reads/writes matches a hand calculation from the published rates; with no cache fields, it's unchanged from today.
- [ ] Every existing `turn` test still passes unchanged.
- [ ] **Must not:** change any current caller's behaviour, change endpoints, run tools inside the router, or emit raw tool arguments to `on_event`.

## Required tests

`backend/tests/test_ai_chat_stream.py` (all providers mocked; no network): each acceptance criterion above, plus breaker tripping on a mid-stream outage, `Rejected` not billed, `Truncated` with tool calls, `budget_business` reservation settled once per attempt, and Anthropic `cache_control` placement in the request body.

## Verification

```bash
./check.sh full
.venv/bin/python -m pytest backend/tests/test_ai_chat_stream.py backend/tests/test_ai_chat*.py -v
```

## Likely files

`backend/services/ai_chat.py`, `backend/services/ai_costs.py`, `backend/tests/test_ai_chat_stream.py` (new).

## Completion evidence (filled in by the builder)

- `./check.sh full` output:
- Status: proposed
