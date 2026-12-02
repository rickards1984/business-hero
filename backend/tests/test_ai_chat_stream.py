"""MSG-0: streaming replies in the AI router (docs/MSG-0-TICKET.md).

Every provider is mocked; nothing reaches the network. Each §4 outcome-matrix
row is a test that asserts billing, the estimated flag, the breaker, fallback,
the reservation and the result. Cancellation is tested through
`turn_stream_async`, the interface MSG-1 will use (§5).
"""
import asyncio
import json
import threading
import time
from types import SimpleNamespace

import httpx
import pytest

TOOLS = [{"type": "function", "function": {"name": "get_invoices", "description": "List invoices",
                                           "parameters": {"type": "object", "properties": {"status": {"type": "string"}}}}}]
HI = [{"role": "user", "content": "hi"}]
WORST = None        # filled per test from ai_chat._worst


@pytest.fixture
def chat(monkeypatch):
    from services import ai_chat, ai_models, ai_router
    ai_router.reset_breakers()
    for key in ("OPENAI_API_KEY", "ANTHROPIC_API_KEY", "XAI_API_KEY"):
        monkeypatch.setenv(key, "test-key")
    recorded = []
    monkeypatch.setattr(ai_chat, "_record", lambda business_id, **kw: recorded.append(kw) or True)
    monkeypatch.setattr(ai_models, "_choices", lambda: {"chat": [("openai", "gpt-5")],
                                                       "chat_complex": [("openai", "gpt-5")]})
    monkeypatch.setattr(ai_chat, "READ_TIMEOUT", 0.6)       # the fakes honour these, so stalls end quickly
    monkeypatch.setattr(ai_chat, "CONNECT_TIMEOUT", 0.6)
    monkeypatch.setattr(ai_chat, "_http", NoNetwork())                # a test that forgets a fake fails loudly
    yield SimpleNamespace(m=ai_chat, recorded=recorded, models=ai_models, router=ai_router)
    ai_router.reset_breakers()


def choose(chat, monkeypatch, pairs, task="chat"):
    monkeypatch.setattr(chat.models, "_choices", lambda: {"chat": list(pairs), "chat_complex": list(pairs)})


def worst(chat, provider, model, messages=HI, tools=None):
    return chat.m._worst(provider, model, messages, tools)


# ---------------------------------------------------------------- fakes ---

class NoNetwork:
    def post(self, *a, **k):
        raise AssertionError("a test reached the network")

    stream = post


class Stall:
    """A read that blocks: it ends when the stream is closed (if `unblocks`),
    else when the read timeout passes, as the transport would."""


class FakeStream:
    def __init__(self, items, *, close_raises=False, close_unblocks=True):
        self.items, self.close_raises, self.close_unblocks = list(items), close_raises, close_unblocks
        self.closed = threading.Event()
        self.close_calls = 0

    def __iter__(self):
        from services import ai_chat
        for item in self.items:
            if isinstance(item, Stall):
                if self.closed.wait(ai_chat.READ_TIMEOUT) and self.close_unblocks:
                    raise httpx.ReadError("closed")
                raise httpx.ReadTimeout("no chunk")
            if isinstance(item, BaseException):
                raise item
            if self.closed.is_set():
                raise httpx.ReadError("closed")
            yield item

    def close(self):
        self.close_calls += 1
        if self.close_raises:
            raise RuntimeError("close failed")
        if self.close_unblocks:
            self.closed.set()


class FakeOpenAI:
    """A client factory whose create(stream=True) follows a script: a
    FakeStream, an exception, or Stall() (blocks before headers)."""
    def __init__(self, script):
        self.calls, self.script, self.streams = [], list(script), []

    def __call__(self, *a, **k):
        self.base_url, self.timeout = k.get("base_url"), k.get("timeout")
        return self

    @property
    def chat(self):
        return SimpleNamespace(completions=SimpleNamespace(create=self._create))

    def _create(self, **kw):
        from services import ai_chat
        self.calls.append(kw)
        step = self.script.pop(0)
        if isinstance(step, Stall):
            time.sleep(ai_chat.CONNECT_TIMEOUT)
            raise httpx.ConnectTimeout("connect")
        if isinstance(step, Exception):
            raise step
        self.streams.append(step)
        return step


class StatusError(Exception):
    def __init__(self, code):
        super().__init__(f"HTTP {code}")
        self.status_code = code


def ch(content=None, calls=None, finish=None):
    """One OpenAI chunk. `calls`: [(index, id, name, arguments)] fragments."""
    tool_calls = [SimpleNamespace(index=i, id=cid, function=SimpleNamespace(name=name, arguments=args))
                  for i, cid, name, args in (calls or [])] or None
    return SimpleNamespace(choices=[SimpleNamespace(delta=SimpleNamespace(content=content, tool_calls=tool_calls),
                                                    finish_reason=finish)], usage=None)


def usage_chunk(i=100, o=20):
    return SimpleNamespace(choices=[], usage=SimpleNamespace(prompt_tokens=i, completion_tokens=o))


def oa_stream(*chunks, **kw):
    return FakeStream(list(chunks), **kw)


def oa_text(*pieces, finish="stop", tokens=(100, 20)):
    return oa_stream(*[ch(p) for p in pieces], ch(finish=finish), usage_chunk(*tokens))


class FakeResponse(FakeStream):
    def __init__(self, status, events, **kw):
        lines = []
        for e in events:
            if isinstance(e, (Stall, Exception)):
                lines.append(e)
            else:
                lines += [f"event: {e['type']}", "data: " + json.dumps(e), ""]
        super().__init__(lines, **kw)
        self.status_code = status

    def iter_lines(self):
        return iter(self)


class FakeHttp:
    def __init__(self, script):
        self.sent, self.script, self.responses = [], list(script), []

    def stream(self, url, *, json=None, headers=None, timeout=None):
        from services import ai_chat
        self.sent.append(json)
        step = self.script.pop(0)
        if isinstance(step, Stall):
            time.sleep(ai_chat.CONNECT_TIMEOUT)
            raise httpx.ConnectTimeout("connect")
        if isinstance(step, Exception):
            raise step
        self.responses.append(step)
        return step


def a_events(*body, input_tokens=300, output_tokens=40, stop_reason="end_turn", final=True):
    """An Anthropic event stream around `body` (content block events)."""
    events = [{"type": "message_start", "message": {"usage": {"input_tokens": input_tokens, "output_tokens": 1}}}]
    events += list(body)
    if final:
        events += [{"type": "message_delta", "delta": {"stop_reason": stop_reason},
                    "usage": {"output_tokens": output_tokens}}, {"type": "message_stop"}]
    return events


def a_text(index, *pieces):
    return [{"type": "content_block_start", "index": index, "content_block": {"type": "text", "text": ""}}] + \
        [{"type": "content_block_delta", "index": index, "delta": {"type": "text_delta", "text": p}} for p in pieces] + \
        [{"type": "content_block_stop", "index": index}]


def a_tool(index, tid, name, *fragments, stop=True):
    out = [{"type": "content_block_start", "index": index,
            "content_block": {"type": "tool_use", "id": tid, "name": name, "input": {}}}]
    out += [{"type": "content_block_delta", "index": index, "delta": {"type": "input_json_delta", "partial_json": f}}
            for f in fragments]
    return out + ([{"type": "content_block_stop", "index": index}] if stop else [])


def run(chat, task="chat", *, cancel=None, messages=HI, **kw):
    events = []
    cancel = cancel or threading.Event()
    reply = chat.m.turn_stream(task, business_id="b1", messages=messages, on_event=events.append, cancel=cancel, **kw)
    return reply, events


def texts(events, attempt=None):
    return "".join(e["text"] for e in events if e["type"] == "text_delta" and (attempt is None or e["attempt"] == attempt))


def kinds(events):
    return [e["type"] for e in events if e["type"] != "text_delta"]


@pytest.fixture
def held(chat, monkeypatch):
    """The reservation ledger, observed: every admit and settle."""
    log = SimpleNamespace(admits=[], settles=[])
    monkeypatch.setattr(chat.m.RESERVATIONS, "admit", lambda b, w: log.admits.append(w) or None)
    monkeypatch.setattr(chat.m.RESERVATIONS, "settle",
                        lambda b, w, *, recorded, pence=0.0: log.settles.append((w, recorded, pence)))
    return log


def threads_named(name="ai-stream-watch"):
    return [t for t in threading.enumerate() if t.name == name and t.is_alive()]


# ------------------------------------------------------ parity with turn ---

def _turn_reply(chat, monkeypatch, provider, sync_reply):
    """What `turn` returns for the same provider output."""
    from tests.test_ai_chat import FakeAnthropic, FakeOpenAI as SyncOpenAI
    if provider == "anthropic":
        monkeypatch.setattr(chat.m, "_http", FakeAnthropic([(200, sync_reply)]))
        return chat.m.turn("chat", business_id="b1", messages=HI, tools=TOOLS)
    return chat.m.turn("chat", business_id="b1", messages=HI, tools=TOOLS, openai_client=SyncOpenAI([sync_reply]))


def shape(reply):
    return (reply.content, reply.tool_calls, reply.truncated, reply.provider, reply.model)


@pytest.mark.parametrize("provider,model", [("openai", "gpt-5"), ("xai", "grok-4.7")])
def test_openai_compatible_text_matches_turn(chat, monkeypatch, provider, model):
    from tests.test_ai_chat import oa_reply
    choose(chat, monkeypatch, [(provider, model)])
    expected = _turn_reply(chat, monkeypatch, provider, oa_reply("Hello there"))
    fake = FakeOpenAI([oa_text("Hel", "lo", " there")])
    reply, events = run(chat, tools=TOOLS, openai_client=fake)
    assert shape(reply) == shape(expected)
    assert texts(events) == reply.content
    assert kinds(events) == ["attempt_start", "done"] and events[0]["provider"] == provider
    sent = fake.calls[0]
    assert sent["stream"] is True and sent["stream_options"] == {"include_usage": True}
    assert chat.recorded[-1] == chat.recorded[0]                       # the same ledger row as turn


def test_openai_tool_calls_fragmented_and_interleaved_match_turn(chat, monkeypatch):
    from tests.test_ai_chat import oa_reply
    expected = _turn_reply(chat, monkeypatch, "openai", oa_reply("Looking.", tool_calls=[
        {"id": "call_1", "name": "get_invoices", "args": {"status": "overdue"}},
        {"id": "call_2", "name": "get_invoices", "args": {}}]))
    fake = FakeOpenAI([oa_stream(
        ch("Look"), ch(calls=[(0, "call_1", "get_", '{"sta')]),
        ch(calls=[(1, "call_2", "get_invoices", "{")]), ch("ing."),
        ch(calls=[(0, None, "invoices", 'tus": "overdue"}')]), ch(calls=[(1, None, None, "}")]),
        ch(finish="tool_calls"), usage_chunk())])
    reply, events = run(chat, tools=TOOLS, openai_client=fake)
    assert shape(reply) == shape(expected)
    assert texts(events) == "Looking."
    assert not [e for e in events if "tool" in json.dumps(e)]          # no fragments are ever emitted


def test_anthropic_text_and_tool_calls_match_turn(chat, monkeypatch):
    choose(chat, monkeypatch, [("anthropic", "claude-opus-5-5")])
    expected = _turn_reply(chat, monkeypatch, "anthropic", {
        "content": [{"type": "text", "text": "Checking."},
                    {"type": "tool_use", "id": "toolu_1", "name": "get_invoices", "input": {"status": "overdue"}},
                    {"type": "tool_use", "id": "toolu_2", "name": "get_invoices", "input": {}}],
        "stop_reason": "tool_use", "usage": {"input_tokens": 300, "output_tokens": 40}})
    http = FakeHttp([FakeResponse(200, a_events(
        *a_text(0, "Check", "ing."), *a_tool(1, "toolu_1", "get_invoices", '{"status"', ': "overdue"}'),
        *a_tool(2, "toolu_2", "get_invoices"), stop_reason="tool_use"))])
    monkeypatch.setattr(chat.m, "_http", http)
    reply, events = run(chat, tools=TOOLS)
    assert shape(reply) == shape(expected)
    assert texts(events) == "Checking."
    assert http.sent[0]["stream"] is True
    assert chat.recorded[-1] == chat.recorded[0] == {"purpose": "chat", "provider": "anthropic",
                                                     "model": "claude-opus-5-5", "input_tokens": 300,
                                                     "output_tokens": 40, "estimated": False}


def test_anthropic_output_usage_is_the_last_cumulative_figure_never_summed(chat, monkeypatch):
    choose(chat, monkeypatch, [("anthropic", "claude-opus-5-5")])
    events = a_events(*a_text(0, "Hi"), final=False) + [
        {"type": "message_delta", "delta": {}, "usage": {"output_tokens": 10}},
        {"type": "message_delta", "delta": {"stop_reason": "end_turn"}, "usage": {"output_tokens": 25}},
        {"type": "message_stop"}]
    monkeypatch.setattr(chat.m, "_http", FakeHttp([FakeResponse(200, events)]))
    run(chat)
    assert (chat.recorded[0]["input_tokens"], chat.recorded[0]["output_tokens"]) == (300, 25)
    assert chat.recorded[0]["estimated"] is False


# --------------------------------------------------- the outcome matrix ---

def test_provider_down_or_without_a_key_is_skipped_and_reserves_nothing(chat, monkeypatch, held):
    choose(chat, monkeypatch, [("anthropic", "claude-opus-5-5"), ("xai", "grok-4.7"), ("openai", "gpt-5")])
    chat.router._trip("anthropic")
    monkeypatch.delenv("XAI_API_KEY")
    reply, events = run(chat, openai_client=FakeOpenAI([oa_text("ok")]), budget_business="b1")
    assert reply.provider == "openai" and len(held.admits) == 1 and len(held.settles) == 1
    assert [e["provider"] for e in events if e["type"] == "attempt_start"] == ["openai"]


def test_a_budget_refusal_happens_before_any_call(chat, monkeypatch):
    monkeypatch.setattr(chat.m.RESERVATIONS, "admit", lambda b, w: "budget")
    fake = FakeOpenAI([oa_text("never")])
    with pytest.raises(chat.m.BudgetRefused):
        run(chat, openai_client=fake, budget_business="b1")
    assert fake.calls == [] and chat.recorded == []


def test_rejected_before_the_first_chunk_is_unbilled_and_falls_over(chat, monkeypatch, held):
    choose(chat, monkeypatch, [("anthropic", "claude-opus-5-5"), ("openai", "gpt-5")])
    monkeypatch.setattr(chat.m, "_http", FakeHttp([FakeResponse(400, [])]))
    reply, events = run(chat, openai_client=FakeOpenAI([oa_text("ok")]), budget_business="b1")
    assert reply.provider == "openai"
    assert [r["provider"] for r in chat.recorded] == ["openai"]                      # Claude unbilled
    assert not chat.router._is_down("anthropic")
    assert kinds(events) == ["attempt_start", "attempt_failed", "attempt_start", "done"]
    assert held.settles[0] == (held.admits[0], True, 0.0) and len(held.settles) == 2


def test_an_openai_rejection_is_unbilled_too(chat, monkeypatch):
    choose(chat, monkeypatch, [("openai", "gpt-5"), ("xai", "grok-4.7")])
    reply, _ = run(chat, openai_client=FakeOpenAI([StatusError(422), oa_text("ok")]))
    assert reply.provider == "xai" and [r["provider"] for r in chat.recorded] == ["xai"]
    assert not chat.router._is_down("openai")


@pytest.mark.parametrize("failure", ["status_mid_stream", "error_event", "exception"])
def test_a_failure_after_streaming_began_is_billed_at_worst_and_falls_over(chat, monkeypatch, held, failure):
    choose(chat, monkeypatch, [("anthropic", "claude-opus-5-5"), ("openai", "gpt-5")])
    body = a_events(*a_text(0, "Part"), final=False)
    body.append({"type": "error", "error": {"type": "overloaded_error"}} if failure == "error_event"
                else StatusError(400) if failure == "status_mid_stream" else httpx.RemoteProtocolError("reset"))
    monkeypatch.setattr(chat.m, "_http", FakeHttp([FakeResponse(200, body)]))
    reply, events = run(chat, openai_client=FakeOpenAI([oa_text("From OpenAI")]), budget_business="b1")
    first = chat.recorded[0]
    assert (first["provider"], first["estimated"]) == ("anthropic", True)                 # never unbilled
    assert (first["input_tokens"], first["output_tokens"]) == worst(chat, "anthropic", "claude-opus-5-5")
    assert chat.router._is_down("anthropic")
    assert texts(events, 1) == "Part" and kinds(events) == ["attempt_start", "attempt_failed", "attempt_start", "done"]
    assert texts(events, 2) == reply.content == "From OpenAI"
    assert len(held.settles) == 2


def test_a_stalled_read_fails_the_attempt_at_the_read_timeout(chat, monkeypatch, held):
    choose(chat, monkeypatch, [("openai", "gpt-5"), ("xai", "grok-4.7")])
    fake = FakeOpenAI([oa_stream(ch("Hel"), Stall()), oa_text("ok")])
    started = time.monotonic()
    reply, events = run(chat, openai_client=fake, budget_business="b1")
    assert time.monotonic() - started < chat.m.READ_TIMEOUT + 1.0
    assert reply.provider == "xai" and chat.recorded[0]["estimated"] is True
    assert chat.router._is_down("openai") and len(held.settles) == 2
    assert kinds(events) == ["attempt_start", "attempt_failed", "attempt_start", "done"]
    assert fake.timeout.read == chat.m.READ_TIMEOUT and fake.timeout.connect == chat.m.CONNECT_TIMEOUT


@pytest.mark.parametrize("case", [
    "premature_eof_valid_json", "missing_id", "missing_name", "duplicate_index", "duplicate_id",
    "array_arguments", "scalar_arguments", "failure_after_one_call_finished"])
def test_an_incomplete_or_malformed_openai_tool_call_fails_the_attempt(chat, monkeypatch, held, case):
    choose(chat, monkeypatch, [("openai", "gpt-5"), ("xai", "grok-4.7")])
    chunks = {
        "premature_eof_valid_json": [ch(calls=[(0, "c1", "get_invoices", "{}")])],
        "missing_id": [ch(calls=[(0, None, "get_invoices", "{}")]), ch(finish="tool_calls"), usage_chunk()],
        "missing_name": [ch(calls=[(0, "c1", None, "{}")]), ch(finish="tool_calls"), usage_chunk()],
        "duplicate_index": [ch(calls=[(0, "c1", "get_invoices", "{}")]), ch(calls=[(0, "c2", "get_invoices", "{}")]),
                            ch(finish="tool_calls"), usage_chunk()],
        "duplicate_id": [ch(calls=[(0, "c1", "get_invoices", "{}")]), ch(calls=[(1, "c1", "get_invoices", "{}")]),
                         ch(finish="tool_calls"), usage_chunk()],
        "array_arguments": [ch(calls=[(0, "c1", "get_invoices", "[1]")]), ch(finish="tool_calls"), usage_chunk()],
        "scalar_arguments": [ch(calls=[(0, "c1", "get_invoices", "3")]), ch(finish="tool_calls"), usage_chunk()],
        "failure_after_one_call_finished": [ch(calls=[(0, "c1", "get_invoices", "{}")]),
                                            ch(calls=[(1, "c2", "get_invoices", "{")]), httpx.ReadError("reset")],
    }[case]
    reply, events = run(chat, tools=TOOLS, openai_client=FakeOpenAI([oa_stream(*chunks), oa_text("ok")]),
                        budget_business="b1")
    assert reply.provider == "xai" and reply.tool_calls == []                # nothing from the bad attempt
    assert len(held.admits) == len(held.settles) == 2 and held.settles[0][2] > 0
    assert kinds(events)[:2] == ["attempt_start", "attempt_failed"]
    assert chat.router._is_down("openai")
    complete = case in ("missing_id", "missing_name", "duplicate_index", "duplicate_id",
                        "array_arguments", "scalar_arguments")
    first = chat.recorded[0]
    if complete and case not in ("duplicate_index", "duplicate_id"):         # final usage arrived: billed at it
        assert (first["input_tokens"], first["output_tokens"], first["estimated"]) == (100, 20, False)
    else:
        assert first["estimated"] is True


@pytest.mark.parametrize("case", ["no_block_stop", "no_message_stop", "array_arguments", "duplicate_id"])
def test_an_incomplete_or_malformed_anthropic_tool_call_fails_the_attempt(chat, monkeypatch, held, case):
    choose(chat, monkeypatch, [("anthropic", "claude-opus-5-5"), ("openai", "gpt-5")])
    events = {"no_block_stop": a_events(*a_tool(0, "t1", "get_invoices", "{}", stop=False)),
              "no_message_stop": a_events(*a_tool(0, "t1", "get_invoices", "{}"), final=False),
              "array_arguments": a_events(*a_tool(0, "t1", "get_invoices", "[1, 2]")),
              "duplicate_id": a_events(*a_tool(0, "same", "get_invoices", "{}"),
                                       *a_tool(1, "same", "get_invoices", "{}"))}[case]
    monkeypatch.setattr(chat.m, "_http", FakeHttp([FakeResponse(200, events)]))
    reply, _ = run(chat, tools=TOOLS, openai_client=FakeOpenAI([oa_text("ok")]), budget_business="b1")
    assert reply.provider == "openai" and reply.tool_calls == []
    assert chat.recorded[0]["estimated"] is (case in ("no_message_stop", "duplicate_id"))
    assert len(held.settles) == 2 and held.settles[0][1] is True and held.settles[0][2] > 0
    assert chat.router._is_down("anthropic")


def test_a_tool_call_truncated_at_the_limit_falls_over_without_tripping(chat, monkeypatch, held):
    choose(chat, monkeypatch, [("openai", "gpt-5"), ("xai", "grok-4.7")])
    cut = oa_stream(ch(calls=[(0, "c1", "get_invoices", '{"status": "ov"}')]), ch(finish="length"), usage_chunk(50, 8))
    reply, events = run(chat, tools=TOOLS, openai_client=FakeOpenAI([cut, oa_text("ok")]), budget_business="b1")
    assert reply.provider == "xai" and not chat.router._is_down("openai")
    assert (chat.recorded[0]["input_tokens"], chat.recorded[0]["estimated"]) == (50, False)
    assert kinds(events) == ["attempt_start", "attempt_failed", "attempt_start", "done"] and len(held.settles) == 2


@pytest.mark.parametrize("usage_arrives", [True, False])
def test_text_only_truncation_keeps_the_reply_without_fallback(chat, monkeypatch, held, usage_arrives):
    choose(chat, monkeypatch, [("openai", "gpt-5"), ("xai", "grok-4.7")])
    chunks = [ch("Half an ans"), ch(finish="length")] + ([usage_chunk(70, 9)] if usage_arrives else [])
    fake = FakeOpenAI([oa_stream(*chunks)])
    reply, events = run(chat, openai_client=fake, budget_business="b1")
    assert (reply.content, reply.truncated, reply.provider) == ("Half an ans", True, "openai")
    assert len(held.settles) == 1 and kinds(events) == ["attempt_start", "done"]
    assert len(fake.calls) == 1 and not chat.router._is_down("openai")
    assert chat.recorded[0]["estimated"] is (not usage_arrives)
    if not usage_arrives:
        assert (chat.recorded[0]["input_tokens"], chat.recorded[0]["output_tokens"]) == worst(chat, "openai", "gpt-5")


@pytest.mark.parametrize("provider", ["openai", "anthropic"])
def test_success_without_final_usage_keeps_the_reply_billed_at_worst(chat, monkeypatch, provider):
    if provider == "anthropic":
        choose(chat, monkeypatch, [("anthropic", "claude-opus-5-5")])
        body = a_events(*a_text(0, "Done"), final=False) + [
            {"type": "message_delta", "delta": {"stop_reason": "end_turn"}}, {"type": "message_stop"}]  # no usage
        monkeypatch.setattr(chat.m, "_http", FakeHttp([FakeResponse(200, body)]))
        reply, _ = run(chat)
    else:
        reply, _ = run(chat, openai_client=FakeOpenAI([oa_stream(ch("Done"), ch(finish="stop"))]))   # no usage chunk
    assert reply.content == "Done" and chat.recorded[0]["estimated"] is True
    assert (chat.recorded[0]["input_tokens"], chat.recorded[0]["output_tokens"]) == \
        worst(chat, provider, reply.model)


def test_openai_usage_before_finish_is_not_final(chat):
    """§3.2: usage is final only after finish_reason; an EOF before it is a failure."""
    stream = oa_stream(ch("x"), usage_chunk(5, 5))
    with pytest.raises(chat.router.AllProvidersFailed):
        run(chat, openai_client=FakeOpenAI([stream]))
    assert chat.recorded[0]["estimated"] is True


def test_openai_usage_before_a_later_finish_does_not_become_final(chat):
    reply, _ = run(chat, openai_client=FakeOpenAI([oa_stream(ch("x"), usage_chunk(5, 5), ch(finish="stop"))]))
    assert reply.content == "x"
    assert chat.recorded[0]["estimated"] is True and chat.recorded[0]["input_tokens"] != 5


@pytest.mark.parametrize("arguments", [None, "  "])
def test_an_openai_tool_call_without_arguments_fails_the_attempt(chat, monkeypatch, arguments):
    choose(chat, monkeypatch, [("openai", "gpt-5"), ("xai", "grok-4.7")])
    bad = oa_stream(ch(calls=[(0, "c1", "get_invoices", arguments)]), ch(finish="tool_calls"), usage_chunk())
    reply, _ = run(chat, tools=TOOLS, openai_client=FakeOpenAI([bad, oa_text("ok")]))
    assert reply.provider == "xai" and reply.tool_calls == []


@pytest.mark.parametrize("fragments", [(), ("",)])
def test_an_anthropic_tool_with_its_own_empty_object_and_no_input_is_complete(chat, monkeypatch, fragments):
    choose(chat, monkeypatch, [("anthropic", "claude-opus-5-5")])
    monkeypatch.setattr(chat.m, "_http", FakeHttp([FakeResponse(200, a_events(
        *a_tool(0, "t1", "get_invoices", *fragments), stop_reason="tool_use"))]))
    reply, _ = run(chat, tools=TOOLS)
    assert reply.tool_calls == [{"id": "t1", "name": "get_invoices", "arguments": "{}"}]


@pytest.mark.parametrize("provider", ["openai", "anthropic"])
def test_a_tool_call_cut_off_mid_json_is_truncated_not_an_outage(chat, monkeypatch, held, provider):
    if provider == "openai":
        choose(chat, monkeypatch, [("openai", "gpt-5"), ("xai", "grok-4.7")])
        cut = oa_stream(ch(calls=[(0, "c1", "get_invoices", '{"status": "ov')]), ch(finish="length"), usage_chunk())
        reply, _ = run(chat, tools=TOOLS, openai_client=FakeOpenAI([cut, oa_text("ok")]), budget_business="b1")
        assert reply.provider == "xai"
    else:
        choose(chat, monkeypatch, [("anthropic", "claude-opus-5-5"), ("openai", "gpt-5")])
        monkeypatch.setattr(chat.m, "_http", FakeHttp([FakeResponse(200, a_events(
            *a_tool(0, "t1", "get_invoices", '{"status": "ov', stop=False), stop_reason="max_tokens"))]))
        reply, _ = run(chat, tools=TOOLS, openai_client=FakeOpenAI([oa_text("ok")]), budget_business="b1")
        assert reply.provider == "openai"
    assert not chat.router._is_down(provider) and chat.recorded[0]["estimated"] is False
    assert len(held.settles) == 2


def test_a_failed_ledger_write_still_settles_as_unrecorded(chat, monkeypatch, held):
    monkeypatch.setattr(chat.m, "_record", lambda business_id, **kw: False)
    reply, _ = run(chat, openai_client=FakeOpenAI([oa_text("ok")]), budget_business="b1")
    assert reply.content == "ok"
    (w, recorded, pence), = held.settles
    assert recorded is False and pence > 0


def test_when_every_provider_fails_each_attempt_is_recorded_and_settled(chat, monkeypatch, held):
    choose(chat, monkeypatch, [("openai", "gpt-5"), ("xai", "grok-4.7")])
    with pytest.raises(chat.router.AllProvidersFailed) as err:
        run(chat, openai_client=FakeOpenAI([StatusError(500), oa_stream(ch("x"), httpx.ReadError("x"))]),
            budget_business="b1")
    assert "openai/gpt-5" in str(err.value) and "xai/grok-4.7" in str(err.value)
    assert [r["provider"] for r in chat.recorded] == ["openai", "xai"] and len(held.settles) == 2


def test_every_attempt_is_recorded_once_with_the_sdk_hook_installed(chat, monkeypatch):
    from services import profit_guard
    seen = []
    real = FakeOpenAI._create

    def create(self, **kw):
        seen.append(profit_guard._accounted.get())
        return real(self, **kw)
    monkeypatch.setattr(FakeOpenAI, "_create", create)
    run(chat, openai_client=FakeOpenAI([oa_text("ok")]))
    assert seen == [True] and len(chat.recorded) == 1


# ----------------------------------------------------------- cancellation ---

def consume(chat, *, cancel_after=None, cancel_task=False, on_first_text=False, timeout=5, **kw):
    """Runs turn_stream_async; returns (events, outcome, seconds from cancel to release)."""
    async def main():
        cancel = asyncio.Event()
        events = []
        released = {}

        async def reader():
            async for e in chat.m.turn_stream_async("chat", business_id="b1", messages=HI, cancel=cancel, **kw):
                events.append(e)
                if on_first_text and e["type"] == "text_delta":
                    released["t0"] = time.monotonic()
                    cancel.set()
        task = asyncio.ensure_future(reader())
        if cancel_after is not None:
            await asyncio.sleep(cancel_after)
            released["t0"] = time.monotonic()
            task.cancel() if cancel_task else cancel.set()
        try:
            await asyncio.wait_for(task, timeout)
            outcome = "reply"
        except chat.m.Cancelled:
            outcome = "Cancelled"
        except asyncio.CancelledError:
            outcome = "CancelledError"
        took = time.monotonic() - released["t0"] if "t0" in released else None
        return events, outcome, took
    return asyncio.run(main())          # asyncio.run waits for the worker thread before returning


def assert_settled_once_and_quiet(chat, held, events):
    assert len(held.settles) == 1
    assert not threads_named()                                        # watcher and worker have ended
    assert events[-1]["type"] != "reply"


def test_cancel_before_headers_releases_the_caller_within_a_second(chat, monkeypatch, held):
    monkeypatch.setattr(chat.m, "CONNECT_TIMEOUT", 1.5)
    choose(chat, monkeypatch, [("openai", "gpt-5"), ("xai", "grok-4.7")])
    fake = FakeOpenAI([Stall(), oa_text("never")])
    events, outcome, took = consume(chat, cancel_after=0.2, openai_client=fake, budget_business="b1")
    assert outcome == "Cancelled" and took < 1.0
    assert len(fake.calls) == 1                                       # never fell back
    assert chat.recorded[0]["estimated"] is True and not chat.router._is_down("openai")
    assert_settled_once_and_quiet(chat, held, events)


@pytest.mark.parametrize("close_raises,close_unblocks", [(False, True), (True, False), (False, False)])
def test_cancel_during_a_stalled_read(chat, monkeypatch, held, close_raises, close_unblocks):
    monkeypatch.setattr(chat.m, "READ_TIMEOUT", 1.5)
    choose(chat, monkeypatch, [("openai", "gpt-5"), ("xai", "grok-4.7")])
    stream = oa_stream(ch("Hel"), Stall(), close_raises=close_raises, close_unblocks=close_unblocks)
    fake = FakeOpenAI([stream, oa_text("never")])
    events, outcome, took = consume(chat, on_first_text=True, openai_client=fake, budget_business="b1")
    assert outcome == "Cancelled" and took < 1.0
    assert stream.close_calls == 1 and len(fake.calls) == 1
    assert [e["type"] for e in events] == ["attempt_start", "text_delta"]       # nothing after the cancel
    assert (chat.recorded[0]["estimated"], len(chat.recorded)) == (True, 1)
    assert not chat.router._is_down("openai")
    assert_settled_once_and_quiet(chat, held, events)


def test_cancelling_the_consumer_task_stops_the_worker(chat, monkeypatch, held):
    choose(chat, monkeypatch, [("openai", "gpt-5"), ("xai", "grok-4.7")])
    stream = oa_stream(ch("Hel"), Stall())
    fake = FakeOpenAI([stream, oa_text("never")])
    events, outcome, took = consume(chat, cancel_after=0.2, cancel_task=True, openai_client=fake, budget_business="b1")
    assert outcome == "CancelledError" and took < 1.0                 # the task's own cancellation goes through
    assert stream.close_calls == 1 and len(fake.calls) == 1
    assert_settled_once_and_quiet(chat, held, events)


def test_cancel_between_providers_sends_nothing_more(chat, monkeypatch, held):
    choose(chat, monkeypatch, [("openai", "gpt-5"), ("xai", "grok-4.7")])
    cancel = threading.Event()
    fake = FakeOpenAI([StatusError(500), oa_text("never")])

    def on_event(e):
        if e["type"] == "attempt_failed":
            cancel.set()
    with pytest.raises(chat.m.Cancelled):
        chat.m.turn_stream("chat", business_id="b1", messages=HI, on_event=on_event, cancel=cancel,
                           openai_client=fake, budget_business="b1")
    assert len(fake.calls) == 1 and len(chat.recorded) == 1 and len(held.settles) == 1


def test_a_cancel_at_done_is_a_cancel_billed_at_worst(chat, monkeypatch, held):
    cancel = threading.Event()

    def on_event(e):
        if e["type"] == "done":
            cancel.set()                                              # before the commit point
    with pytest.raises(chat.m.Cancelled):
        chat.m.turn_stream("chat", business_id="b1", messages=HI, on_event=on_event, cancel=cancel,
                           openai_client=FakeOpenAI([oa_text("done")]), budget_business="b1")
    (row,) = chat.recorded
    assert row["estimated"] is True and (row["input_tokens"], row["output_tokens"]) == worst(chat, "openai", "gpt-5")
    assert len(held.settles) == 1 and not chat.router._is_down("openai")


def test_a_cancel_during_the_ledger_write_keeps_the_completed_reply(chat, monkeypatch, held):
    """The ledger write is the commit point (turn_stream's docstring): the
    reply is complete and billed at its final usage, so it is returned."""
    cancel = threading.Event()
    real = chat.m._record

    def record(business_id, **kw):
        cancel.set()
        return real(business_id, **kw)
    monkeypatch.setattr(chat.m, "_record", record)
    reply = chat.m.turn_stream("chat", business_id="b1", messages=HI, on_event=lambda e: None, cancel=cancel,
                               openai_client=FakeOpenAI([oa_text("done")]), budget_business="b1")
    assert reply.content == "done"
    (row,) = chat.recorded
    assert (row["input_tokens"], row["output_tokens"], row["estimated"]) == (100, 20, False)
    assert len(held.settles) == 1


def test_a_cancel_at_attempt_start_sends_nothing(chat, monkeypatch, held):
    cancel = threading.Event()
    fake = FakeOpenAI([oa_text("never")])

    def on_event(e):
        if e["type"] == "attempt_start":
            raise RuntimeError("consumer gone")                       # treated as a cancel
    with pytest.raises(chat.m.Cancelled):
        chat.m.turn_stream("chat", business_id="b1", messages=HI, on_event=on_event, cancel=cancel,
                           openai_client=fake, budget_business="b1")
    assert fake.calls == [] and chat.recorded == []
    assert held.settles == [(held.admits[0], True, 0.0)]


class Boom(BaseException):
    pass


def test_an_exit_outside_exception_after_sending_is_still_recorded_once(chat, monkeypatch, held):
    fake = FakeOpenAI([oa_stream(ch("a"), Boom())])
    with pytest.raises(Boom):
        run(chat, openai_client=fake, budget_business="b1")
    (row,) = chat.recorded
    assert row["estimated"] is True and (row["input_tokens"], row["output_tokens"]) == worst(chat, "openai", "gpt-5")
    (w, recorded, pence), = held.settles
    assert recorded is True and pence > 0
    assert fake.streams[0].close_calls == 1


def test_a_cancel_before_anything_is_sent_bills_nothing(chat, monkeypatch, held):
    cancel = threading.Event()
    cancel.set()
    fake = FakeOpenAI([oa_text("never")])
    with pytest.raises(chat.m.Cancelled):
        chat.m.turn_stream("chat", business_id="b1", messages=HI, on_event=lambda e: None, cancel=cancel,
                           openai_client=fake, budget_business="b1")
    assert fake.calls == [] and chat.recorded == [] and held.settles == []


def test_a_failing_consumer_callback_cancels_the_round(chat, monkeypatch, held):
    fake = FakeOpenAI([oa_stream(ch("a"), ch("b"), Stall())])

    def on_event(e):
        if e["type"] == "text_delta":
            raise RuntimeError("socket gone")
    with pytest.raises(chat.m.Cancelled):
        chat.m.turn_stream("chat", business_id="b1", messages=HI, on_event=on_event, cancel=threading.Event(),
                           openai_client=fake, budget_business="b1")
    assert fake.streams[0].close_calls == 1 and chat.recorded[0]["estimated"] is True
    assert len(held.settles) == 1 and not chat.router._is_down("openai")


def test_the_async_interface_delivers_every_event_then_the_reply(chat):
    events, outcome, _ = consume(chat, openai_client=FakeOpenAI([oa_text("Hel", "lo")]))
    assert outcome == "reply"
    assert [e["type"] for e in events] == ["attempt_start", "text_delta", "text_delta", "done", "reply"]
    assert events[-1]["reply"].content == "Hello"


def test_the_async_interface_raises_the_round_s_own_error(chat):
    async def main():
        async for _ in chat.m.turn_stream_async("chat", business_id="b1", messages=HI, cancel=asyncio.Event(),
                                                openai_client=FakeOpenAI([StatusError(500)])):
            pass
    with pytest.raises(chat.router.AllProvidersFailed):
        asyncio.run(main())


def test_queue_events_drops_events_after_stop(chat):
    async def main():
        loop, queue, stop = asyncio.get_running_loop(), asyncio.Queue(), threading.Event()
        put = chat.m.queue_events(loop, queue, stop)
        t = threading.Thread(target=lambda: (put({"n": 1}), stop.set(), put({"n": 2})))
        t.start()
        t.join()
        await asyncio.sleep(0.05)
        return [queue.get_nowait() for _ in range(queue.qsize())]
    assert asyncio.run(main()) == [{"n": 1}]


# ------------------------------------- the real SDK and httpx objects ---
# Review 1, finding 7: the fakes above never exercise the installed OpenAI SDK's
# Stream or httpx's streamed response. These drive both through
# httpx.MockTransport, so nothing reaches the network.

class Body(httpx.SyncByteStream):
    def __init__(self, parts):
        self.parts, self.closed = list(parts), False

    def __iter__(self):
        for part in self.parts:
            if isinstance(part, BaseException):
                raise part
            yield part

    def close(self):
        self.closed = True


def sse(*objects, done=True):
    out = [("data: " + json.dumps(o) + "\n\n").encode() for o in objects]
    return out + ([b"data: [DONE]\n\n"] if done else [])


def oa_json_chunk(content=None, calls=None, finish=None):
    delta = {}
    if content is not None:
        delta["content"] = content
    if calls:
        delta["tool_calls"] = [{"index": i, **({"id": cid} if cid else {}), "type": "function",
                                "function": {**({"name": n} if n else {}), "arguments": a}} for i, cid, n, a in calls]
    return {"id": "c", "object": "chat.completion.chunk", "created": 0, "model": "gpt-5",
            "choices": [{"index": 0, "delta": delta, "finish_reason": finish}]}


def oa_json_usage(i=100, o=20):
    return {"id": "c", "object": "chat.completion.chunk", "created": 0, "model": "gpt-5", "choices": [],
            "usage": {"prompt_tokens": i, "completion_tokens": o, "total_tokens": i + o}}


def real_openai(body, seen=None):
    from openai import OpenAI

    def handler(request):
        if seen is not None:
            seen.append(json.loads(request.content))
        return httpx.Response(200, headers={"content-type": "text/event-stream"}, stream=body)

    def factory(**kw):
        return OpenAI(**kw, http_client=httpx.Client(transport=httpx.MockTransport(handler), timeout=kw["timeout"]))
    return factory


def test_the_installed_openai_sdk_streams_text_and_tool_calls(chat):
    body = Body(sse(oa_json_chunk("Lo"), oa_json_chunk("oking."),
                    oa_json_chunk(calls=[(0, "call_1", "get_invoices", '{"status": ')]),
                    oa_json_chunk(calls=[(0, None, None, '"overdue"}')]),
                    oa_json_chunk(finish="tool_calls"), oa_json_usage()))
    seen = []
    reply, events = run(chat, tools=TOOLS, openai_client=real_openai(body, seen))
    assert reply.content == "Looking." and texts(events) == "Looking."
    assert reply.tool_calls == [{"id": "call_1", "name": "get_invoices", "arguments": '{"status": "overdue"}'}]
    assert seen[0]["stream"] is True and seen[0]["stream_options"] == {"include_usage": True}
    assert chat.recorded[0]["estimated"] is False and body.closed


def test_the_installed_openai_sdk_stream_is_closed_on_an_early_exit(chat, monkeypatch):
    choose(chat, monkeypatch, [("openai", "gpt-5"), ("xai", "grok-4.7")])
    body = Body(sse(oa_json_chunk(calls=[(0, "c1", "get_invoices", "{}")]),
                    oa_json_chunk(calls=[(0, "c2", "get_invoices", "{}")]),      # a duplicate index: fails here
                    oa_json_chunk(finish="tool_calls"), oa_json_usage()))
    good = Body(sse(oa_json_chunk("ok"), oa_json_chunk(finish="stop"), oa_json_usage()))
    bodies = [body, good]
    from openai import OpenAI

    def factory(**kw):
        b = bodies.pop(0)
        return OpenAI(**kw, http_client=httpx.Client(transport=httpx.MockTransport(
            lambda r: httpx.Response(200, headers={"content-type": "text/event-stream"}, stream=b)), timeout=kw["timeout"]))
    reply, _ = run(chat, tools=TOOLS, openai_client=factory)
    assert reply.provider == "xai" and body.closed and good.closed


def test_with_the_sdk_profit_hook_installed_a_stream_is_recorded_once(chat, monkeypatch):
    from openai.resources.chat import completions
    from services import profit_guard
    monkeypatch.setattr(completions.Completions, "create", completions.Completions.create)   # restored afterwards
    from services import ai_costs
    hook = []
    monkeypatch.setattr(ai_costs, "record", lambda *a, **k: hook.append(k))          # the hook's own ledger write
    monkeypatch.setattr(profit_guard, "_engine", lambda: (_ for _ in ()).throw(AssertionError("hook reached the DB")))
    profit_guard.install_openai_hook()
    assert getattr(completions.Completions.create, "_profit_wrapped", False)
    body = Body(sse(oa_json_chunk("Hi"), oa_json_chunk(finish="stop"), oa_json_usage()))
    run(chat, openai_client=real_openai(body))
    assert hook == [] and len(chat.recorded) == 1


def real_anthropic(monkeypatch, chat, *bodies):
    queue = list(bodies)

    def handler(request):
        status, body = queue.pop(0)
        return httpx.Response(status, headers={"content-type": "text/event-stream"}, stream=body)
    monkeypatch.setattr(chat.m, "_TRANSPORT", httpx.MockTransport(handler))
    monkeypatch.setattr(chat.m, "_http", chat.m._Http())


def test_the_real_httpx_stream_reads_anthropic_events_and_closes(chat, monkeypatch):
    choose(chat, monkeypatch, [("anthropic", "claude-opus-5-5")])
    body = Body(sse(*a_events(*a_text(0, "Hel", "lo")), done=False))
    real_anthropic(monkeypatch, chat, (200, body))
    reply, events = run(chat)
    assert reply.content == "Hello" and texts(events) == "Hello" and body.closed
    assert (chat.recorded[0]["input_tokens"], chat.recorded[0]["output_tokens"]) == (300, 40)


def test_the_real_httpx_stream_is_closed_on_a_refusal_and_on_a_failure(chat, monkeypatch):
    choose(chat, monkeypatch, [("anthropic", "claude-opus-5-5"), ("openai", "gpt-5")])
    refused = Body([b'{"error": "bad"}'])
    real_anthropic(monkeypatch, chat, (400, refused))
    run(chat, openai_client=FakeOpenAI([oa_text("ok")]))
    assert refused.closed and not chat.router._is_down("anthropic")
    failing = Body(sse(*a_events(*a_text(0, "Part"), final=False), done=False) + [httpx.ReadError("reset")])
    real_anthropic(monkeypatch, chat, (200, failing))
    run(chat, openai_client=FakeOpenAI([oa_text("ok")]))
    assert failing.closed and chat.router._is_down("anthropic")


# -------------------------------------------- Anthropic usage under cancel ---

def test_an_anthropic_cancel_after_message_start_is_billed_at_worst(chat, monkeypatch, held):
    monkeypatch.setattr(chat.m, "READ_TIMEOUT", 1.5)
    choose(chat, monkeypatch, [("anthropic", "claude-opus-5-5"), ("openai", "gpt-5")])
    response = FakeResponse(200, a_events(*a_text(0, "Hel"), final=False) + [Stall()])
    monkeypatch.setattr(chat.m, "_http", FakeHttp([response]))
    events, outcome, took = consume(chat, on_first_text=True, budget_business="b1")
    assert outcome == "Cancelled" and took < 1.0 and response.close_calls >= 1
    (row,) = chat.recorded
    assert row["estimated"] is True and (row["input_tokens"], row["output_tokens"]) == \
        worst(chat, "anthropic", "claude-opus-5-5")
    assert len(held.settles) == 1 and not chat.router._is_down("anthropic")


def test_an_anthropic_failure_after_an_intermediate_message_delta_is_billed_at_worst(chat, monkeypatch):
    choose(chat, monkeypatch, [("anthropic", "claude-opus-5-5"), ("openai", "gpt-5")])
    events = a_events(*a_text(0, "Part"), final=False) + [
        {"type": "message_delta", "delta": {}, "usage": {"output_tokens": 10}}, httpx.ReadError("reset")]
    monkeypatch.setattr(chat.m, "_http", FakeHttp([FakeResponse(200, events)]))
    run(chat, openai_client=FakeOpenAI([oa_text("ok")]))
    first = chat.recorded[0]
    assert first["estimated"] is True and (first["input_tokens"], first["output_tokens"]) != (300, 10)
    assert (first["input_tokens"], first["output_tokens"]) == worst(chat, "anthropic", "claude-opus-5-5")


def test_a_cancelled_worker_ends_by_its_own_timeout(chat, monkeypatch, held):
    """§5: after the caller is released, the worker itself ends no later than
    its read timeout (close ineffective), measured, not assumed."""
    monkeypatch.setattr(chat.m, "READ_TIMEOUT", 1.0)
    ended = {}
    real = chat.m.turn_stream

    def tracked(*a, **k):
        try:
            return real(*a, **k)
        finally:
            ended["at"] = time.monotonic()
    monkeypatch.setattr(chat.m, "turn_stream", tracked)
    stream = oa_stream(ch("Hel"), Stall(), close_unblocks=False)
    started = time.monotonic()
    events, outcome, took = consume(chat, on_first_text=True, openai_client=FakeOpenAI([stream]),
                                    budget_business="b1")
    assert outcome == "Cancelled" and took < 1.0
    assert "at" in ended and ended["at"] - started < chat.m.READ_TIMEOUT + 1.0
    assert len(held.settles) == 1 and not threads_named()


# ------------------------------------------------- code review 2 ---

def test_async_a_cancel_during_the_ledger_write_delivers_the_committed_reply(chat, monkeypatch, held):
    """Review 2, finding 1: the commit point holds through turn_stream_async."""
    real = chat.m._record
    box = {}

    def record(business_id, **kw):
        box["loop"].call_soon_threadsafe(box["cancel"].set)          # the consumer cancels mid-write
        time.sleep(0.1)
        return real(business_id, **kw)
    monkeypatch.setattr(chat.m, "_record", record)

    async def main():
        box["loop"], box["cancel"] = asyncio.get_running_loop(), asyncio.Event()
        out = []
        async for e in chat.m.turn_stream_async("chat", business_id="b1", messages=HI, cancel=box["cancel"],
                                                openai_client=FakeOpenAI([oa_text("done")]), budget_business="b1"):
            out.append(e)
        return out
    events = asyncio.run(main())
    assert events[-1]["type"] == "reply" and events[-1]["reply"].content == "done"
    (row,) = chat.recorded
    assert (row["input_tokens"], row["output_tokens"], row["estimated"]) == (100, 20, False)
    assert len(held.settles) == 1


def test_async_a_cancel_before_the_commit_is_still_cancelled(chat, monkeypatch, held):
    monkeypatch.setattr(chat.m, "READ_TIMEOUT", 1.5)
    events, outcome, took = consume(chat, on_first_text=True,
                                    openai_client=FakeOpenAI([oa_stream(ch("Hel"), Stall())]), budget_business="b1")
    assert outcome == "Cancelled" and took < 1.0


def test_a_cancel_while_a_failure_is_recorded_never_trips_the_breaker(chat, monkeypatch, held):
    """Review 2, finding 2."""
    choose(chat, monkeypatch, [("openai", "gpt-5"), ("xai", "grok-4.7")])
    cancel = threading.Event()
    real = chat.m._record

    def record(business_id, **kw):
        cancel.set()
        return real(business_id, **kw)
    monkeypatch.setattr(chat.m, "_record", record)
    fake = FakeOpenAI([StatusError(500), oa_text("never")])
    with pytest.raises(chat.m.Cancelled):
        chat.m.turn_stream("chat", business_id="b1", messages=HI, on_event=lambda e: None, cancel=cancel,
                           openai_client=fake, budget_business="b1")
    assert not chat.router._is_down("openai") and len(fake.calls) == 1
    assert len(chat.recorded) == 1 and len(held.settles) == 1


@pytest.mark.parametrize("fragments,ok", [(("   ",), False), (("", " "), False), (("",), True), ((), True)])
def test_whitespace_only_anthropic_arguments_are_refused(chat, monkeypatch, fragments, ok):
    """Review 2, finding 3: the start's own object stands only when no argument text came."""
    choose(chat, monkeypatch, [("anthropic", "claude-opus-5-5"), ("openai", "gpt-5")])
    monkeypatch.setattr(chat.m, "_http", FakeHttp([FakeResponse(200, a_events(
        *a_tool(0, "t1", "get_invoices", *fragments), stop_reason="tool_use"))]))
    reply, _ = run(chat, tools=TOOLS, openai_client=FakeOpenAI([oa_text("ok")]))
    assert (reply.provider == "anthropic") is ok


def test_async_a_reply_arriving_with_the_cancel_is_delivered(chat, monkeypatch):
    """Code review 3: the queue's get and the cancel complete together."""
    from services import ai_chat

    async def main():
        cancel = asyncio.Event()
        real_wait = asyncio.wait

        async def wait(fs, **kw):
            done, pending = await real_wait(fs, **kw)
            getters = [f for f in fs if f.done() and not f.cancelled() and isinstance(f.result(), dict)
                       and f.result().get("type") == "reply"]
            if getters:
                cancel.set()                                          # the cancel lands in the same moment
            return done, pending
        monkeypatch.setattr(asyncio, "wait", wait)
        out = []
        async for e in ai_chat.turn_stream_async("chat", business_id="b1", messages=HI, cancel=cancel,
                                                 openai_client=FakeOpenAI([oa_text("done")])):
            out.append(e)
        return out
    events = asyncio.run(main())
    assert events[-1]["type"] == "reply" and events[-1]["reply"].content == "done"


# ------------------------------------------------------------ unchanged ---

def test_turn_is_unchanged():
    """§6: `turn`'s body is exactly as on main (its source, hashed)."""
    import hashlib
    import inspect
    from services import ai_chat
    source = inspect.getsource(ai_chat.turn)
    assert hashlib.sha256(source.encode()).hexdigest() == TURN_SHA256, "turn changed; MSG-0 must not change it"


TURN_SHA256 = "9ea2e1b27bc4de22a0ae4aa3572adc09dc593bedb13f9f443372c0d0b5a8c2ca"
