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


@pytest.fixture
def pg():
    engine = create_engine(URL.replace("postgresql://", "postgresql+psycopg2://", 1), pool_size=8)
    with Session(engine) as s:
        for u, m in ((OWNER, "msg2-owner@example.invalid"), (STAFF, "msg2-staff@example.invalid")):
            s.execute(text("INSERT INTO auth.users (id, email, aud, role) VALUES (:u, :m, 'authenticated', "
                           "'authenticated')"), {"u": u, "m": m})
        s.execute(text("INSERT INTO public.businesses (id, name, api_key) VALUES (:b, 'MSG-2', :k)"),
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


def test_staff_cannot_set_or_reset_and_nothing_changes(pg):
    from services import assistant_identity
    seed(pg, {"assistant_name": "Max", **CHASE_ON})
    for name in ("Sam", None):
        with pytest.raises(assistant_identity.NotOwner):
            rename(pg, name, user=STAFF)
    assert doc(pg) == {"assistant_name": "Max", **CHASE_ON}


def test_a_rename_waits_for_a_permission_switch_off_and_keeps_it(pg):
    seed(pg, json.loads(json.dumps(CHASE_ON)))
    blocker = Blocker(pg, revoke)
    w = start(pg, rename, "Max")
    assert wait_for_waiters(pg, 1), "the rename did not wait on the row lock"
    assert not w["done"].is_set()
    blocker.commit()
    finish(w)
    d = doc(pg)
    assert d["assistant_name"] == "Max" and d["automations"]["invoice_chasing"]["enabled"] is False


def test_a_stale_generic_save_waits_for_a_rename_and_neither_reverts_nor_removes_it(pg):
    seed(pg, json.loads(json.dumps(CHASE_ON)))
    blocker = Blocker(pg, committed_rename)
    stale = {"assistant_name": "Aria", "automations": {"invoice_chasing": {"enabled": True}}, "x": 1}
    w = start(pg, generic_save, stale)
    assert wait_for_waiters(pg, 1), "the generic save did not wait on the row lock"
    blocker.commit()
    finish(w)
    assert doc(pg) == {"assistant_name": "Max", **CHASE_ON, "x": 1}


def test_a_permission_switch_off_waits_for_a_rename_and_keeps_it(pg):
    seed(pg, json.loads(json.dumps(CHASE_ON)))
    blocker = Blocker(pg, committed_rename)
    w = start(pg, chase_switch, False)
    assert wait_for_waiters(pg, 1), "the permission switch did not wait on the row lock"
    blocker.commit()
    finish(w)
    d = doc(pg)
    assert d["assistant_name"] == "Max" and d["automations"]["invoice_chasing"]["enabled"] is False


def test_all_three_writers_queued_on_one_row_end_consistent(pg):
    seed(pg, {**json.loads(json.dumps(CHASE_ON)), "assistant_name": "Old"})
    blocker = Blocker(pg, lambda d: d.update(blocker_mark=1))
    stale = {"assistant_name": "Old", "automations": {"invoice_chasing": {"enabled": True}}, "x": 1}
    boxes = [start(pg, rename, "Max"), start(pg, generic_save, stale), start(pg, chase_switch, False)]
    assert wait_for_waiters(pg, 3), "not every writer waited on the row lock"
    blocker.commit()
    for b in boxes:
        finish(b)
    d = doc(pg)
    # Whatever order the three ran in: the rename and the switch-off both survive; the generic save's own key
    # lands; the stale name and the stale permission are never written back.
    assert d["assistant_name"] == "Max"
    assert d["automations"]["invoice_chasing"]["enabled"] is False
    assert d["x"] == 1
    assert rows(pg) == 1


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
