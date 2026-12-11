"""OUT-30 Codex code review 2 (audits/OUT-30-CODEX-CODE-REVIEW-2.md): RED regression tests, written
before the fix, against 94279b8.

  1. The Coming up detail (and its row) carry the applicable `withhold_at`, so the browser can withhold
     an opened row by its own clock (frontend half: Out30Review2.test.tsx).
  2. The detail's withholding is OUT-13's rule exactly, and its route keeps membership and entitlement.
     The OUT-13 rule, as aria_actions._shown and outreach_dashboard.stage_list apply it:
       * past `retention_due_at`: withheld, always;
       * past the first-email deadline (outreach_erasure.deadline: min(captured_at + 28 days,
         notice_due_at)): withheld UNLESS the notice was given (`notice_provided_at`) or the person was
         actually contacted (outreach_erasure.contacted_ids: an accepted or imported message, or a reply);
         a claimed or unknown-outcome send does not count as contact;
       * `withhold_at` is that deadline while it can still apply (no notice, not contacted), else None.
  3. Switch-off clearing (revoke_business / revoke -> clear_stranded(spare_in_flight=True)) spares only
     the card of an attempt that holds an unclaimed pace reservation, i.e. a card raised at or after
     `reserved_at`: never every waiting card, never because of an ordinary cooldown, and never because
     of a legacy pace record that has no `reserved_at`.
"""
# ruff: noqa: F811 - pytest fixtures imported from the OUT-6 harness are parameters by design
import json
import uuid
from datetime import timedelta
from types import SimpleNamespace

import pytest
from sqlalchemy import text

from test_outreach_send import (  # noqa: F401 - fixtures are used by name
    A, B, CAMPAIGN, ENROLMENT, NOW, OWNER, PROSPECT, STEP, add, database, h, real_aria_actions, uid)
from test_outreach_autopilot import clock
from test_out29_autosend import doc, on, recipients, status_of
from test_out30_limits import campaign_cap, inbox

from services import aria_actions
from services import outreach_autopilot as autopilot
from services import outreach_dashboard as dash
from services import outreach_erasure

pytestmark = pytest.mark.usefixtures("real_aria_actions")


def detail(h, enrolment=ENROLMENT, moment=NOW):
    out = dash.coming_up_detail(h.s, h.b, enrolment, moment)
    h.s.rollback()
    return out


def prospect(h, **changes):
    if changes:
        h.s.execute(text("UPDATE outreach_prospects SET " + ", ".join(f"{k} = :{k}" for k in changes)
                         + " WHERE id = :p"), dict(changes, p=PROSPECT))
        h.s.commit()
    row = dict(h.s.execute(text("SELECT * FROM outreach_prospects WHERE id = :p"), {"p": PROSPECT}).mappings().one())
    h.s.rollback()
    return row


def contact(h, how):
    """The person's contact history, one way at a time."""
    if how == "accepted":
        add(h.s, "messages", campaign_id=CAMPAIGN, prospect_id=PROSPECT, direction="outbound", state="accepted",
            origin="live", kind="initial", accepted_at=(NOW - timedelta(days=2)).isoformat())
    elif how == "imported":
        add(h.s, "messages", campaign_id=CAMPAIGN, prospect_id=PROSPECT, direction="outbound", state="imported",
            origin="imported", kind="initial")
    elif how == "reply":
        add(h.s, "replies", prospect_id=PROSPECT, category="interested", resolution="pending",
            received_at=(NOW - timedelta(days=1)).isoformat())
    elif how in ("claimed", "unknown"):
        add(h.s, "messages", campaign_id=CAMPAIGN, prospect_id=PROSPECT, direction="outbound", state=how,
            origin="live", kind="initial")
    h.s.commit()


PAST = (NOW - timedelta(minutes=1)).isoformat()


# ------------------------------------------------ 1. the detail carries its deadline ---

def test_an_unsent_persons_detail_and_row_carry_their_first_email_deadline(h):
    p = prospect(h)
    expected = outreach_erasure.deadline(p).isoformat()
    d = detail(h)
    assert d["details_withheld"] is False and d["name"] == "Person"
    assert d.get("withhold_at") == expected, "the browser needs the deadline to withhold an opened row by its clock"
    on(h)
    inbox(h)
    campaign_cap(h, CAMPAIGN, 20)
    items = dash.today(h.s, h.b, NOW)["coming_up"]["items"]
    h.s.rollback()
    row = next(i for i in items if i["enrolment_id"] == ENROLMENT)
    assert row.get("withhold_at") == expected, "the row's company and role are withheld at the same moment"


@pytest.mark.parametrize("how", ["accepted", "notice"])
def test_a_person_the_deadline_no_longer_applies_to_has_no_withhold_at(h, how):
    if how == "notice":
        prospect(h, notice_provided_at=(NOW - timedelta(days=3)).isoformat())
    else:
        contact(h, "accepted")
    d = detail(h)
    assert "withhold_at" in d and d["withhold_at"] is None


# ------------------------------------------------ 2a/2b. OUT-13's rule exactly ---

def test_an_unsent_first_email_deadline_that_has_passed_withholds(h):
    prospect(h, notice_due_at=PAST)
    d = detail(h)
    assert d["details_withheld"] is True
    assert (d["name"], d["email"], d["company"], d["role"]) == (None, None, None, None)


@pytest.mark.parametrize("how", ["accepted", "imported", "reply", "notice"])
def test_past_the_deadline_a_contacted_or_notified_person_stays_shown(h, how):
    prospect(h, notice_due_at=PAST)
    if how == "notice":
        prospect(h, notice_provided_at=(NOW - timedelta(days=3)).isoformat())
    else:
        contact(h, how)
    d = detail(h)
    assert d["details_withheld"] is False and d["name"] == "Person"


@pytest.mark.parametrize("how", ["claimed", "unknown"])
def test_past_the_deadline_a_send_that_only_may_have_happened_is_not_contact(h, how):
    prospect(h, notice_due_at=PAST)
    contact(h, how)
    assert detail(h)["details_withheld"] is True


@pytest.mark.parametrize("how", ["accepted", "notice"])
def test_past_retention_even_a_contacted_person_is_withheld(h, how):
    prospect(h, retention_due_at=PAST)
    if how == "notice":
        prospect(h, notice_provided_at=(NOW - timedelta(days=3)).isoformat())
    else:
        contact(h, how)
    d = detail(h)
    assert d["details_withheld"] is True and d["name"] is None and d["email"] is None


def test_another_businesss_contact_history_never_unwithholds(h):
    prospect(h, notice_due_at=PAST)
    add(h.s, "messages", business_id=B, campaign_id=uid("foreign-campaign"), prospect_id=PROSPECT,
        direction="outbound", state="accepted", origin="live", kind="initial", accepted_at=NOW.isoformat())
    h.s.commit()
    assert detail(h)["details_withheld"] is True


# ------------------------------------------------ 2c. the route, membership and entitlement real ---

@pytest.fixture
def real_auth(h, monkeypatch):
    """Only the JWT signature check and the ORM Business loader are replaced (the SQLite businesses table
    has the columns entitlement reads, not the whole model). Membership (get_business_for_user over
    business_members), platform-admin lookup and assert_feature_access run as in production."""
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlmodel import Session
    import auth
    import outreach_setup_api as api
    from db import get_session
    for ddl in ("ALTER TABLE businesses ADD COLUMN name TEXT", "ALTER TABLE businesses ADD COLUMN timezone TEXT",
                "ALTER TABLE businesses ADD COLUMN logo_url TEXT",
                "ALTER TABLE business_members ADD COLUMN created_at TEXT",
                "CREATE TABLE IF NOT EXISTS platform_admins (user_id TEXT)"):
        h.s.execute(text(ddl))
    h.s.execute(text("UPDATE businesses SET name = 'Synthetic', timezone = 'Europe/London'"))
    h.s.commit()

    async def token(value):
        return SimpleNamespace(id=value, email=f"{value[:8]}@example.invalid")

    def load(session, business_id):
        row = session.execute(text("SELECT * FROM businesses WHERE id = :b"), {"b": str(business_id)}).mappings().first()
        if row is None:
            return None
        flags = json.loads(row["feature_flags"] or "{}")
        return SimpleNamespace(**dict(row, feature_flags=flags, is_active=bool(row["is_active"])))

    monkeypatch.setattr(auth, "verify_supabase_token", token)
    monkeypatch.setattr(auth, "_load_business", load)
    monkeypatch.setattr(dash, "now", lambda: NOW)
    app = FastAPI()
    app.include_router(api.router)
    app.dependency_overrides[get_session] = lambda: Session(h.engine)
    with TestClient(app) as c:
        def get(user, business=None):
            q = f"?business_id={business}" if business else ""
            return c.get(f"/v1/outreach/setup/today/coming-up/{ENROLMENT}{q}", headers={"Authorization": f"Bearer {user}"})
        yield get


def test_the_detail_route_serves_a_member_of_the_business(real_auth):
    got = real_auth(OWNER)
    assert got.status_code == 200, got.text
    assert got.json()["name"] == "Person"


@pytest.mark.parametrize("business", [None, A])
def test_the_detail_route_refuses_someone_who_is_not_a_member(real_auth, business):
    got = real_auth(uid("stranger"), business)
    assert got.status_code in (403, 404)
    assert "Person" not in got.text and "@example.invalid" not in got.text


def test_the_detail_route_refuses_a_former_member(h, real_auth):
    h.s.execute(text("UPDATE business_members SET is_active = 0 WHERE user_id = :u"), {"u": OWNER})
    h.s.commit()
    got = real_auth(OWNER, A)
    assert got.status_code in (403, 404) and "Person" not in got.text


@pytest.mark.parametrize("change", ["plan_tier = 'starter'", "feature_flags = '{\"outreach\": false}'",
                                    "is_active = 0, subscription_status = 'canceled'"])
def test_the_detail_route_refuses_a_business_without_outreach(h, real_auth, change):
    h.s.execute(text(f"UPDATE businesses SET {change} WHERE id = :b"), {"b": A})
    h.s.commit()
    got = real_auth(OWNER)
    assert got.status_code in (402, 403), got.text
    assert "Person" not in got.text and "@example.invalid" not in got.text


# ------------------------------------------------ 3. switch-off clearing ---

def automatic_card(h, enrolment, created):
    out = aria_actions.propose(h.s, h.b, None, "send_outreach",
                               {"campaign_id": CAMPAIGN, "enrolment_id": enrolment, "step_id": STEP},
                               automation=autopilot.MARKER)
    assert "proposal" in out, out
    h.s.execute(text("UPDATE aria_actions SET created_at = :t WHERE id = :i"),
                {"t": created.isoformat(), "i": out["proposal"]["id"]})
    h.s.commit()
    return out["proposal"]["id"]


def pace(h, record):
    d = doc(h)
    d[autopilot.PACE_KEY] = record
    h.s.execute(text("UPDATE business_settings SET settings = :s WHERE business_id = :b"), {"s": json.dumps(d), "b": A})
    h.s.commit()


def two_waiting_cards(h, monkeypatch, how="business"):
    """Switch on (the business switch, or an OUT-11 grant on CAMPAIGN); two waiting automatic cards (each younger than STRANDED_AFTER, so only the switch-off
    can clear them): `older` raised two minutes ago, `newer` raised 2 s ago."""
    if how == "business":
        on(h)
    else:
        from test_out29_autosend import earned
        from test_outreach_autopilot import versions
        earned(h)
        autopilot.grant(h.s, h.b, OWNER, CAMPAIGN, versions(h))
    clock(h, monkeypatch)
    other = recipients(h, 1)[0]
    second = h.s.execute(text("SELECT id FROM outreach_enrolments WHERE prospect_id = :p"), {"p": other}).scalar()
    h.s.rollback()
    older = automatic_card(h, ENROLMENT, NOW - timedelta(minutes=2))
    newer = automatic_card(h, second, NOW - timedelta(seconds=2))
    return older, newer


@pytest.mark.parametrize("how", ["business", "campaign"])
def test_an_ordinary_cooldown_after_a_claimed_send_does_not_spare_waiting_cards(h, monkeypatch, how):
    older, newer = two_waiting_cards(h, monkeypatch, how)
    pace(h, {"next_at": (NOW + timedelta(seconds=90)).isoformat(), "token": uuid.uuid4().hex,
             "reserved_at": (NOW - timedelta(seconds=30)).isoformat(),
             "last_claim_at": (NOW - timedelta(seconds=29)).isoformat()})
    if how == "business":
        autopilot.revoke_business(h.s, h.b, OWNER)
    else:
        autopilot.revoke(h.s, h.b, OWNER, CAMPAIGN)
    assert (status_of(h, older), status_of(h, newer)) == ("dismissed", "dismissed")


def test_an_unclaimed_reservation_spares_only_its_own_attempts_card(h, monkeypatch):
    """The in-flight attempt reserved 5 s ago and has not claimed: its card (raised after the reservation)
    is left for its approve to refuse; the card raised before it belongs to no live attempt."""
    older, newer = two_waiting_cards(h, monkeypatch)
    pace(h, {"next_at": (NOW + timedelta(seconds=100)).isoformat(), "token": uuid.uuid4().hex,
             "reserved_at": (NOW - timedelta(seconds=5)).isoformat(),
             "last_claim_at": (NOW - timedelta(minutes=10)).isoformat()})
    autopilot.revoke_business(h.s, h.b, OWNER)
    assert status_of(h, older) == "dismissed", "a reservation never spares every waiting card"
    assert status_of(h, newer) == "proposed", "the in-flight attempt's own card is left to it"


@pytest.mark.parametrize("claimed", [True, False])
def test_a_legacy_pace_record_without_reserved_at_does_not_spare_waiting_cards(h, monkeypatch, claimed):
    older, newer = two_waiting_cards(h, monkeypatch)
    record = {"next_at": (NOW + timedelta(seconds=90)).isoformat(), "token": uuid.uuid4().hex}
    if claimed:
        record["last_claim_at"] = (NOW - timedelta(seconds=29)).isoformat()
    pace(h, record)
    autopilot.revoke_business(h.s, h.b, OWNER)
    assert (status_of(h, older), status_of(h, newer)) == ("dismissed", "dismissed")
