"""OUT-29 Part A — the warm-up ladder, no hidden caps, clear refusals
(docs/OUT-29-TICKET.md A1, A2, A6, R1–R3). RED: sending limits.

Mike, 10 Dec 2026: 5 a day, then 10, then 20, climbing by itself; then the
owner may choose 30 or 40 per inbox. Production on 10 Dec: MSC ops@ at stage
10 after 9 sending days still sent 5 (its own cap of 5, set by the wizard),
and nothing could ever move an inbox to 20.

Tests first. Synthetic SQLite on the OUT-6 harness (fake provider, pinned
clock Friday 23 Oct 2026 12:00 UK), the real send path, no network.
"""
# ruff: noqa: F811 - pytest fixtures imported from the OUT-6 harness are parameters by design
import importlib
import json
from datetime import timedelta

import pytest
from sqlalchemy import text

from test_outreach_send import (  # noqa: F401 - fixtures are used by name
    A, BOX, CAMPAIGN, NOW, OWNER, STAMP, add, approve, database, h, propose, real_aria_actions)
from test_outreach_boost import history, mock_now, replies
from test_outreach_setup import db  # noqa: F401 - the setup harness, for the real wizard path

from test_outreach_send import FOREIGN
from services import metering

# Every send and refusal here goes through the REAL services.aria_actions path
# (Codex review 1, finding 12), not the harness's LocalActions.
pytestmark = pytest.mark.usefixtures("real_aria_actions")

GENERIC = "Outreach is not currently eligible"
PASS = {"domain_control": True, "spf": "pass", "dkim": "pass", "dmarc": "pass", "from_aligned": True}


def warmup():
    return importlib.import_module("services.outreach_warmup")


def box(h):
    row = h.s.execute(text("SELECT * FROM outreach_mailboxes WHERE mailbox_id = :m"), {"m": BOX}).mappings().one()
    h.s.rollback()
    return dict(row)


def inbox(h, **fields):
    """The campaign inbox with its own limit and the campaign's at 20 (no
    extra limit) unless a test says otherwise."""
    fields.setdefault("daily_cap", 20)
    h.s.execute(text("UPDATE outreach_mailboxes SET " + ", ".join(f"{k} = :{k}" for k in fields)
                     + " WHERE mailbox_id = :m"), {**fields, "m": BOX})
    h.s.execute(text("UPDATE outreach_campaigns SET daily_cap = 20 WHERE id = :c"), {"c": CAMPAIGN})
    h.s.commit()


def daily_pass(h, moment=NOW):
    """Today's passing daily check, through the real setup path."""
    from services import outreach_setup as setup
    with mock_now(moment):
        setup._apply_health(h.s, A, box(h), {"status": "pass", "evidence": dict(PASS), "advice": []},
                            moment, daily=True)
        h.s.commit()


def log(h):
    doc = json.loads(h.s.execute(text("SELECT settings FROM business_settings WHERE business_id = :b"),
                                 {"b": A}).scalar() or "{}")
    h.s.rollback()
    return (doc.get("outreach_warmup_log") or {}).get(BOX, [])


def sent_on_box(h, n):
    """n cold emails already sent today from the campaign inbox, by another
    brand's campaign, so only the inbox's own limit is used up."""
    other = add(h.s, "campaigns", brand_id=add(h.s, "brands", name="Other brand", version=1), mailbox_id=BOX,
                name="Other", target_rules="{}", target_hash="other", sequence_version=1, version=1,
                status="ready", timezone="Europe/London", daily_cap=20)
    for i in range(n):
        message = add(h.s, "messages", campaign_id=other, mailbox_id=BOX, direction="outbound",
                      state="accepted", kind="initial")
        add(h.s, "usage_events", operation_key=f"today:{i}", kind="outreach_emails_sent", quantity=1,
            state="committed", mailbox_id=BOX, local_send_date="2026-10-23", message_id=message,
            period_start=STAMP, period_end=STAMP)
    h.s.commit()


def refusal(h):
    """The message the owner sees: from preparing the card, or approving it."""
    from services import aria_actions
    from test_outreach_send import ENROLMENT, STEP
    made = h.a.propose(h.s, h.b, OWNER, "send_outreach",
                       {"campaign_id": CAMPAIGN, "enrolment_id": ENROLMENT, "step_id": STEP},
                       owner_name="Owner")
    if "error" in made:
        return made["error"]
    with pytest.raises(aria_actions.ActionRefused) as exc:
        approve(h, made["proposal"])
    assert not h.p.sends
    return exc.value.detail


# ------------------------------------------------------------ A1 the ladder ---

@pytest.mark.parametrize("days, stage, cap", [(0, 5, 5), (4, 5, 5), (5, 10, 10), (9, 10, 10)])
def test_the_first_two_steps_follow_sending_days(h, days, stage, cap):
    """R1: 5 a day for the first 5 sending days, then 10 (as today)."""
    inbox(h, sending_days=days, warmup_stage=stage)
    assert metering.mailbox_daily_cap(box(h)) == cap


def test_a_clean_inbox_steps_up_to_twenty_at_its_daily_check(h):
    """A1/R2: 10 sending days and a clean record → 20, by itself, logged once."""
    inbox(h, sending_days=10, warmup_stage=10)
    history(h, 60, days=14)
    daily_pass(h)
    row = box(h)
    assert row["warmup_stage"] == 20 and row["health_reviewed_at"] is not None
    assert row["health_reviewed_by"] is None        # an automatic step, not an owner's review
    assert metering.mailbox_daily_cap(row) == 20
    assert [e["to"] for e in log(h)] == [20]
    daily_pass(h, NOW + timedelta(days=3))           # Monday's check: no second step, no second entry
    assert box(h)["warmup_stage"] == 20 and len(log(h)) == 1


@pytest.mark.parametrize("recent", ["none", "old_only", "nineteen"])
def test_no_recent_sending_is_not_a_clean_record(h, recent):
    """Codex reviews 1 and 2, finding 8/4: ten sending days long ago and little
    or nothing sent in the last 14 days proves nothing; it must have sent at
    least 20 cold emails in the last 14 UK days to step up."""
    inbox(h, sending_days=10, warmup_stage=10)
    if recent == "old_only":
        history_before(h, 60, ending_days_ago=20)
    elif recent == "nineteen":
        history(h, 19, days=14)
    daily_pass(h)
    assert box(h)["warmup_stage"] == 10 and log(h) == []
    assert any("20 cold emails" in u for u in warmup().status(h.s, A, BOX, NOW)["unmet"])


def test_another_businesss_inbox_is_never_stepped_or_read(h):
    """Codex reviews 2 and 3: B's inbox qualifies (12 sending days, 30 clean
    cold emails in 14 days). Asked as A: a 404 and nothing of B's changes.
    Asked as B: it steps up (the control)."""
    from services import aria_actions
    from out29_second_business import seed_b
    b = seed_b(h)
    h.s.execute(text("UPDATE outreach_mailboxes SET warmup_stage = 10, sending_days = 12, daily_cap = 20 "
                     "WHERE business_id = :b"), {"b": b.business.id})
    for i in range(30):
        message = add(h.s, "messages", business_id=b.business.id, campaign_id=b.campaign, mailbox_id=FOREIGN,
                      prospect_id=b.prospect, direction="outbound", state="accepted", kind="initial")
        when = (NOW - timedelta(days=1 + i % 13)).astimezone(metering.LONDON).date().isoformat()
        add(h.s, "usage_events", business_id=b.business.id, operation_key=f"b:{i}", kind="outreach_emails_sent",
            quantity=1, state="committed", mailbox_id=FOREIGN, local_send_date=when, message_id=message,
            period_start=STAMP, period_end=STAMP)
    h.s.commit()
    before = h.s.execute(text("SELECT settings FROM business_settings WHERE business_id = :b"), {"b": b.business.id}).scalar()
    h.s.rollback()
    for call in (lambda: warmup().step(h.s, A, FOREIGN, NOW), lambda: warmup().status(h.s, A, FOREIGN, NOW)):
        with pytest.raises(aria_actions.ActionRefused) as exc:
            call()
        h.s.rollback()
        assert exc.value.status_code == 404
    stage = h.s.execute(text("SELECT warmup_stage FROM outreach_mailboxes WHERE business_id = :b"), {"b": b.business.id}).scalar()
    after = h.s.execute(text("SELECT settings FROM business_settings WHERE business_id = :b"), {"b": b.business.id}).scalar()
    h.s.rollback()
    assert stage == 10 and after == before
    out = warmup().step(h.s, b.business.id, FOREIGN, NOW)
    h.s.commit()
    assert out["stepped"] is True


def test_nine_sending_days_is_not_enough(h):
    inbox(h, sending_days=9, warmup_stage=10)
    history(h, 60, days=14)
    daily_pass(h)
    assert box(h)["warmup_stage"] == 10 and log(h) == []


@pytest.mark.parametrize("problem", ["bounces", "complaint", "failed_check"])
def test_a_poor_record_holds_the_inbox_at_ten_and_says_why(h, problem):
    """R2: bounces at 2% or more, any complaint, or a failed daily check in the
    last 14 days."""
    inbox(h, sending_days=12, warmup_stage=10)
    history(h, 50, days=14)
    if problem == "bounces":
        replies(h, "bounce", 1)                       # 1 of 50 = 2%: not under 2%
    elif problem == "complaint":
        replies(h, "complaint", 1)
    else:
        from services import outreach_boost
        outreach_boost.record_check(h.s, A, BOX, NOW - timedelta(days=4), passed=False)
        h.s.commit()
    daily_pass(h)
    assert box(h)["warmup_stage"] == 10
    status = warmup().status(h.s, A, BOX, NOW)
    assert status["stage"] == 10 and status["unmet"]
    word = {"bounces": "Bounces", "complaint": "complaint", "failed_check": "check"}[problem]
    assert any(word.lower() in u.lower() for u in status["unmet"])


def test_unsubscribes_alone_never_hold_the_warm_up(h):
    """Unsubscribes are a normal part of cold email; the boost (30+) still
    measures them, the warm-up to 20 does not."""
    inbox(h, sending_days=10, warmup_stage=10)
    history(h, 40, days=14)
    replies(h, "unsubscribe", 2)
    daily_pass(h)
    assert box(h)["warmup_stage"] == 20


def test_a_paused_inbox_never_steps_up(h):
    inbox(h, sending_days=10, warmup_stage=10)
    history(h, 60, days=14)
    h.s.execute(text("UPDATE outreach_mailboxes SET pause_reason = 'Owner paused' WHERE mailbox_id = :m"), {"m": BOX})
    h.s.commit()
    out = warmup().step(h.s, A, BOX, NOW)
    h.s.commit()
    assert out["stepped"] is False and box(h)["warmup_stage"] == 10


def stepped_to_twenty(h):
    inbox(h, sending_days=10, warmup_stage=10)
    history(h, 60, days=14)
    daily_pass(h)


def test_twenty_reached_by_itself_sends_the_twentieth(h):
    """A1: no by-hand review is needed at 20."""
    stepped_to_twenty(h)
    sent_on_box(h, 19)
    approve(h, propose(h))
    assert len(h.p.sends) == 1


def test_twenty_reached_by_itself_refuses_the_twenty_first_with_its_reason(h):
    stepped_to_twenty(h)
    sent_on_box(h, 20)
    detail = refusal(h)
    assert "20" in detail and "warm-up" in detail.lower() and GENERIC not in detail


def test_status_reports_the_limit_what_sets_it_and_the_next_step(h):
    inbox(h, sending_days=7, warmup_stage=10)
    s = warmup().status(h.s, A, BOX, NOW)
    assert s["stage"] == 10 and s["limit"] == 10 and s["binding"] == "warm-up"
    assert s["next"] == {"stage": 20, "sending_days_to_go": 3}


# --------------------------------------------------------- R3 the boost ---

def history_before(h, n, *, ending_days_ago, days=14):
    """n cold emails from the campaign inbox on the `days` UK days ending
    `ending_days_ago` days before NOW."""
    others = add(h.s, "prospects", email_key="older-" + str(n))
    for i in range(n):
        when = (NOW - timedelta(days=ending_days_ago + i % days)).astimezone(metering.LONDON).date().isoformat()
        message = add(h.s, "messages", campaign_id=CAMPAIGN, mailbox_id=BOX, prospect_id=others,
                      direction="outbound", state="accepted", kind="initial")
        add(h.s, "usage_events", operation_key=f"older:{i}:{message}", kind="outreach_emails_sent", quantity=1,
            state="committed", mailbox_id=BOX, local_send_date=when, message_id=message,
            period_start=STAMP, period_end=STAMP)
    h.s.commit()


def test_an_automatic_twenty_counts_towards_the_boost(h):
    """R3: the OUT-19 G boost is unchanged (28 days and 200 clean cold emails
    at 20, approved by Mike on 30 Oct), counted from the day the inbox reached
    20 by itself: no owner's review is needed."""
    from services import outreach_boost
    inbox(h, sending_days=10, warmup_stage=10)
    history_before(h, 30, ending_days_ago=30)
    daily_pass(h, NOW - timedelta(days=29))
    reached = box(h)["health_reviewed_at"]
    assert box(h)["warmup_stage"] == 20 and box(h)["health_reviewed_by"] is None
    history(h, 200)
    replies(h, "interested")
    # Today's passing check (Codex review 1, finding 7), keeping the day it reached 20.
    h.s.execute(text("UPDATE outreach_mailboxes SET health_checked_at = :t WHERE mailbox_id = :m"),
                {"t": STAMP, "m": BOX})
    h.s.commit()
    assert box(h)["health_reviewed_at"] == reached
    check = outreach_boost.eligibility(h.s, A, BOX, NOW)
    assert check["eligible"], check["unmet"]
    h.s.execute(text("UPDATE outreach_mailboxes SET health_checked_at = :t WHERE mailbox_id = :m"),
                {"t": (NOW - timedelta(days=2)).isoformat(), "m": BOX})
    h.s.commit()
    early = outreach_boost.eligibility(h.s, A, BOX, NOW - timedelta(days=2))
    assert not early["eligible"] and any("28 days" in u for u in early["unmet"]), early["unmet"]


# --------------------------------------------------------- A2 hidden caps ---

def test_the_owners_own_lower_limit_still_binds_and_says_so(h):
    inbox(h, sending_days=9, warmup_stage=10, daily_cap=5)
    assert metering.mailbox_daily_cap(box(h)) == 5
    s = warmup().status(h.s, A, BOX, NOW)
    assert s["limit"] == 5 and s["binding"] == "your limit"
    sent_on_box(h, 5)
    detail = refusal(h)
    assert "5" in detail and "your limit" in detail.lower()


def test_registering_an_inbox_without_a_limit_leaves_it_to_the_warm_up(h, monkeypatch):
    from services import outreach_setup as setup
    monkeypatch.setattr(setup, "_authority", lambda *a, **k: None)
    h.s.execute(text("DELETE FROM outreach_mailboxes WHERE mailbox_id = :m"), {"m": BOX})
    h.s.commit()
    setup.register_mailbox(h.s, h.b, OWNER, {"mailbox_id": BOX})
    assert box(h)["daily_cap"] == 20 and box(h)["warmup_stage"] == 5


def test_a_new_campaign_without_a_limit_gets_twenty(db):
    """A2: the second hidden 5 (outreach_setup.create_first_campaign), through
    the real setup path."""
    import test_outreach_setup as t
    from sqlmodel import Session
    m = t.setup_module_or_missing()
    biz = t.grant(db)
    with Session(db) as s:
        m.begin(s, biz, t.OWNER)
        brand = m.save_brand(s, biz, t.OWNER, {"name": "New Body Gym", "sender_identity": "New Body Gym Ltd"})
        m.register_mailbox(s, biz, t.OWNER, {"mailbox_id": t.WORKSPACE})
        m.check_mailbox_health(s, biz, t.OWNER, t.WORKSPACE, resolve=t.dns(t.GOOD_GOOGLE))
        lia = m.draft_audience(s, biz, t.OWNER, {"brand_id": brand["id"], "description": "Independent gyms",
                                              "segments": ["gym"], "regions": ["Essex"]}, draft=t.draft_lia)
        m.approve_audience(s, biz, t.OWNER, lia["id"], {})
        m.approve_privacy_notice(s, biz, t.OWNER, brand["id"], {"text": t.draft_notice({})})
        m.create_first_campaign(s, biz, t.OWNER, {"name": "Autumn", "brand_id": brand["id"], "mailbox_id": t.WORKSPACE,
                                                "compliance_id": lia["id"]}, draft=t.draft_emails)
    with db.connect() as c:
        assert c.execute(text("SELECT daily_cap FROM outreach_campaigns")).scalar() == 20
        assert c.execute(text("SELECT daily_cap FROM outreach_mailboxes")).scalar() == 20


def test_the_wizard_no_longer_registers_inboxes_at_five():
    from pathlib import Path
    wizard = (Path(__file__).parents[2] / "frontend/client/src/components/OutreachSetupWizard.tsx").read_text()
    assert "daily_cap: 5" not in wizard


# --------------------------------------------------- A6 clear refusals ---

@pytest.mark.parametrize("change, words", [
    ({"health_checked_at": (NOW - timedelta(days=1)).isoformat()}, ["hasn't run yet", "7am"]),
    ({"health_evidence": json.dumps({**PASS, "dkim": "fail"})}, ["DKIM"]),
    ({"pause_reason": "Owner paused"}, ["paused"]),
    ({"enabled": False}, ["paused"]),
])
def test_each_refusal_names_its_reason(h, change, words):
    inbox(h, sending_days=9, warmup_stage=10)
    h.s.execute(text("UPDATE outreach_mailboxes SET " + ", ".join(f"{k} = :{k}" for k in change)
                     + " WHERE mailbox_id = :m"), {**change, "m": BOX})
    h.s.commit()
    detail = refusal(h)
    assert GENERIC not in detail
    for w in words:
        assert w.lower() in detail.lower(), detail


def test_the_warm_up_limit_reached_says_so_and_when_it_goes_again(h):
    inbox(h, sending_days=9, warmup_stage=10)
    sent_on_box(h, 10)
    detail = refusal(h)
    assert GENERIC not in detail and "10" in detail and "tomorrow" in detail.lower()


def test_no_bare_refusal_is_left_on_the_reserve_path():
    """Every require() in reserve_outreach_usage and _cold_limits carries its
    own message (the generic default is what New Body saw)."""
    import ast
    import inspect
    import textwrap
    for fn in (metering.reserve_outreach_usage, metering._cold_limits):
        tree = ast.parse(textwrap.dedent(inspect.getsource(fn)))
        bare = [ast.unparse(c)[:80] for c in ast.walk(tree)
                if isinstance(c, ast.Call) and getattr(c.func, "id", None) == "require"
                and len(c.args) < 2 and not c.keywords]
        assert not bare, (fn.__name__, bare)
