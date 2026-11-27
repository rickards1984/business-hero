"""MSG-2 on real PostgreSQL (docs/MSG-2-TICKET.md §8): a rename, a generic
settings save and a standing-permission switch-off contend for the one
settings row and each ends consistent; a rename creates the row when there's
none; refusals change nothing. Loopback harness only; synthetic rows only."""
import os
import threading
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


@pytest.fixture
def pg():
    engine = create_engine(URL.replace("postgresql://", "postgresql+psycopg2://", 1), pool_size=6)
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
    try:
        yield engine
    finally:
        with Session(engine) as s:
            s.execute(text("DELETE FROM public.businesses WHERE id = :b"), {"b": A})
            s.execute(text("DELETE FROM auth.users WHERE id IN (:o, :s)"), {"o": OWNER, "s": STAFF})
            s.commit()
        engine.dispose()


def doc(engine):
    with engine.connect() as c:
        return c.execute(text("SELECT settings FROM public.business_settings WHERE business_id = :b"),
                         {"b": A}).scalar()


def rows(engine):
    with engine.connect() as c:
        return c.execute(text("SELECT count(*) FROM public.business_settings WHERE business_id = :b"),
                         {"b": A}).scalar()


def seed(engine, settings: dict):
    import json
    with Session(engine) as s:
        s.execute(text("INSERT INTO public.business_settings (business_id, settings) VALUES (:b, CAST(:d AS jsonb)) "
                       "ON CONFLICT (business_id) DO UPDATE SET settings = EXCLUDED.settings"),
                  {"b": A, "d": json.dumps(settings)})
        s.commit()


def rename(engine, name, user=OWNER):
    from services import assistant_identity
    with Session(engine) as s:
        out = assistant_identity.set_name(s, SimpleNamespace(id=A), user, name)
        s.commit()
        return out


def test_a_rename_creates_the_row_when_there_is_none(pg):
    assert rows(pg) == 0
    assert rename(pg, "Max") == "Max"
    assert rows(pg) == 1 and doc(pg) == {"assistant_name": "Max"}


def test_staff_cannot_set_or_reset(pg):
    from services import assistant_identity
    seed(pg, {"assistant_name": "Max"})
    for name in ("Sam", None):
        with pytest.raises(assistant_identity.NotOwner):
            rename(pg, name, user=STAFF)
    assert doc(pg) == {"assistant_name": "Max"}


def _hold_automations_lock(engine, started, release, change):
    """The /v1/automations read-modify-write, paused while it holds the row lock."""
    import automations_api
    with Session(engine) as s:
        row_id, document = automations_api._document(s, A)
        started.set()
        release.wait(10)
        change(document)
        automations_api._save(s, A, row_id, document)


def test_a_rename_waits_for_a_permission_switch_off_and_keeps_it(pg):
    seed(pg, {"automations": {"send_email": True}})
    started, release = threading.Event(), threading.Event()
    t = threading.Thread(target=_hold_automations_lock, args=(
        pg, started, release, lambda d: d["automations"].update(send_email=False)))
    t.start()
    assert started.wait(10)
    done = threading.Event()
    r = threading.Thread(target=lambda: (rename(pg, "Max"), done.set()))
    r.start()
    assert not done.wait(1.0)            # blocked on the row lock, not reading a stale document
    release.set()
    t.join(10)
    r.join(10)
    assert doc(pg) == {"automations": {"send_email": False}, "assistant_name": "Max"}


def test_a_generic_settings_save_after_a_rename_neither_reverts_nor_removes_it(pg):
    import asyncio
    import main
    seed(pg, {"automations": {"send_email": False}, "other": 1})
    rename(pg, "Max")
    stale = {"automations": {"send_email": True}, "other": 2}       # a client document read before both
    with Session(pg) as s:
        asyncio.run(main.update_business_settings(main.BusinessSettingsUpdate(settings=stale),
                                                  business=SimpleNamespace(id=A), session=s))
    assert doc(pg) == {"automations": {"send_email": False}, "other": 2, "assistant_name": "Max"}


def test_a_rename_racing_a_generic_save_ends_consistent(pg):
    import asyncio
    import main
    seed(pg, {"automations": {"send_email": False}})
    barrier = threading.Barrier(2)
    errors = []

    def save():
        try:
            barrier.wait(5)
            with Session(pg) as s:
                asyncio.run(main.update_business_settings(
                    main.BusinessSettingsUpdate(settings={"automations": {"send_email": True}, "x": 1}),
                    business=SimpleNamespace(id=A), session=s))
        except Exception as exc:          # pragma: no cover - surfaced below
            errors.append(exc)

    def ren():
        try:
            barrier.wait(5)
            rename(pg, "Max")
        except Exception as exc:          # pragma: no cover
            errors.append(exc)

    threads = [threading.Thread(target=save), threading.Thread(target=ren)]
    [t.start() for t in threads]
    [t.join(15) for t in threads]
    assert not errors
    assert doc(pg) == {"automations": {"send_email": False}, "x": 1, "assistant_name": "Max"}
    assert rows(pg) == 1
