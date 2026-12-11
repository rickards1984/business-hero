"""OUT-30 Codex code review 1 (audits/OUT-30-CODEX-CODE-REVIEW-1.md): one RED regression
test group per finding, written before the fix. Each fails on 529aa3d for exactly the
defect it names and passes once that defect is fixed.

  1. Today through the dashboard (build and the HTTP route): no KeyError; the sentence says "today".
  2. Two brands sharing one inbox: a campaign's headroom is its OWN brand's, as admission's is.
  3. The Today strip counts by acceptance date (D2), as Results do; admission keeps reservation dates.
  4. No acceptance timestamp, no "sent"; no provenance (NULL origin), no "sent" (D2).
  5. A paused campaign holding a legacy (OUT-11) grant is not in Coming up and takes no projected room.
  7. Coming up detail (A4/D3 "names on tap"): tenant-scoped, retention-aware, per recipient.
     (Finding 6 is frontend only: frontend/client/src/components/Out30Review1.test.tsx.)

Contract written here for finding 7 (the review names the behaviour; the ticket names no function):
  * outreach_dashboard.coming_up_detail(session, business, enrolment_id, moment=None) ->
      {"enrolment_id", "campaign_id", "step", "company", "role", "name", "email", "details_withheld"}
    past the prospect's retention date (or its unsent first-email deadline) name, email, company
    and role are None and details_withheld is True; another business's or an unknown enrolment
    is refused 404 (ActionRefused).
  * GET /v1/outreach/setup/today/coming-up/{enrolment_id} returns the same (owner and staff read it
    as they read /today; another business's id is 404).
"""
# ruff: noqa: F811 - pytest fixtures imported from the OUT-6 harness are parameters by design
import json
import uuid
from datetime import timedelta

import pytest
from sqlalchemy import text

from test_outreach_send import (  # noqa: F401 - fixtures are used by name
    A, BOX, BRAND, CAMPAIGN, EMAIL, ENROLMENT, NOW, OWNER, STAMP, add, database, h, real_aria_actions, sent_today,
    uid)
from test_out29_autosend import earned, on, recipients, second_campaign
from test_out30_limits import WORDS, campaign_cap, go, inbox, limits, of

from services import outreach_autopilot as autopilot
from services import outreach_dashboard as dash

pytestmark = pytest.mark.usefixtures("real_aria_actions")

TODAY, YESTERDAY = "2026-10-23", "2026-10-22"          # NOW is 12:00 UK on Friday 23 October 2026


def message(h, *, accepted_at, created_at=None, origin="live", state="accepted", kind="initial", mailbox=BOX):
    """One outbound outreach message of this business; returns (message id, prospect id)."""
    pid = uid("person-" + uuid.uuid4().hex)
    mid = add(h.s, "messages", campaign_id=CAMPAIGN, prospect_id=pid, mailbox_id=mailbox, direction="outbound",
              state=state, origin=origin, kind=kind, authority_snapshot=json.dumps({"user_id": OWNER}),
              accepted_at=accepted_at, created_at=created_at or STAMP)
    h.s.commit()
    return mid, pid


def client(h, monkeypatch, *routers):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlmodel import Session
    import auth
    from auth import get_user_business_context
    from db import get_session
    from rate_limiting import limiter
    monkeypatch.setattr(auth, "_load_business", lambda session, bid: h.b)
    monkeypatch.setattr(auth, "assert_feature_access", lambda business, feature, **kw: None)
    monkeypatch.setattr(limiter, "enabled", False)
    monkeypatch.setattr(dash, "now", lambda: NOW)
    app = FastAPI()
    for r in routers:
        app.include_router(r)
    app.dependency_overrides[get_user_business_context] = lambda: {"business_id": A, "user_id": OWNER}
    app.dependency_overrides[get_session] = lambda: Session(h.engine)
    return TestClient(app)


# ------------------------------------------------ finding 1: Today on the dashboard ---

def test_the_dashboard_answers_for_today_and_says_today(h):
    message(h, accepted_at=(NOW - timedelta(hours=1)).isoformat())
    message(h, accepted_at=(NOW - timedelta(days=2)).isoformat())
    out = dash.build(h.s, h.b, period="today", moment=NOW)
    h.s.rollback()
    shared = dash.counts(h.s, h.b, "today", NOW)
    assert (out["results"]["emails_sent"], out["results"]["contacted"]) == \
        (shared["emails_sent"], shared["people_contacted"]) == (1, 1)
    assert "today" in out["summary"]
    assert "this week" not in out["summary"] and "so far" not in out["summary"]


def test_the_dashboard_route_the_screen_calls_answers_for_today(h, monkeypatch):
    import outreach_dashboard_api as api
    message(h, accepted_at=(NOW - timedelta(hours=1)).isoformat())
    with client(h, monkeypatch, api.router) as c:
        seen = c.get("/v1/outreach/dashboard?period=today")
    assert seen.status_code == 200, seen.text
    body = seen.json()
    assert body["results"]["emails_sent"] == 1 and "today" in body["summary"]


# ------------------------------------------------ finding 2: headroom is the campaign's own brand's ---

@pytest.mark.parametrize("used_up, binding", [
    (dict(n=20), "brand_day"),                             # today's 20 gone
    (dict(n=440, day="2026-10-05"), "brand_month"),        # October's 20 x 22 gone, today untouched
])
def test_a_brand_that_has_used_its_allowance_has_no_room_even_on_an_inbox_another_brand_shares(
        h, monkeypatch, used_up, binding):
    on(h)
    inbox(h)                                               # warm-up 10, nothing sent today
    campaign_cap(h, CAMPAIGN, 20)                          # so the campaign's own limit is not what binds
    recipients(h, 15)
    other_brand = add(h.s, "brands", name="Other brand", version=1)
    other = add(h.s, "campaigns", brand_id=other_brand, mailbox_id=BOX, name="Other brand's", target_rules="{}",
                target_hash="o", sequence_version=1, version=1, status="ready", timezone="Europe/London",
                daily_cap=20)
    h.s.commit()
    sent_today(h, used_up["n"], BRAND, day=used_up.get("day", TODAY))   # on DEFAULT: only the brand's count moves
    today = limits().today(h.s, h.b, NOW)
    mine = of(today, "campaigns", "campaign_id", CAMPAIGN)
    assert (mine["headroom"], mine["binding"]) == (0, binding), \
        "the other brand's allowance on the shared inbox is not this campaign's"
    theirs = of(today, "campaigns", "campaign_id", other)
    assert theirs["headroom"] == 10, "the other brand still has its own day: the inbox's warm-up 10"
    sent, waiting, _ = go(h, monkeypatch, campaign=CAMPAIGN)
    assert sent == 0, "admission agrees: nothing goes for the exhausted brand"
    assert WORDS[binding] in (waiting or "")


# ------------------------------------------------ finding 3: the Today strip counts by acceptance ---

def test_reserved_yesterday_accepted_today_is_in_todays_strip_and_results_but_not_admissions_today(h):
    """D2: the UK date of ACCEPTANCE decides. Reserved at 23:58 on Thursday, accepted 00:01 Friday."""
    mid, _ = message(h, created_at="2026-10-22T22:58:00+00:00", accepted_at="2026-10-22T23:01:00+00:00")
    add(h.s, "usage_events", operation_key=f"late:{mid}", kind="outreach_emails_sent", quantity=1, state="committed",
        mailbox_id=BOX, local_send_date=YESTERDAY, message_id=mid, period_start=STAMP, period_end=STAMP)
    h.s.commit()
    shared = dash.counts(h.s, h.b, "today", NOW)
    assert shared["emails_sent"] == 1
    strip = dash.today(h.s, h.b, NOW)
    box = next(i for i in strip["inboxes"] if i["mailbox_id"] == BOX)
    assert box["sent_today"] == shared["emails_sent"] == strip["sent_today"], \
        "the per-inbox strip counts what was accepted today, as the total does"
    assert sum(i["sent_today"] for i in strip["inboxes"]) == strip["sent_today"]
    # Admission's own counters stay on the reservation date: yesterday's slot, not today's.
    from services import metering
    local = NOW.astimezone(dash._london())
    assert metering.cold_counts(h.s, str(h.b.id), mailbox_id=BOX, local=local)["inbox"] == 0
    h.s.rollback()
    assert of(limits().today(h.s, h.b, NOW), "inboxes", "mailbox_id", BOX)["cold_used"] == 0


def test_reserved_today_accepted_yesterday_is_not_in_todays_strip(h):
    """The mirror case: a usage row dated today whose acceptance was yesterday (UK) is yesterday's send."""
    mid, _ = message(h, accepted_at="2026-10-22T22:59:00+00:00")          # 23:59 UK on the 22nd
    add(h.s, "usage_events", operation_key=f"early:{mid}", kind="outreach_emails_sent", quantity=1, state="committed",
        mailbox_id=BOX, local_send_date=TODAY, message_id=mid, period_start=STAMP, period_end=STAMP)
    h.s.commit()
    strip = dash.today(h.s, h.b, NOW)
    box = next(i for i in strip["inboxes"] if i["mailbox_id"] == BOX)
    assert box["sent_today"] == strip["sent_today"] == dash.counts(h.s, h.b, "today", NOW)["emails_sent"] == 0


# ------------------------------------------------ finding 4: no evidence, no "sent" ---

@pytest.mark.parametrize("period", ["today", "week", "month", "all"])
def test_an_accepted_row_without_an_acceptance_time_is_not_sent_in_any_period(h, period):
    message(h, accepted_at=None, created_at=(NOW - timedelta(hours=1)).isoformat())
    got = dash.counts(h.s, h.b, period, NOW)
    assert (got["emails_sent"], got["people_contacted"]) == (0, 0), \
        "creation time is not the provider's acceptance (D2)"


def test_an_accepted_row_without_an_acceptance_time_is_not_sent_on_any_screen(h):
    message(h, accepted_at=None, created_at=(NOW - timedelta(hours=1)).isoformat())
    assert dash.today(h.s, h.b, NOW)["sent_today"] == 0
    h.s.rollback()
    week = dash.build(h.s, h.b, period="week", moment=NOW)["results"]
    assert (week["emails_sent"], week["contacted"]) == (0, 0)


@pytest.mark.parametrize("period", ["today", "week", "all"])
def test_a_message_with_no_recorded_origin_is_not_treated_as_live(h, period):
    message(h, accepted_at=(NOW - timedelta(hours=1)).isoformat(), origin=None)
    got = dash.counts(h.s, h.b, period, NOW)
    assert (got["emails_sent"], got["people_contacted"]) == (0, 0)


# ------------------------------------------------ finding 5: a paused campaign's old grant ---

def legacy_grants_one_paused(h):
    """Business switch OFF; two OUT-11 per-campaign grants on one inbox (warm-up 10). CAMPAIGN is then
    paused but keeps its grant (its version is unchanged, so the legacy check still passes)."""
    inbox(h)
    campaign_cap(h, CAMPAIGN, 20)
    recipients(h, 12)
    other, _ = second_campaign(h, mailbox=BOX, due=15, stop_seeded=False)
    for cid in (CAMPAIGN, other):
        earned(h, campaign=cid)
        autopilot.grant(h.s, h.b, OWNER, cid, {"version": 1, "sequence_version": 1})
    h.s.execute(text("UPDATE outreach_campaigns SET status = 'paused' WHERE id = :c"), {"c": CAMPAIGN})
    h.s.commit()
    assert autopilot.valid_grant(h.s, h.b, CAMPAIGN)[0], "fixture: the legacy grant still validates"
    h.s.rollback()
    return other


def test_a_paused_campaign_with_an_old_grant_is_not_coming_up(h):
    other = legacy_grants_one_paused(h)
    planned = autopilot.plan(h.s, h.b, NOW, limit=None)
    assert not any(p["campaign_id"] == CAMPAIGN for p in planned), "a paused campaign sends nothing"
    assert sum(p["when"] == "today" for p in planned) == 10, "the inbox's 10 all go to the campaign that can send"
    assert all(p["campaign_id"] == other for p in planned if p["when"] == "today")


def test_a_paused_campaign_with_an_old_grant_sends_nothing_and_coming_up_matches(h, monkeypatch):
    other = legacy_grants_one_paused(h)
    today_planned = sum(p["when"] == "today" for p in autopilot.plan(h.s, h.b, NOW, limit=None))
    before = h.s.execute(text("SELECT count(*) FROM outreach_messages WHERE campaign_id = :c AND "
                              "accepted_at >= :t"), {"c": CAMPAIGN, "t": STAMP}).scalar()
    h.s.rollback()
    sent, _, _ = go(h, monkeypatch)
    after = h.s.execute(text("SELECT count(*) FROM outreach_messages WHERE campaign_id = :c AND "
                             "accepted_at >= :t"), {"c": CAMPAIGN, "t": STAMP}).scalar()
    h.s.rollback()
    assert after == before, "run_due never sends from a paused campaign"
    assert sent == today_planned == 10
    assert other


# ------------------------------------------------ finding 7: names on tap ---

def detail(h, enrolment, moment=NOW):
    fn = getattr(dash, "coming_up_detail", None)
    assert fn is not None, "outreach_dashboard.coming_up_detail is missing (A4/D3: name and email on the detail call)"
    out = fn(h.s, h.b, enrolment, moment)
    h.s.rollback()
    return out


def coming_up_two_at_the_same_step(h):
    on(h)
    inbox(h)
    campaign_cap(h, CAMPAIGN, 20)
    made = recipients(h, 2)                                # copies of the seeded recipient, then stop the seed
    h.s.execute(text("UPDATE outreach_enrolments SET state = 'stopped' WHERE id = :e"), {"e": ENROLMENT})
    for pid, name in zip(made, ("Alex First", "Bea Second")):
        h.s.execute(text("UPDATE outreach_prospects SET name = :n WHERE id = :p"), {"n": name, "p": pid})
    h.s.commit()
    items = dash.today(h.s, h.b, NOW)["coming_up"]["items"]
    h.s.rollback()
    assert len(items) == 2 and items[0]["step"] == items[1]["step"]
    return made, items


def test_the_collapsed_list_has_no_names_and_each_row_opens_its_own_person(h):
    made, items = coming_up_two_at_the_same_step(h)
    shown = json.dumps(items)
    assert "Alex First" not in shown and "Bea Second" not in shown and "@example.invalid" not in shown
    seen = {}
    for i in items:
        d = detail(h, i["enrolment_id"])
        pid = h.s.execute(text("SELECT prospect_id FROM outreach_enrolments WHERE id = :e"),
                          {"e": i["enrolment_id"]}).scalar()
        address, name = h.s.execute(text("SELECT email, name FROM outreach_prospects WHERE id = :p"), {"p": pid}).one()
        h.s.rollback()
        assert (d["name"], d["email"], d["details_withheld"]) == (name, address, False)
        assert (d["enrolment_id"], d["step"]) == (i["enrolment_id"], i["step"])
        seen[i["enrolment_id"]] = (d["name"], d["email"])
    assert len(set(seen.values())) == 2, "two people at the same step open two different details"


def test_past_retention_the_detail_is_withheld(h):
    made, items = coming_up_two_at_the_same_step(h)
    h.s.execute(text("UPDATE outreach_prospects SET retention_due_at = :t WHERE id = :p"),
                {"t": (NOW - timedelta(minutes=1)).isoformat(), "p": made[0]})
    h.s.commit()
    enrolment = h.s.execute(text("SELECT id FROM outreach_enrolments WHERE prospect_id = :p"), {"p": made[0]}).scalar()
    h.s.rollback()
    d = detail(h, enrolment)
    assert d["details_withheld"] is True
    assert (d["name"], d["email"], d["company"], d["role"]) == (None, None, None, None)
    assert "Alex First" not in json.dumps(d) and "@example.invalid" not in json.dumps(d)


def test_another_businesss_or_an_unknown_enrolment_is_not_found(h):
    coming_up_two_at_the_same_step(h)
    for enrolment in (uid("foreign-enrolment"), str(uuid.uuid4())):
        fn = getattr(dash, "coming_up_detail", None)
        assert fn is not None, "outreach_dashboard.coming_up_detail is missing"
        with pytest.raises(Exception) as exc:
            fn(h.s, h.b, enrolment, NOW)
        h.s.rollback()
        assert getattr(exc.value, "status_code", None) == 404


def test_the_detail_route_the_row_calls(h, monkeypatch):
    import outreach_setup_api as api
    made, items = coming_up_two_at_the_same_step(h)
    monkeypatch.setattr(api.setup, "now", lambda: NOW, raising=False)
    with client(h, monkeypatch, api.router) as c:
        got = c.get(f"/v1/outreach/setup/today/coming-up/{items[0]['enrolment_id']}")
        foreign = c.get(f"/v1/outreach/setup/today/coming-up/{uid('foreign-enrolment')}")
    assert got.status_code == 200, got.text
    assert got.json()["email"].endswith("@example.invalid") and got.json()["email"] != EMAIL
    assert foreign.status_code == 404
