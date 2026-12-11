"""OUT-30 Parts A3-A4 (RED): one count of "sent" everywhere, a "Coming up" list that is
the scheduler's own order, and a today timeline made only of stored facts
(docs/OUT-30-TICKET.md A3, A4, D2, D3; tests 22-25).

Mike, 11 Dec 2026: Aria's home said 5 sent in the last week while Outreach said 15
this week, 1 person contacted, 26 contacted. He agreed D2 "across the board":
  * "emails sent" = outreach emails (first emails and follow-ups) the provider
    ACCEPTED, by the UK date of acceptance; the owner's replies to people are
    "replies you sent", never in "emails sent";
  * "people contacted" = people whose FIRST email was accepted in the period;
  * periods: today (UK date), week = the last 7 UK dates, month = from the 1st (UK), all.

Contract written here first:
  * outreach_dashboard.counts(session, business, period, moment, brand_id=None) ->
      {"emails_sent", "people_contacted", "replies_you_sent", "automatic"}
  * outreach_dashboard.build(...)["results"]["emails_sent"/"contacted"] and
    outreach_dashboard.today(...)["sent_today"] come from counts();
  * home_summary.outreach_last_7_days(session, business, now) == counts(..., "week", now);
  * outreach_autopilot.plan(session, business, moment, limit=10) -> [{"enrolment_id",
      "campaign_id", "company", "role", "step", "when": "today" | "waiting", "reason"}]
    in the order send_next/run_due will actually take them; no name or email;
  * outreach_dashboard.today(...)["timeline"] -> [{"kind", "at", "text"}], each from a stored row;
    research shown only when its last_summary_at is today (UK).
"""
# ruff: noqa: F811 - pytest fixtures imported from the OUT-6 harness are parameters by design
import json
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import text

from test_outreach_send import (  # noqa: F401 - fixtures are used by name
    A, B, BOX, BRAND, CAMPAIGN, EMAIL, ENROLMENT, NOW, OWNER, STAMP, STEP, add, database, h, real_aria_actions,
    uid)
from test_outreach_autopilot import clock
from test_out29_autosend import doc, on, recipients, second_campaign

from services import aria_actions
from services import outreach_autopilot as autopilot
from services import outreach_dashboard as dash

pytestmark = pytest.mark.usefixtures("real_aria_actions")

UTC = timezone.utc


# ------------------------------------------------------------- helpers ---

def sent(h, *, at, kind="initial", state="accepted", origin="live", prospect=None, campaign=CAMPAIGN,
         business=A, automatic=False, created=None):
    """One outbound outreach message. `at` is the provider's acceptance (UTC)."""
    snap = {"automation": "outreach_autopilot", "granted_by": OWNER} if automatic else {"user_id": OWNER}
    pid = prospect or uid("person-" + uuid.uuid4().hex)
    add(h.s, "messages", business_id=business, campaign_id=campaign, prospect_id=pid, mailbox_id=BOX,
        direction="outbound", state=state, origin=origin, kind=kind, authority_snapshot=json.dumps(snap),
        accepted_at=at.isoformat() if state == "accepted" else None,
        created_at=(created or at).isoformat())
    h.s.commit()
    return pid


def counts(h, period, moment=NOW, brand_id=None):
    return dash.counts(h.s, h.b, period, moment, brand_id=brand_id)


# ------------------------------------------------ A3 definitions: test 22 ---

def test_the_acceptance_time_decides_the_day_not_when_it_was_claimed(h):
    # Claimed at 23:58 UK on Thursday 22nd, accepted at 00:01 UK on Friday 23rd (BST = UTC+1).
    sent(h, created=datetime(2026, 10, 22, 22, 58, tzinfo=UTC), at=datetime(2026, 10, 22, 23, 1, tzinfo=UTC))
    assert counts(h, "today")["emails_sent"] == 1


def test_a_minute_before_uk_midnight_is_yesterday(h):
    sent(h, at=datetime(2026, 10, 22, 22, 59, tzinfo=UTC))          # 23:59 UK on the 22nd
    assert counts(h, "today")["emails_sent"] == 0
    assert counts(h, "week")["emails_sent"] == 1


def test_the_last_seven_uk_dates_across_the_clocks_going_back(h):
    """Clocks go back on Sunday 25 Oct 2026. From Wednesday 28th, the week starts 00:00 UK on Thursday 22nd,
    which is 23:00 UTC on the 21st (BST)."""
    moment = datetime(2026, 10, 28, 12, tzinfo=UTC)
    sent(h, at=datetime(2026, 10, 21, 23, 30, tzinfo=UTC))           # 00:30 UK on the 22nd: in
    sent(h, at=datetime(2026, 10, 21, 22, 30, tzinfo=UTC))           # 23:30 UK on the 21st: out
    assert counts(h, "week", moment)["emails_sent"] == 1


def test_uk_midnight_after_the_clocks_go_back_is_utc_midnight(h):
    moment = datetime(2026, 10, 28, 12, tzinfo=UTC)                  # GMT now
    sent(h, at=datetime(2026, 10, 27, 23, 59, tzinfo=UTC))           # 23:59 UK on the 27th
    sent(h, at=datetime(2026, 10, 28, 0, 1, tzinfo=UTC))             # 00:01 UK on the 28th
    assert counts(h, "today", moment)["emails_sent"] == 1


def test_two_emails_to_one_person_in_the_period_are_two_sent_one_contacted(h):
    person = sent(h, at=NOW - timedelta(days=2))
    sent(h, at=NOW - timedelta(hours=1), kind="follow_up", prospect=person)
    week = counts(h, "week")
    assert (week["emails_sent"], week["people_contacted"]) == (2, 1)


def test_a_follow_up_in_the_period_is_sent_but_its_person_was_contacted_earlier(h):
    person = sent(h, at=NOW - timedelta(days=20))
    sent(h, at=NOW - timedelta(hours=1), kind="follow_up", prospect=person)
    week = counts(h, "week")
    assert (week["emails_sent"], week["people_contacted"]) == (1, 0)
    assert counts(h, "all")["people_contacted"] == 1


@pytest.mark.parametrize("change", [dict(origin="imported"), dict(state="failed"), dict(state="unknown"),
                                    dict(state="definitely_not_accepted")])
def test_imported_failed_and_unknown_emails_are_not_sent(h, change):
    sent(h, at=NOW - timedelta(hours=1), **change)
    today = counts(h, "today")
    assert (today["emails_sent"], today["people_contacted"]) == (0, 0)


def test_the_owners_replies_are_counted_apart(h):
    sent(h, at=NOW - timedelta(hours=1), kind="bespoke")
    today = counts(h, "today")
    assert (today["emails_sent"], today["replies_you_sent"], today["people_contacted"]) == (0, 1, 0)


def test_automatic_is_a_detail_of_sent_not_a_separate_count(h):
    for _ in range(3):
        sent(h, at=NOW - timedelta(days=1))
    for _ in range(5):
        sent(h, at=NOW - timedelta(days=2), automatic=True)
    week = counts(h, "week")
    assert (week["emails_sent"], week["automatic"]) == (8, 5)


def test_the_month_starts_on_the_first_uk(h):
    sent(h, at=datetime(2026, 9, 30, 23, 30, tzinfo=UTC))            # 00:30 UK on 1 October (BST)
    sent(h, at=datetime(2026, 9, 30, 22, 30, tzinfo=UTC))            # 23:30 UK on 30 September
    assert counts(h, "month")["emails_sent"] == 1


def test_a_brand_filter_counts_that_brand_only(h):
    other_brand = add(h.s, "brands", name="Other brand", version=1)
    other = add(h.s, "campaigns", brand_id=other_brand, mailbox_id=BOX, name="Other", target_rules="{}",
                target_hash="o", sequence_version=1, version=1, status="ready", timezone="Europe/London", daily_cap=20)
    h.s.commit()
    sent(h, at=NOW - timedelta(hours=1))
    sent(h, at=NOW - timedelta(hours=1), campaign=other)
    assert counts(h, "today")["emails_sent"] == 2
    assert counts(h, "today", brand_id=BRAND)["emails_sent"] == 1
    assert counts(h, "today", brand_id=other_brand)["emails_sent"] == 1


def test_another_businesss_emails_are_never_counted(h):
    sent(h, at=NOW - timedelta(hours=1), business=B, campaign=uid("foreign-campaign"))
    assert counts(h, "all") == {"emails_sent": 0, "people_contacted": 0, "replies_you_sent": 0, "automatic": 0}


# ------------------------------------------------ A3 one source: test 23 ---

def test_every_screen_and_aria_give_the_same_numbers(h):
    from services import home_summary
    for _ in range(3):
        sent(h, at=NOW - timedelta(days=1))
    for _ in range(5):
        sent(h, at=NOW - timedelta(hours=2), automatic=True)
    sent(h, at=NOW - timedelta(hours=1), kind="bespoke")
    week, today = counts(h, "week"), counts(h, "today")
    built = dash.build(h.s, h.b, period="week", moment=NOW)["results"]
    assert (built["emails_sent"], built["contacted"]) == (week["emails_sent"], week["people_contacted"]) == (8, 8)
    assert dash.today(h.s, h.b, NOW)["sent_today"] == today["emails_sent"] == 5
    assert home_summary.outreach_last_7_days(h.s, h.b, NOW) == week


def test_arias_outreach_tool_reads_the_same_numbers(h, monkeypatch):
    import assistant_tools
    for _ in range(2):
        sent(h, at=NOW - timedelta(days=1))
    sent(h, at=NOW - timedelta(hours=1), kind="bespoke")
    monkeypatch.setattr(dash, "_session_and_business", lambda business_id: (h.s, h.b))
    monkeypatch.setattr(dash, "now", lambda: NOW)
    out = assistant_tools.execute_tool("get_outreach_dashboard", {"period": "week"}, A)
    week = counts(h, "week")
    assert out["results"]["emails_sent"] == week["emails_sent"] == 2
    assert out["results"]["contacted"] == week["people_contacted"] == 2


# ------------------------------------------------ A4 Coming up: test 24 ---

def campaigns_in_opposing_order(h):
    """Two automatic campaigns whose earliest due dates oppose their id order, plus a running one."""
    on(h)
    h.s.execute(text("UPDATE outreach_mailboxes SET warmup_stage = 10, sending_days = 6, daily_cap = 20"))
    h.s.execute(text("UPDATE outreach_campaigns SET daily_cap = 20"))
    h.s.commit()
    recipients(h, 3)
    other, _ = second_campaign(h, mailbox=BOX, due=3, stop_seeded=False)
    running, _ = second_campaign(h, mailbox=BOX, due=2, stop_seeded=False)
    h.s.execute(text("UPDATE outreach_campaigns SET status = 'running' WHERE id = :c"), {"c": running})
    first, last = sorted([CAMPAIGN, other])
    # The campaign that sorts LAST has the OLDEST due recipients.
    h.s.execute(text("UPDATE outreach_enrolments SET next_due_at = :t WHERE campaign_id = :c"),
                {"t": (NOW - timedelta(days=30)).isoformat(), "c": last})
    h.s.execute(text("UPDATE outreach_enrolments SET next_due_at = :t WHERE campaign_id = :c"),
                {"t": (NOW - timedelta(days=1)).isoformat(), "c": first})
    h.s.commit()
    return first, last, running


def test_coming_up_is_the_order_the_sender_actually_takes(h, monkeypatch):
    campaigns_in_opposing_order(h)
    planned = autopilot.plan(h.s, h.b, NOW, limit=10)
    assert all(p["when"] == "today" for p in planned[:8])
    at = clock(h, monkeypatch)
    taken = []
    for _ in range(8):
        out = autopilot.run_due(h.s, moment=at[0])
        assert out, "something was due"
        taken.append(json.loads(h.s.execute(text("SELECT payload FROM aria_actions WHERE id = :i"),
                                            {"i": out[0]}).scalar())["enrolment_id"])
        h.s.rollback()
        at[0] += timedelta(seconds=121)
    assert [p["enrolment_id"] for p in planned[:8]] == taken


def test_coming_up_stops_at_a_campaigns_limit_and_says_why(h):
    first, last, running = campaigns_in_opposing_order(h)
    h.s.execute(text("UPDATE outreach_campaigns SET daily_cap = 1 WHERE id = :c"), {"c": first})
    h.s.commit()
    planned = autopilot.plan(h.s, h.b, NOW, limit=10)
    from_first = [p for p in planned if p["campaign_id"] == first]
    assert [p["when"] for p in from_first] == ["today"] + ["waiting"] * (len(from_first) - 1)
    assert all("campaign" in p["reason"] for p in from_first[1:])
    assert "tomorrow" in from_first[1]["reason"], "a daily limit waits for tomorrow's room"
    today_planned = sum(p["when"] == "today" for p in planned)
    from test_out30_limits import go
    import pytest as _p
    mp = _p.MonkeyPatch()
    try:
        assert go(h, mp)[0] == today_planned, "what the plan calls 'today' is what the sender actually sends"
    finally:
        mp.undo()


def test_coming_up_shares_the_brands_day_between_inboxes(h):
    from test_out30_limits import inbox, brand_cap
    from test_outreach_send import DEFAULT
    on(h)
    inbox(h)
    inbox(h, DEFAULT, new=True)
    recipients(h, 5)
    second_campaign(h, mailbox=DEFAULT, due=5, stop_seeded=False)
    brand_cap(h, 3)
    planned = autopilot.plan(h.s, h.b, NOW, limit=10)
    assert sum(p["when"] == "today" for p in planned) == 3
    assert all("brand" in p["reason"] for p in planned if p["when"] == "waiting")


def test_a_monthly_or_held_reason_never_promises_tomorrow(h):
    from test_outreach_send import sent_today
    on(h)
    h.s.execute(text("UPDATE outreach_mailboxes SET warmup_stage = 10, sending_days = 6"))
    h.s.commit()
    recipients(h, 3)
    sent_today(h, 440, BRAND, day="2026-10-05")                    # October's 440 used up
    planned = autopilot.plan(h.s, h.b, NOW, limit=10)
    assert planned and all(p["when"] == "waiting" for p in planned)
    assert all("month" in p["reason"] and "tomorrow" not in p["reason"] for p in planned)


def test_coming_up_never_shows_a_name_an_address_or_anyone_it_cannot_send_to(h):
    on(h)
    made = recipients(h, 3)
    # An opt-out recorded by address only: the enrolment is still 'active' (ignoring suppression would show it).
    address = h.s.execute(text("SELECT email FROM outreach_prospects WHERE id = :p"), {"p": made[0]}).scalar()
    add(h.s, "suppressions", key_type="email", key_digest=h.m.suppression_digest(A, "email", address),
        digest_version=1, reason="manual_opt_out", suppressed_at=STAMP)
    h.s.commit()
    aria_actions.propose(h.s, h.b, OWNER, "send_outreach",
                         {"campaign_id": CAMPAIGN, "enrolment_id": ENROLMENT, "step_id": STEP})
    planned = autopilot.plan(h.s, h.b, NOW, limit=10)
    shown = json.dumps(planned)
    assert EMAIL not in shown and '"name"' not in shown and '"email"' not in shown
    ids = {p["enrolment_id"] for p in planned}
    assert ENROLMENT not in ids, "an enrolment with an open card is not coming up again"
    opted_out = h.s.execute(text("SELECT id FROM outreach_enrolments WHERE prospect_id = :p"), {"p": made[0]}).scalar()
    h.s.rollback()
    assert opted_out not in ids
    assert not any(p["campaign_id"] == uid("foreign-campaign") for p in planned)
    assert {"company", "role", "step"} <= set(planned[0])


def test_coming_up_shows_ten_then_counts_the_rest(h):
    """D3: at most 10 shown; then "N more due today" and "N waiting for the next weekday"."""
    on(h)
    h.s.execute(text("UPDATE outreach_mailboxes SET warmup_stage = 10, sending_days = 6, daily_cap = 20"))
    h.s.execute(text("UPDATE outreach_campaigns SET daily_cap = 20"))
    h.s.commit()
    recipients(h, 15)                                                 # 16 due, room 10
    up = dash.today(h.s, h.b, NOW)["coming_up"]
    assert len(up["items"]) == 10 and all(i["when"] == "today" for i in up["items"])
    assert (up["more_today"], up["waiting"]) == (0, 6)
    h.s.execute(text("UPDATE outreach_settings SET business_daily_cap = 20"))
    h.s.execute(text("UPDATE outreach_mailboxes SET daily_cap = 12"))
    h.s.execute(text("UPDATE outreach_mailboxes SET warmup_stage = 20, sending_days = 12, health_reviewed_at = :t"),
                {"t": STAMP})
    h.s.commit()
    up = dash.today(h.s, h.b, NOW)["coming_up"]
    assert (len(up["items"]), up["more_today"], up["waiting"]) == (10, 2, 4)
    assert not any(":" in str(i.get("when")) for i in up["items"]), "no guessed clock times"


def test_coming_up_is_empty_while_automatic_sending_is_off(h):
    recipients(h, 3)
    assert autopilot.plan(h.s, h.b, NOW, limit=10) == []


# ------------------------------------------------ A4 the timeline: test 25 ---

def research(h, **cfg):
    d = doc(h)
    d["outreach_research"] = dict(d.get("outreach_research") or {}, **cfg)
    h.s.execute(text("UPDATE business_settings SET settings = :s WHERE business_id = :b"), {"s": json.dumps(d), "b": A})
    h.s.commit()


def timeline(h, moment=NOW):
    return dash.today(h.s, h.b, moment)["timeline"]


def test_todays_research_is_shown_verbatim_with_its_time(h):
    research(h, last_run="2026-10-23", summary="I found 4 new contacts for Synthetic Ltd.",
             last_summary_at=(NOW - timedelta(hours=3)).isoformat())
    lines = [t for t in timeline(h) if t["kind"] == "research"]
    assert len(lines) == 1 and "I found 4 new contacts for Synthetic Ltd." in lines[0]["text"]
    assert lines[0]["at"] == (NOW - timedelta(hours=3)).isoformat()


def test_a_crash_after_research_claimed_today_never_shows_yesterdays_results(h):
    research(h, last_run="2026-10-23", summary="I found 9 new contacts yesterday.",
             last_summary_at=(NOW - timedelta(days=1)).isoformat())
    lines = [t for t in timeline(h) if t["kind"] == "research"]
    assert len(lines) == 1 and "9" not in lines[0]["text"] and "no results recorded yet" in lines[0]["text"]


def test_no_research_today_says_so(h):
    research(h, last_run="2026-10-22", summary="Old.", last_summary_at=(NOW - timedelta(days=1)).isoformat())
    lines = [t for t in timeline(h) if t["kind"] == "research"]
    assert [t["text"] for t in lines] == ["No research today"]


def test_two_audiences_today_show_only_the_latest_with_its_time(h):
    research(h, last_run="2026-10-23", summary="First audience: 2 kept.",
             last_summary_at=(NOW - timedelta(hours=3)).isoformat())
    research(h, summary="Second audience: 5 kept.", last_summary_at=(NOW - timedelta(hours=1)).isoformat())
    lines = [t for t in timeline(h) if t["kind"] == "research"]
    assert len(lines) == 1 and "Second audience" in lines[0]["text"] and "First" not in lines[0]["text"]
    assert lines[0]["at"] == (NOW - timedelta(hours=1)).isoformat()


def test_todays_sends_in_the_timeline_match_the_shared_count(h):
    for _ in range(2):
        sent(h, at=NOW - timedelta(hours=1), automatic=True)
    sent(h, at=NOW - timedelta(hours=2))
    lines = [t for t in timeline(h) if t["kind"] == "sent"]
    assert len(lines) == 1 and (lines[0]["count"], lines[0]["automatic"]) == (3, 2)
    assert lines[0]["count"] == counts(h, "today")["emails_sent"]


def test_a_warm_up_step_today_and_replies_received_today_appear(h):
    d = doc(h)
    d["outreach_warmup_log"] = {BOX: [{"to": 10, "at": (NOW - timedelta(hours=4)).isoformat()},
                                      {"to": 5, "at": (NOW - timedelta(days=9)).isoformat()}]}
    h.s.execute(text("UPDATE business_settings SET settings = :s WHERE business_id = :b"), {"s": json.dumps(d), "b": A})
    h.s.commit()
    person = sent(h, at=NOW - timedelta(days=2))
    add(h.s, "replies", prospect_id=person, category="interested", resolution="pending",
        received_at=(NOW - timedelta(hours=2)).isoformat())
    add(h.s, "replies", prospect_id=person, category="interested", resolution="pending",
        received_at=(NOW - timedelta(days=1)).isoformat())
    h.s.commit()
    lines = timeline(h)
    steps = [t for t in lines if t["kind"] == "warmup"]
    assert len(steps) == 1 and "10" in steps[0]["text"], "only today's step"
    replies = [t for t in lines if t["kind"] == "replies"]
    assert len(replies) == 1 and replies[0]["count"] == 1, "only today's reply"


def test_research_at_uk_midnight_belongs_to_the_right_day(h):
    research(h, last_run="2026-10-23", summary="Late run.",
             last_summary_at=datetime(2026, 10, 22, 22, 59, tzinfo=UTC).isoformat())   # 23:59 UK on the 22nd
    assert [t["text"] for t in timeline(h) if t["kind"] == "research"] != []
    assert all("Late run." not in t["text"] for t in timeline(h) if t["kind"] == "research")


def test_another_businesss_research_and_sends_never_appear(h):
    h.s.execute(text("INSERT INTO business_settings (business_id, settings) VALUES (:b, :s)"),
                {"b": B, "s": json.dumps({"outreach_research": {
                    "last_run": "2026-10-23", "summary": "FOREIGN SECRET", "last_summary_at": NOW.isoformat()}})})
    h.s.commit()
    sent(h, at=NOW - timedelta(hours=1), business=B, campaign=uid("foreign-campaign"))
    shown = json.dumps(timeline(h))
    assert "FOREIGN SECRET" not in shown
    assert all(t["kind"] != "sent" for t in timeline(h))
