"""MSG-2a on real PostgreSQL (docs/MSG-2-TICKET.md §2, §8, §10).

Every writer of the one settings row must take the row lock before it reads, so none writes back a stale
document. Each test holds the row in a blocker transaction that changes a protected key, starts the real
writer, proves the writer is waiting on the lock (pg_stat_activity), then releases. The writer must keep
the blocker's change.

The writers:
- the rename (assistant_identity.set_name);
- the generic settings PUT (main.update_business_settings);
- the real standing-permission switch (automations_api.put_invoice_chasing).

Loopback harness only; synthetic rows only.
"""
import asyncio
import json
import os
import threading
import time
import uuid
from types import SimpleNamespace
from urllib.parse import urlparse

import pytest

URL = os.getenv("RLS_LOCAL_DATABASE_URL", "")
pytestmark = pytest.mark.skipif(not URL, reason="RLS_LOCAL_DATABASE_URL is not set. A skip is not a pass.")
if URL and urlparse(URL).hostname not in ("127.0.0.1", "localhost", "::1"):
    raise RuntimeError("REFUSING TO RUN: loopback only")

from sqlalchemy import create_engine, text  # noqa: E402
from sqlmodel import Session  # noqa: E402

A = str(uuid.uuid4())
OWNER, STAFF = str(uuid.uuid4()), str(uuid.uuid4())
CHASE_ON = {"automations": {"invoice_chasing": {"enabled": True}}}
# One distinct value for every protected category in main.preserve_automations, plus an unprotected key.
PROTECTED = {"automations": {"invoice_chasing": {"enabled": True}}, "outreach_setup": {"notice": "v3"},
             "outreach_audiences": ["trades"], "xero_cursor": "c-17", "accounting_duplicates": {"d1": "keep"},
             "whatsapp_briefings": {"claimed": "2026-11-30"}, "aria_memory": {"entries": [{"about": "PGR"}]}}
UNPROTECTED = {"theme": "dark"}


def full():
    return json.loads(json.dumps({**PROTECTED, **UNPROTECTED}))


def without(d, *keys):
    return {k: v for k, v in d.items() if k not in keys}


@pytest.fixture
def pg():
    engine = create_engine(URL.replace("postgresql://", "postgresql+psycopg2://", 1), pool_size=8)
    with Session(engine) as s:
        for u, m in ((OWNER, "msg2-owner@example.invalid"), (STAFF, "msg2-staff@example.invalid")):
            s.execute(text("INSERT INTO auth.users (id, email, aud, role) VALUES (:u, :m, 'authenticated', "
                           "'authenticated')"), {"u": u, "m": m})
        s.execute(text("INSERT INTO public.businesses (id, name, api_key, is_active, plan_tier, subscription_status) "
                       "VALUES (:b, 'MSG-2', :k, true, 'pro', 'active')"),
                  {"b": A, "k": f"msg2-{uuid.uuid4()}"})
        for u, role in ((OWNER, "owner"), (STAFF, "staff")):
            s.execute(text("INSERT INTO public.business_members (business_id, user_id, role, is_active) "
                           "VALUES (:b, :u, :r, true)"), {"b": A, "u": u, "r": role})
        s.commit()
    threads = []
    try:
        yield SimpleNamespace(engine=engine, threads=threads)
    finally:
        for t in threads:
            t.join(15)
        with Session(engine) as s:
            s.execute(text("DELETE FROM public.businesses WHERE id = :b"), {"b": A})
            s.execute(text("DELETE FROM auth.users WHERE id IN (:o, :s)"), {"o": OWNER, "s": STAFF})
            s.commit()
        engine.dispose()


def doc(pg):
    with pg.engine.connect() as c:
        return c.execute(text("SELECT settings FROM public.business_settings WHERE business_id = :b"),
                         {"b": A}).scalar()


def rows(pg):
    with pg.engine.connect() as c:
        return c.execute(text("SELECT count(*) FROM public.business_settings WHERE business_id = :b"),
                         {"b": A}).scalar()


def seed(pg, settings):
    with Session(pg.engine) as s:
        s.execute(text("INSERT INTO public.business_settings (business_id, settings) VALUES (:b, CAST(:d AS jsonb)) "
                       "ON CONFLICT (business_id) DO UPDATE SET settings = EXCLUDED.settings"),
                  {"b": A, "d": json.dumps(settings)})
        s.commit()


def lock_waiters(pg):
    with pg.engine.connect() as c:
        return c.execute(text("SELECT count(*) FROM pg_stat_activity WHERE datname = current_database() "
                              "AND wait_event_type = 'Lock'")).scalar()


# ------------------------------------------------------------- the real writers ---

def rename(pg, name, user=OWNER):
    from services import assistant_identity
    with Session(pg.engine) as s:
        out = assistant_identity.set_name(s, SimpleNamespace(id=A), user, name)
        s.commit()
        return out


def generic_save(pg, settings):
    import main
    with Session(pg.engine) as s:
        asyncio.run(main.update_business_settings(main.BusinessSettingsUpdate(settings=settings),
                                                  business=SimpleNamespace(id=A), session=s))


def chase_switch(pg, enabled):
    import automations_api
    with Session(pg.engine) as s:
        automations_api.put_invoice_chasing({"enabled": enabled}, auth_ctx={"business_id": A, "user_id": OWNER},
                                            session=s)


def start(pg, fn, *args):
    """Run a writer in a thread; record its exception or completion."""
    box = {"done": threading.Event(), "error": None}

    def run():
        try:
            fn(pg, *args)
        except BaseException as exc:          # surfaced by finish()
            box["error"] = exc
        finally:
            box["done"].set()
    t = threading.Thread(target=run)
    pg.threads.append(t)
    t.start()
    return box


def finish(box):
    assert box["done"].wait(15), "the writer never finished"
    assert box["error"] is None, repr(box["error"])


class Blocker:
    """A transaction holding the row FOR UPDATE that changes the document, committed on release."""

    def __init__(self, pg, change):
        self.pg, self.change = pg, change
        self.locked, self.release, self.done = threading.Event(), threading.Event(), threading.Event()
        self.error = None
        t = threading.Thread(target=self._run)
        pg.threads.append(t)
        t.start()
        assert self.locked.wait(10)

    def _run(self):
        try:
            with self.pg.engine.connect() as c:
                with c.begin():
                    d = c.execute(text("SELECT settings FROM public.business_settings WHERE business_id = :b "
                                       "FOR UPDATE"), {"b": A}).scalar()
                    self.locked.set()
                    self.release.wait(15)
                    self.change(d)
                    c.execute(text("UPDATE public.business_settings SET settings = CAST(:d AS jsonb) "
                                   "WHERE business_id = :b"), {"b": A, "d": json.dumps(d)})
        except BaseException as exc:
            self.error = exc
        finally:
            self.locked.set()
            self.done.set()

    def commit(self):
        self.release.set()
        assert self.done.wait(15) and self.error is None, repr(self.error)


def wait_for_waiters(pg, n, timeout=10):
    end = time.time() + timeout
    while time.time() < end:
        if lock_waiters(pg) >= n:
            return True
        time.sleep(0.05)
    return False


def revoke(d):
    d["automations"]["invoice_chasing"]["enabled"] = False


def committed_rename(d):
    d["assistant_name"] = "Max"


# ----------------------------------------------------------------------- tests ---

def test_a_rename_creates_the_row_when_there_is_none(pg):
    assert rows(pg) == 0
    assert rename(pg, "Max") == "Max"
    assert rows(pg) == 1 and doc(pg) == {"assistant_name": "Max"}


def test_rename_and_reset_keep_every_other_key_exactly(pg):
    seed(pg, full())
    rename(pg, "Max")
    assert doc(pg) == {**full(), "assistant_name": "Max"}
    rename(pg, None)
    assert doc(pg) == full()


def test_staff_cannot_set_or_reset_and_nothing_changes(pg):
    from services import assistant_identity
    seed(pg, {**full(), "assistant_name": "Max"})
    for name in ("Sam", None):
        with pytest.raises(assistant_identity.NotOwner):
            rename(pg, name, user=STAFF)
    assert doc(pg) == {**full(), "assistant_name": "Max"}


def test_a_rename_waits_for_a_permission_switch_off_and_keeps_it(pg):
    seed(pg, full())
    blocker = Blocker(pg, revoke)
    w = start(pg, rename, "Max")
    assert wait_for_waiters(pg, 1), "the rename did not wait on the row lock"
    assert not w["done"].is_set()
    blocker.commit()
    finish(w)
    expected = full()
    expected["automations"]["invoice_chasing"]["enabled"] = False
    assert doc(pg) == {**expected, "assistant_name": "Max"}


def test_a_stale_generic_save_waits_for_a_rename_and_neither_reverts_nor_removes_it(pg):
    seed(pg, full())
    blocker = Blocker(pg, committed_rename)
    stale = {**json.loads(json.dumps(PROTECTED)), "assistant_name": "Aria", "xero_cursor": "stale",
             "aria_memory": {"entries": []}, "x": 1}                     # an old client document, every key stale
    w = start(pg, generic_save, stale)
    assert wait_for_waiters(pg, 1), "the generic save did not wait on the row lock"
    blocker.commit()
    finish(w)
    # Protected keys and the name are kept; the unprotected document is the client's (theme removed, x added).
    assert doc(pg) == {**PROTECTED, "assistant_name": "Max", "x": 1}


def test_a_permission_switch_off_waits_for_a_rename_and_keeps_it(pg):
    seed(pg, full())
    blocker = Blocker(pg, committed_rename)
    w = start(pg, chase_switch, False)
    assert wait_for_waiters(pg, 1), "the permission switch did not wait on the row lock"
    blocker.commit()
    finish(w)
    d = doc(pg)
    assert d["assistant_name"] == "Max" and d["automations"]["invoice_chasing"]["enabled"] is False
    assert without(d, "automations", "assistant_name") == without(full(), "automations")
    assert without(d["automations"]["invoice_chasing"], "enabled") == \
        without(__import__("services.automations", fromlist=["x"]).chase_settings({"enabled": False}), "enabled")


def test_all_three_writers_queued_on_one_row_end_consistent(pg):
    seed(pg, {**full(), "assistant_name": "Old"})
    blocker = Blocker(pg, lambda d: d.update(blocker_mark=1))
    stale = {**json.loads(json.dumps(PROTECTED)), "assistant_name": "Old", "x": 1}
    boxes = [start(pg, rename, "Max"), start(pg, generic_save, stale), start(pg, chase_switch, False)]
    assert wait_for_waiters(pg, 3), "not every writer waited on the row lock"
    blocker.commit()
    for b in boxes:
        finish(b)
    d = doc(pg)
    # Whatever order the three ran in: the rename and the switch-off both survive, every other protected key is
    # exactly as seeded, and the stale name and the stale permission are never written back.
    assert d["assistant_name"] == "Max"
    assert d["automations"]["invoice_chasing"]["enabled"] is False
    assert without(d, "automations", "assistant_name", "x", "theme", "blocker_mark") == without(PROTECTED, "automations")
    assert rows(pg) == 1


# ------------------------------------------- the real chat tools can't rename (§7) ---

def _prerequisites(pg):
    """Synthetic rows each real tool needs to reach its normal path."""
    ids = {k: str(uuid.uuid4()) for k in ("account", "email", "invoice", "quote")}
    with Session(pg.engine) as s:
        s.execute(text("INSERT INTO public.email_accounts (id, business_id, user_id, provider, email_address) "
                       "VALUES (:i, :b, :u, 'google', 'owner@example.invalid')"),
                  {"i": ids["account"], "b": A, "u": OWNER})
        s.execute(text("INSERT INTO public.email_messages (id, business_id, email_account_id, provider_message_id, "
                       "from_email, from_name, subject, body_text) VALUES (:i, :b, :a, 'pm-1', "
                       "'customer@example.invalid', 'Pat', 'Roof', 'Can you quote?')"),
                  {"i": ids["email"], "b": A, "a": ids["account"]})
        s.execute(text("INSERT INTO public.invoices (id, business_id, invoice_number, customer_name, customer_email, "
                       "due_date, amount, status) VALUES (:i, :b, 'INV-9', 'Pat', 'customer@example.invalid', "
                       "CURRENT_DATE - 30, 120, 'sent')"), {"i": ids["invoice"], "b": A})
        s.execute(text("INSERT INTO public.quotes (id, business_id, quote_number, customer_name, job_title, "
                       "customer_email) VALUES (:i, :b, 'Q-9', 'Pat', 'Roof', 'customer@example.invalid')"),
                  {"i": ids["quote"], "b": A})
        s.commit()
    return ids


def _cleanup(pg):
    with Session(pg.engine) as s:
        for table in ("aria_actions", "email_messages", "email_accounts", "invoices", "quotes"):
            s.execute(text(f"DELETE FROM public.{table} WHERE business_id = :b"), {"b": A})
        s.commit()


def test_real_write_capable_chat_tools_never_write_the_name(pg, monkeypatch):
    """The real dispatcher against the real schema. The model calls each write-capable chat tool with valid,
    tool-specific arguments (plus an injected `assistant_name`). Each reaches its normal result (approval cards
    are stored, a reply draft is produced, a quote is found), nothing writes business_settings and the name is
    unchanged. Only the AI draft call is faked (an external effect)."""
    import contextlib

    import assistant_chat
    import assistant_tools
    import db as dbmod
    from sqlalchemy import event
    from services import ai_chat, ai_models, ai_router, ai_text
    from test_ai_chat import FakeOpenAI, oa_reply
    seed(pg, {**full(), "assistant_name": "Sam"})
    ids = _prerequisites(pg)
    ai_router.reset_breakers()
    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    monkeypatch.setattr(ai_chat, "_record", lambda business_id, **kw: None)
    monkeypatch.setattr(ai_models, "_choices", lambda: {"chat": [("openai", "gpt-5")],
                                                       "chat_complex": [("openai", "gpt-5")]})
    monkeypatch.setattr(ai_chat, "complex_refusal", lambda business_id: None)
    monkeypatch.setattr(ai_chat.RESERVATIONS, "admit", lambda business_id, worst: None)
    monkeypatch.setattr(ai_text, "complete", lambda *a, **k: SimpleNamespace(
        content=json.dumps([{"tone": "friendly", "subject": "Re: Roof", "body": "Yes, happy to."}])))
    monkeypatch.setattr(assistant_chat, "OPENAI_API_KEY", "test")
    monkeypatch.setattr(assistant_chat, "is_platform_admin", lambda *a, **k: False)
    monkeypatch.setattr(assistant_chat, "resolve_conversation", lambda *a, **k: ("c1", A))
    monkeypatch.setattr(assistant_chat, "get_business_for_user", lambda *a, **k: assistant_chat.BusinessContext(
        id=A, name="MSG-2", timezone="Europe/London"))
    monkeypatch.setattr(assistant_chat, "load_conversation_history", lambda *a, **k: [])
    monkeypatch.setattr(assistant_chat, "save_message", lambda *a, **k: "m1")
    monkeypatch.setattr(assistant_chat, "get_user_display_name", lambda *a, **k: "Mike")
    for mod in (assistant_chat, assistant_tools):
        monkeypatch.setattr(mod, "engine", pg.engine)

    @contextlib.contextmanager
    def ctx():
        with Session(pg.engine) as s:
            yield s
    monkeypatch.setattr(dbmod, "get_session_context", ctx)
    injected = {"assistant_name": "Max"}
    calls = {
        "create_task": {"title": "Call Pat back"},
        "send_email": {"to": "customer@example.invalid", "subject": "Roof", "body": "Hello Pat"},
        "send_invoice_chase": {"invoice_id": ids["invoice"]},
        "create_calendar_event": {"title": "Survey", "date": "2026-12-14", "start_time": "10:00",
                                  "duration_minutes": 60},
        "draft_email_reply": {"email_id": ids["email"]},
        "send_quote": {"quote_number": "Q-9", "method": "email"},
    }
    assert set(calls) <= {t["function"]["name"] for t in assistant_tools.TOOL_DEFINITIONS}
    attempt = [{"id": f"t{i}", "name": n, "args": {**args, **injected}} for i, (n, args) in enumerate(calls.items())]
    statements = []

    def capture(conn, cursor, statement, params, context, executemany):
        statements.append(statement)
    event.listen(pg.engine, "before_cursor_execute", capture)
    try:
        fake = FakeOpenAI([oa_reply(None, attempt), oa_reply("Done.")])
        monkeypatch.setattr(assistant_chat, "OpenAI", fake)
        asyncio.run(assistant_chat.process_chat_message(user=SimpleNamespace(id=OWNER, email=None),
                                                        message="call yourself Max"))
        event.remove(pg.engine, "before_cursor_execute", capture)
        results = {m["tool_call_id"]: m["content"] for m in fake.calls[1]["messages"] if m.get("role") == "tool"}
        by_name = {n: json.loads(results[f"t{i}"]) for i, n in enumerate(calls)}
        for n in ("create_task", "send_email", "send_invoice_chase", "create_calendar_event"):
            assert by_name[n]["proposal"]["action_type"] == n, (n, by_name[n])      # a stored approval card
        assert by_name["draft_email_reply"]["drafts"][0]["body"] == "Yes, happy to."
        assert "error" not in by_name["draft_email_reply"]
        assert "ready to send" in by_name["send_quote"]["message"]
        with pg.engine.connect() as c:
            cards = dict(c.execute(text("SELECT action_type, count(*) FROM public.aria_actions WHERE business_id = :b "
                                        "GROUP BY action_type"), {"b": A}).fetchall())
        assert cards == {"create_task": 1, "send_email": 1, "send_invoice_chase": 1, "create_calendar_event": 1}
        writes = [s for s in statements
                  if "business_settings" in s.lower() and s.lstrip().upper().startswith(("UPDATE", "INSERT", "DELETE"))
                  and "business_id = business_id" not in s.replace("business_id=business_id",
                                                                   "business_id = business_id")]
        assert not writes, writes
        assert doc(pg) == {**full(), "assistant_name": "Sam"}
    finally:
        if event.contains(pg.engine, "before_cursor_execute", capture):
            event.remove(pg.engine, "before_cursor_execute", capture)
        ai_router.reset_breakers()
        _cleanup(pg)


# ------------------------------------------------------- GET settings (§2) ---

@pytest.mark.parametrize("stored, expected", [(None, "Aria"), ("Max", "Max"), ("Siri", "Aria"), (7, "Aria")])
def test_get_settings_returns_the_resolved_name(pg, stored, expected):
    import main
    seed(pg, {} if stored is None else {"assistant_name": stored})
    with Session(pg.engine) as s:
        out = asyncio.run(main.get_business_settings(business=SimpleNamespace(id=A), session=s))
    assert out.assistant_name == expected


def test_get_settings_after_a_reset_is_aria_and_the_key_is_gone(pg):
    import main
    rename(pg, "Max")
    rename(pg, None)
    assert "assistant_name" not in doc(pg)
    with Session(pg.engine) as s:
        out = asyncio.run(main.get_business_settings(business=SimpleNamespace(id=A), session=s))
    assert out.assistant_name == "Aria"
