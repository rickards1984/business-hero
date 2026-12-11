"""OUT-30 on real PostgreSQL, with real concurrency (docs/OUT-30-TICKET.md A1 tests 11-12, A2 test 21).

SQLite cannot show one session waiting on another's lock. These run against the local
Supabase Postgres from `scripts/rls-local.sh up` (skipped without RLS_LOCAL_DATABASE_URL;
loopback only; synthetic rows only, torn down), reusing the OUT-6 Postgres harness.
The provider is a fake: nothing is ever sent.
"""
# ruff: noqa: F811 - the pg fixture is imported by name
import threading
import time

import pytest
from sqlalchemy import text
from sqlmodel import Session

from test_outreach_send_rls import DATABASE_URL, pg, _propose  # noqa: F401
from test_outreach_send import CAMPAIGN, NOW, OWNER

pytestmark = pytest.mark.skipif(not DATABASE_URL, reason="RLS_LOCAL_DATABASE_URL is not set: a skip is not a pass.")


def waiting_on_a_lock(engine, needle):
    """Backends of this database waiting on a lock, running SQL containing `needle`."""
    with engine.connect() as c:
        return c.execute(text(
            "SELECT count(*) FROM pg_stat_activity WHERE datname = current_database() "
            "AND wait_event_type = 'Lock' AND query ILIKE :q"), {"q": f"%{needle}%"}).scalar()


def wait_for(cond, what, seconds=10):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if cond():
            return
        time.sleep(0.05)
    raise AssertionError(f"timed out waiting for {what}")


def more_recipients(pg, n):
    """n more due first emails, copied in SQL from the seeded recipient (native types kept)."""
    import uuid
    from test_outreach_send import A, PROSPECT
    made = []
    with pg.engine.begin() as c:
        for _ in range(n):
            new, address = str(uuid.uuid4()), f"extra-{uuid.uuid4().hex[:8]}@example.invalid"
            key = pg.m.suppression_digest(A, "email", address)
            c.execute(text("INSERT INTO outreach_prospects SELECT (jsonb_populate_record(p, jsonb_build_object("
                           "'id', CAST(:n AS text), 'email', CAST(:e AS text), 'email_key', CAST(:k AS text)))).* "
                           "FROM outreach_prospects p WHERE id = :p"), {"n": new, "e": address, "k": key, "p": PROSPECT})
            c.execute(text("INSERT INTO outreach_evidence SELECT (jsonb_populate_record(v, jsonb_build_object("
                           "'id', CAST(:i AS text), 'prospect_id', CAST(:n AS text), "
                           "'verification_subject_email_key', CAST(:k AS text)))).* "
                           "FROM outreach_evidence v WHERE prospect_id = :p"),
                      {"i": str(uuid.uuid4()), "n": new, "k": key, "p": PROSPECT})
            c.execute(text("INSERT INTO outreach_enrolments SELECT (jsonb_populate_record(e, jsonb_build_object("
                           "'id', CAST(:i AS text), 'prospect_id', CAST(:n AS text)))).* "
                           "FROM outreach_enrolments e WHERE prospect_id = :p"),
                      {"i": str(uuid.uuid4()), "n": new, "p": PROSPECT})
            made.append(new)
    return made


def test_a_limit_change_waits_for_an_admission_in_flight_then_the_next_one_sees_it(pg, monkeypatch):
    """Test 21: an approval holding the business lock at its claim; the owner's cap change waits on it;
    after it commits, the cap is 1 and that one held email has used it: the next approval is refused."""
    from services import outreach_manage
    assert hasattr(outreach_manage, "campaign_cap"), "outreach_manage.campaign_cap does not exist yet"
    with pg.engine.begin() as c:
        c.execute(text("UPDATE outreach_campaigns SET daily_cap = 5 WHERE id = :c"), {"c": CAMPAIGN})
    more_recipients(pg, 1)
    first = _propose(pg)
    with pg.engine.connect() as c:
        second_enrolment = c.execute(text(
            "SELECT id FROM outreach_enrolments WHERE campaign_id = :c AND state = 'active' AND id <> "
            "CAST(:e AS uuid) LIMIT 1"), {"c": CAMPAIGN, "e": first["preview"]["enrolment_id"]}).scalar()
    second = _propose(pg, str(second_enrolment))

    holding, release = threading.Event(), threading.Event()
    original = pg.m.prepare_claim

    def paused(session, business, **kwargs):
        out = original(session, business, **kwargs)     # locks taken, transaction still open
        holding.set()
        assert release.wait(10)
        return out
    monkeypatch.setattr(pg.m, "prepare_claim", paused)
    results = {}

    def approve():
        with Session(pg.engine) as s:
            results["approve"] = pg.a.approve(s, pg.b, first["id"], OWNER, version=first["version"])

    def change_cap():
        with Session(pg.engine) as s:
            results["cap"] = outreach_manage.campaign_cap(s, pg.b, OWNER, CAMPAIGN, {"daily_cap": 1})

    t1 = threading.Thread(target=approve)
    t1.start()
    assert holding.wait(10)
    t2 = threading.Thread(target=change_cap)
    t2.start()
    wait_for(lambda: waiting_on_a_lock(pg.engine, "FOR UPDATE") >= 1, "the cap change to wait on the claim's lock")
    assert t2.is_alive() and "cap" not in results
    release.set()
    t1.join(10)
    t2.join(10)
    monkeypatch.setattr(pg.m, "prepare_claim", original)
    assert results["approve"]["status"] == "done" and results["cap"]["daily_cap"] == 1
    with Session(pg.engine) as s:
        with pytest.raises(pg.a.ActionRefused) as exc:
            pg.a.approve(s, pg.b, second["id"], OWNER, version=second["version"])
    assert "this campaign's limit" in exc.value.detail and len(pg.p.sends) == 1


def test_two_sweepers_at_once_on_postgres_clear_each_card_once(pg, monkeypatch):
    """Test 12 with real sessions: both start together; one dismisses, the other finds it gone."""
    import json
    from datetime import timedelta
    from services import outreach_autopilot as autopilot
    with pg.engine.begin() as c:
        c.execute(text("UPDATE business_settings SET settings = CAST(:s AS jsonb) WHERE business_id = :b"),
                  {"s": json.dumps({autopilot.BUSINESS_KEY: {"on": True, "granted_by": OWNER,
                                                             "granted_at": NOW.isoformat()}}), "b": pg.b.id})
        c.execute(text("INSERT INTO aria_actions (id, business_id, proposed_by, action_type, payload, status, "
                       "expires_at, created_at, updated_at) VALUES (gen_random_uuid(), :b, NULL, 'send_outreach', "
                       "CAST(:p AS jsonb), 'proposed', :x, :t, :t)"),
                  {"b": pg.b.id, "p": json.dumps({"campaign_id": CAMPAIGN, "automation": "outreach_autopilot",
                                                  "raised_by": "forged"}),
                   "x": NOW + timedelta(days=3), "t": NOW - timedelta(minutes=20)})
    gate = threading.Barrier(2)
    cleared, errors = [], []

    def sweep():
        try:
            with Session(pg.engine) as s:
                gate.wait(10)
                cleared.extend(autopilot.clear_stranded(s, pg.b, NOW))
        except Exception as exc:  # noqa: BLE001 - any error is the failure
            errors.append(exc)
    threads = [threading.Thread(target=sweep) for _ in range(2)]
    [t.start() for t in threads]
    [t.join(10) for t in threads]
    assert errors == [] and len(cleared) == 1
    with pg.engine.connect() as c:
        assert c.execute(text("SELECT status FROM aria_actions WHERE business_id = :b"), {"b": pg.b.id}).scalar() \
            == "dismissed"
