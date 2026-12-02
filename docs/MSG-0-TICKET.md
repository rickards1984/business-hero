# MSG-0: streaming replies in the AI router (v4)

**ID** MSG-0 (design: `docs/MSG-1-DESIGN.md` §5.4, §11). v2 answered Codex packet review 1; v3 answered packet review 2; v4 answers packet review 3 (`audits/MSG-0-CODEX-PACKET-REVIEW-{1,2,3}.md`); §8 maps each finding.
**Goal** One chat round can stream its reply as it's written, from any provider in the chain, with exactly today's failover, costing and safety, so MSG-1's messenger can show replies word by word.
**North Star** **P7, the model router:** every model call goes through the one routing layer; streaming is added there, not beside it.
**Scope change from v1:** **prompt caching is moved to its own ticket, MSG-0b** (review 1 findings 1, 3, 4, 8 show it needs its own costing contract across `ai_router`, `ai_chat` and `ai_text`). MSG-0 doesn't touch cached-token accounting, request caching or `ai_text`.
**Dependencies** None. No migration, endpoint or UI: MSG-1 is the first caller.
**Affected systems** `backend/services/ai_chat.py` only (new streaming adapters and `turn_stream`), plus tests.
**Non-goals** Changing `turn` or any current caller; caching; `ai_text`/`ai_router.json_chat`; durable turns, reconnect, cumulative authorisation and the operation vocabulary (all **MSG-1**).
**Security & data risk** **AMBER**: no data or money moves, but every attempt must be costed (the profit rule).
**Builder** Claude Code. **Reviewer** Codex. **Branch** `ticket/MSG-0-streaming`. **Budget band** M. **Max repair cycles** 3.

## 1 · Current evidence (origin/main f3fda20)

- `ai_chat.turn` (`ai_chat.py:465–518`): one round over `ai_models.resolve(task)`; skips providers that are down or have no key (`:476`); optional `budget_business` reservation via `RESERVATIONS.admit/settle` (`:478–483`, in memory, `_Reservations` `:167`); `Rejected` (400/404/413/422, `REJECTED_STATUSES` `:281`) is settled unbilled and doesn't trip the breaker (`:490–496`); any other `ProviderError` is recorded at reported usage or the `_worst` estimate (`:448`), settled, trips the breaker unless `Truncated` (`:497–507`); success recorded and settled (`:508–513`); all failed → `AllProvidersFailed` (`:518`). **It never runs a tool** (module docstring `:12–15`).
- Ledger: `_record` (`:246`) never raises; returns False when the ledger write fails, and settlement then keeps the spend as unrecorded (`outcome["recorded"]`).
- Adapters: `_openai_compatible` (`:309`, OpenAI SDK, also xAI) and `_anthropic` (`:404`, httpx POST); tool calls returned as `[{id, name, arguments: JSON string}]` (`_tool_calls_out` `:300`; Anthropic `:422`). `Truncated` when a reply with tool calls hits the limit (`:347`, `:426`); a text-only truncated reply is returned with `truncated=True`.
- Usage parsing: `_tokens` (`:436`) takes both counts or None; Anthropic usage via `ai_router._anthropic_usage` (`ai_router.py:223`).
- Caller: `assistant_chat.py:880–886` runs `turn` in `asyncio.to_thread`.

## 2 · The interface

```python
ai_chat.turn_stream(task, *, business_id, messages, tools=None, timeout=120.0, openai_client=None,
                    purpose=None, budget_business=None,
                    on_event: Callable[[dict], None], cancel: threading.Event) -> reply
```
Returns exactly what `turn` returns (`content`, `tool_calls` with `arguments` as a **JSON string**, `truncated`, `provider`, `model`). Raises what `turn` raises, plus `Cancelled`.

**Events** (all carry `attempt`, an integer starting at 1 per call):
- `{"type": "attempt_start", "attempt", "provider", "model"}`
- `{"type": "text_delta", "attempt", "text"}`
- `{"type": "attempt_failed", "attempt", "provider"}`: the consumer **discards that attempt's text** ("trying again").
- `{"type": "done", "attempt"}`: emitted once, just before return, for the successful attempt.

No tool-call fragments are ever emitted; complete calls are only in the returned reply. **Mapping to the design (§5.4):** the design's `tool_call_complete` and `error` are produced by MSG-1's turn loop (one `tool_call_complete` per returned call; `error` from the raised exception), not by the router. The text deltas of the successful attempt concatenate to exactly its returned `content`.

**The async interface callers use** (MSG-1's SSE endpoint):
```python
async def ai_chat.turn_stream_async(task, *, business_id, messages, tools=None, ..., cancel: asyncio.Event)
        -> AsyncIterator[dict]   # yields the events above; the last item is {"type": "reply", "reply": reply}
```
It creates the `threading.Event` for the worker, starts `turn_stream` with `asyncio.to_thread`, and delivers events through an `asyncio.Queue` fed by `loop.call_soon_threadsafe`. It **waits on three things at once**: the next queued event, the worker finishing, and `cancel` (or the consuming task itself being cancelled). When `cancel` is set, it sets the worker's event, stops yielding, and raises `Cancelled` to the consumer **within 1 second**; when the consuming task itself is cancelled, it does the same but lets that task's own `asyncio.CancelledError` through (asyncio's contract; code review 1), before headers, during a stalled read, or with a close that fails, because it never waits for the worker to do so. The worker keeps running in its thread until its own timeouts end it (§5); its `finally` settles the attempt exactly once; any events it still emits go to a queue nobody reads and are dropped. Worker exceptions after a successful cancel are logged, not raised.

**Threading:** `turn_stream` is synchronous and runs in a worker thread (as `turn` does today). `on_event` is called **in that worker thread**; an async consumer passes a callback that uses `loop.call_soon_threadsafe` to put events on an `asyncio.Queue` (a helper `ai_chat.queue_events(loop, queue)` is provided and tested). If `on_event` raises, it's logged and treated as a cancel.

## 3 · Streaming adapters

- **OpenAI / xAI:** `stream=True`, `stream_options={"include_usage": True}`; text from `delta.content`; tool calls assembled by `index` from `delta.tool_calls` (id, name and argument fragments); `finish_reason` from the last choice chunk; usage from the final chunk with empty `choices`.
- **Anthropic:** `"stream": true` over `httpx` streaming; `message_start` (input usage), `content_block_start` (text or tool_use with id and name), `content_block_delta` (`text_delta` / `input_json_delta`), `content_block_stop`, `message_delta` (`stop_reason`, cumulative output usage), `message_stop`.
- **Read timeout:** each chunk read is bounded (20 s without a chunk = a `ProviderError` for that attempt), so a stalled stream can't hang the worker.

### 3.1 When a tool call counts as complete

A reply's tool calls are returned only if **all** hold; otherwise the attempt is a `ProviderError` (and nothing from it escapes):
- the provider's terminal evidence arrived: OpenAI a `finish_reason` (`tool_calls`, `stop`, or `length` → `Truncated` if calls present); Anthropic `content_block_stop` for every tool block and `message_stop`;
- every call has a non-empty id and name, and no two calls share an index or id;
- its arguments parse as a JSON **object** (not an array or scalar), and are returned re-serialised as a JSON string.

### 3.2 Final vs provisional usage

- Usage is **final** only if the stream reached its terminal event with usage: OpenAI the usage chunk (after `finish_reason`); Anthropic `message_delta` usage followed by `message_stop` (input from `message_start`, output from the last cumulative `message_delta`, never summed).
- Anything else (cancel, failure, timeout, EOF before the terminal event, usage chunk missing) is **provisional**: the attempt is recorded at the `_worst` estimate, **marked estimated**, never at the partial counts.

## 4 · Outcome matrix (each row a test, asserting billing, estimated flag, breaker, fallback, reservation, result)

| Case | Recorded | Estimated | Breaker | Next provider | Reservation | Result |
|---|---|---|---|---|---|---|
| Provider down or no key | — | — | — | yes | none taken | — |
| Budget refused before the call | — | — | — | no | refused | `BudgetRefused` |
| `Rejected` **before the first chunk** | no | — | no | yes | released | — |
| Error status or exception **after streaming began** | yes, worst | yes | yes | yes | settled once | `attempt_failed` |
| Stalled read (timeout) | yes, worst | yes | yes | yes | settled once | `attempt_failed` |
| Tool call incomplete or malformed (§3.1) | yes, final usage if final else worst | per §3.2 | yes | yes | settled once | `attempt_failed` |
| `Truncated` with tool calls | yes | per §3.2 | **no** | yes | settled once | `attempt_failed` |
| Text-only truncated | yes: final usage if complete, else worst | no / yes (§3.2) | no | no | settled once | reply, `truncated=True` (kept, no fallback) |
| Success | yes: final usage if complete, else worst | no / yes (§3.2) | no | no | settled once | reply (kept, no fallback) |
| Cancel at any point (incl. before the first chunk, between providers, just before return) | yes if a request was sent, worst | yes | **no** | **no** | settled once | `Cancelled` |
| Ledger write fails | false | — | as row | as row | settled with `recorded=False` | as row |
| All providers fail | each as above | | | — | each settled | `AllProvidersFailed` |

A failure after streaming began is **never** treated as a `Rejected` (unbilled) refusal. Each attempt that sent a request is recorded exactly once, also with the SDK profit hook installed (`profit_guard.accounted()` as today).

## 5 · Cancellation

- `cancel` is a `threading.Event`. Precedence: once set, nothing else happens except recording and settlement.
- **The commit point** (code review 1, finding 1) is the ledger write of a successful reply. A cancel seen before it (including during `attempt_start` or `done`) is `Cancelled`, billed at the worst if a request went; a cancel arriving during or after that write doesn't undo the completed reply, which is returned, billed at its final usage. Through `turn_stream_async` the same holds: a cancel that finds a reply past its commit point waits up to `COMMIT_WAIT` (0.5 s, inside the 1 s bound) for that write and yields the reply; otherwise `Cancelled` (code review 2). A failure being recorded when a cancel arrives never trips the breaker.
- **The guarantee is about the caller, not the socket.** Within 1 second of `cancel` being set, the caller is released: `queue_events` stops delivering events and the awaiting coroutine gets `Cancelled`. That holds whether the attempt is connecting, sending, waiting for headers or blocked in a read.
- **The worker stops as soon as the transport lets it:** a watcher closes the stream or response when one exists (OpenAI stream `.close()`, httpx response `.close()`); if there is none yet (connecting, waiting for headers) or closing fails or doesn't unblock the read, the worker ends at the latest when the attempt's own timeouts expire (connect 10 s, each read 20 s). It then makes no further request, emits no further events (they're dropped), and **never** falls back to another provider.
- Recording and settlement are in `finally` blocks, so every attempt that sent a request settles exactly once, however the worker ends; close failures are logged.
- Tests, **through `turn_stream_async`** (no test-only cancel path): cancel before headers (consumer gets `Cancelled` ≤ 1 s, worker ends by the timeout, settled once); cancel during a stalled read with a `.close()` that raises and one that doesn't unblock; consumer task cancelled instead of the event; at each test's end the watcher and worker threads have ended and no event was delivered after `Cancelled`.

## 6 · Acceptance criteria

- [ ] For OpenAI, xAI and Anthropic (mocked streams), `turn_stream` returns the same reply as `turn` would for the same provider output: text-only, tool calls (one, several, interleaved by index, fragmented names and arguments), both.
- [ ] The successful attempt's text deltas concatenate to its content; a failed attempt's deltas are followed by `attempt_failed`.
- [ ] Every row of §4 holds.
- [ ] §3.1: premature EOF after syntactically valid arguments, missing id or name, duplicate index, array/scalar arguments, and a failure after one call's fragments finished all fail the attempt with no call returned.
- [ ] §3.2: cancel after `message_start`, failure after an intermediate `message_delta`, cumulative updates not double-counted, OpenAI's empty-choices usage chunk read, interruption before it → worst estimate.
- [ ] §2/§5 through `turn_stream_async`: `Cancelled` within 1 s before headers and on a stalled stream (close raising, close ineffective); consumer-task cancellation; no events after `Cancelled`; callback exception → cancel; settled once in every case.
- [ ] `turn`, its callers and all existing tests are unchanged (`git diff` shows no change to `turn`'s body beyond shared helpers extracted with identical behaviour).

## 7 · Required tests

`backend/tests/test_ai_chat_stream.py`, every acceptance criterion, all providers mocked, no network. Shared helpers extracted from `turn` must keep `backend/tests/test_ai_chat.py` passing **unchanged**.

## Verification

```bash
./check.sh full
.venv/bin/python -m pytest backend/tests/test_ai_chat_stream.py backend/tests/test_ai_chat.py -v
```

## 8 · Codex packet review 1: where each finding is answered

| Finding | Answer |
|---|---|
| 1 Cache usage discarded upstream | Caching moved to **MSG-0b**, which will cover `ai_router`, `ai_chat` and `ai_text` together |
| 2 Partial usage | §3.2 final vs provisional; provisional → worst estimate; tests |
| 3 Cache-write premium | MSG-0b |
| 4 Cache arithmetic per provider | MSG-0b |
| 5 Cancellation and threads | §2 threading, §5 watcher, 1 s bound, `finally` settlement, async helper; no fallback, no breaker trip |
| 6 Complete tool calls | §3.1 terminal evidence, identities, object arguments, JSON-string return |
| 7 Failure parity | §4 outcome matrix, one test per row |
| 8 Caching vs existing tests and JSON callers | MSG-0b; MSG-0 leaves request bodies and `test_ai_chat.py` unchanged |
| 9 Event contract | §2: attempt ids, `attempt_start`/`attempt_failed`/`done`, mapping to the design's `tool_call_complete`/`error` in MSG-1, concatenation only for the successful attempt; non-goals assign durable work to MSG-1 |
| 10 Traceability | §1 file:line evidence; P7; design §5.4 |

### Codex packet review 2

| Finding | Answer |
|---|---|
| 1 Cancel before a stream exists | §5: the 1-second bound is the caller's release; the worker ends by the attempt's timeouts at worst, never falls back, settles once; tests for before-headers and failing/ineffective close |
| 2 Missing usage on a completed reply | §4: success and text-only truncation bill final usage if complete, else worst (estimated), and keep the reply |

### Codex packet review 3

| Finding | Answer |
|---|---|
| 1 No interface behind the caller guarantee | §2: `turn_stream_async` races events, worker completion and cancel; releases the consumer within 1 s without waiting for the worker; tests through it |

## Completion evidence (filled in by the builder)

- `./check.sh full` output: green (`5 passed 0 failed 1 skipped` stages; backend suite included). `pytest test_ai_chat_stream.py test_ai_chat.py`: 128 passed, three consecutive runs.
- Built by Claude; `turn` is pinned by a source hash taken from origin/main (`test_turn_is_unchanged`).
- Code review 1 (`audits/MSG-0-CODEX-CODE-REVIEW-1.md`): all 8 findings fixed; §2 and §5 amended for the consumer-task cancellation and the commit point. 147 passed (stream + chat suites), three consecutive runs; mutation checks (no `accounted()`, usage before finish, no `finally` recording) each fail a test.
- Deviation for review (now in §2): a cancelled consuming *task* gets its own `asyncio.CancelledError` (not `Cancelled`), so asyncio cancellation semantics hold; the worker is still stopped and settled once.
- Status: packet approved (Codex packet review 4). **Code: 3 repair cycles used; escalated to Mike.** Code review 3 found one P2 (a reply and a cancel completing together dropped the reply). It is fixed in the last commit, with a regression test that fails without the fix, but it hasn't been re-reviewed: that needs Mike's OK for a fourth review.
