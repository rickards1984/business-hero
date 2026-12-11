"""OUT-30 Part A2 (RED): one daily limit the owner can read, that agrees with what
admission actually lets through (docs/OUT-30-TICKET.md A2, tests 17-20).

Mike, 11 Dec 2026: the screens said 20, 25 and "10 a day until warmed up" while a
hidden campaign limit of 5 was the one stopping sends.

Contract written here first:
  * outreach_limits.today(session, business, moment) -> {
      "brands":    [{brand_id, daily_limit, daily_used, daily_left, month_limit, month_used,
                     month_left, allowance_left}],
      "inboxes":   [{mailbox_id, address, cold_limit, cold_used, ceiling, all_used, headroom,
                     state, binding, next_step}],
      "campaigns": [{campaign_id, mailbox_id, limit, used, headroom, binding}] }
    state   in sending | done_for_today | paused | check_not_run | check_failed |
               outside_hours | weekend | not_registered
    binding in warmup | boost | owner_inbox | provider | ceiling | brand_day | brand_month
               (+ campaign, for campaigns)
  * PUT /outreach/campaigns/{id}/daily-cap -> outreach_manage.campaign_cap(session, business,
    user, campaign_id, {"daily_cap": 1..20}): the cap only.

THE ORACLE (Codex packet reviews 2-4). Every expected number below is worked out
by hand from the fixture, never from the code, and checked by driving REAL sends
through the full claim path (send_next / run_due -> aria_actions.approve -> the fake
provider) until nothing more goes. Fixture conditions, always: more due recipients
than any limit under test; automatic sending on (valid grants); the fake provider
and reply search always succeed; the clock moves 121 s between sends (past the
90-120 s pace) and stays inside 09:00-17:00 UK; and limits cannot change during the
run (no inbox is one sending day short of a warm-up step) except in the transition
case, which says so.
"""
# ruff: noqa: F811 - pytest fixtures imported from the OUT-6 harness are parameters by design
import json
from datetime import timedelta

import pytest
from sqlalchemy import text

from test_outreach_send import (  # noqa: F401 - fixtures are used by name
    A, BOX, BRAND, CAMPAIGN, DEFAULT, ENROLMENT, NOW, OWNER, STAFF, STAMP, STEP, add, database, h,
    real_aria_actions, sent_today)
from test_outreach_autopilot import clock
from test_out29_autosend import doc, on, recipients, second_campaign

from services import aria_actions
from services import outreach_autopilot as autopilot

pytestmark = pytest.mark.usefixtures("real_aria_actions")

GAP = timedelta(seconds=121)
HEALTH = {"domain_control": True, "spf": "pass", "dkim": "pass", "dmarc": "pass", "from_aligned": True}


# ------------------------------------------------------------- helpers ---

def limits():
    from services import outreach_limits
    return outreach_limits


def inbox(h, mailbox=BOX, *, stage=10, days=6, cap=20, provider=None, reviewed=False, new=False):
    """Set (or register) an inbox. Defaults: warm-up 10 with 6 sending days (4 short
    of the next step, so the run cannot move it), no owner limit."""
    health = dict(HEALTH, **({"provider_daily_cap": provider} if provider else {}))
    fields = dict(enabled=True, daily_cap=cap, warmup_stage=stage, sending_days=days, health_status="pass",
                  health_checked_at=STAMP, health_evidence=json.dumps(health),
                  health_reviewed_at=STAMP if reviewed else None)
    if new:
        add(h.s, "mailboxes", mailbox_id=mailbox, **fields)
    else:
        h.s.execute(text("UPDATE outreach_mailboxes SET " + ", ".join(f"{k} = :{k}" for k in fields)
                         + " WHERE business_id = :b AND mailbox_id = :m"), dict(fields, b=A, m=mailbox))
    h.s.commit()


def campaign_cap(h, campaign, n):
    h.s.execute(text("UPDATE outreach_campaigns SET daily_cap = :n WHERE id = :c"), {"n": n, "c": campaign})
    h.s.commit()


def brand_cap(h, n):
    h.s.execute(text("UPDATE outreach_settings SET business_daily_cap = :n WHERE business_id = :b"), {"n": n, "b": A})
    h.s.commit()


def scoped_provider(h, monkeypatch):
    """The OUT-6 fake checks that exactly one usage event is reserved in the WHOLE database before
    it sends; fixtures here already hold reserved emails. Same durability checks, scoped to this
    dispatch: one card executing, one job claimed, reserved events = those held before + 1."""
    from sqlmodel import Session as S
    from test_outreach_send import STAMP as accepted_at
    fake = h.p
    with S(h.engine) as s:
        base = s.execute(text("SELECT count(*) FROM outreach_usage_events WHERE state = 'reserved'")).scalar()

    def send_outreach(*, account, **message):
        with S(fake.engine) as s:
            assert s.execute(text("SELECT count(*) FROM aria_actions WHERE status='executing'")).scalar() == 1
            assert s.execute(text("SELECT count(*) FROM outreach_dispatch_jobs WHERE status='claimed'")).scalar() == 1
            assert s.execute(text("SELECT count(*) FROM outreach_usage_events WHERE state='reserved'")).scalar() \
                == base + 1
        fake.sends.append((str(account.id), message))
        return dict(outcome="accepted", mailbox_id=str(account.id), provider=account.provider,
                    provider_message_id=f"accepted-{len(fake.sends)}", provider_thread_id="thread",
                    rfc_message_id=message["rfc_message_id"], accepted_at=accepted_at, error_code=None)
    monkeypatch.setattr(fake, "send_outreach", send_outreach)


def go(h, monkeypatch, *, campaign=None, start=NOW):
    """Drive real sends until nothing more goes. Returns (sent in THIS run, last refusal, clock)."""
    at = clock(h, monkeypatch, start=start)
    scoped_provider(h, monkeypatch)
    already = len(h.p.sends)
    sent, waiting = 0, None
    for _ in range(80):
        if campaign:
            out = autopilot.send_next(h.s, h.b, campaign, rng=lambda: 0.0)
            went, waiting = bool(out["sent"]), out["waiting"] or waiting
        else:
            went = bool(autopilot.run_due(h.s, moment=at[0]))
        if not went:
            break
        sent += 1
        at[0] = at[0] + GAP
    assert len(h.p.sends) - already == sent
    return sent, waiting, at


def of(today, kind, key, ident):
    return next(x for x in today[kind] if str(x[key]) == str(ident))


WORDS = {"warmup": "warm-up limit", "owner_inbox": "your limit for this inbox", "campaign": "this campaign's limit",
         "brand_day": "brand's daily limit", "brand_month": "Monthly outreach allowance",
         "ceiling": "safety ceiling", "provider": "email provider's limit", "boost": "warm-up limit"}


# ------------------------------- (a) one campaign sending alone: test 17 ---

@pytest.mark.parametrize("name, setup, expected, binding", [
    ("warm-up 5", dict(stage=5, days=0), 5, "warmup"),
    ("warm-up 10", dict(stage=10, days=6), 10, "warmup"),
    ("owner inbox limit 3", dict(cap=3), 3, "owner_inbox"),
    ("provider 7", dict(provider=7), 7, "provider"),
])
def test_one_campaign_alone_sends_exactly_its_headroom_and_is_refused_by_what_binds(h, monkeypatch, name, setup,
                                                                                     expected, binding):
    on(h)
    inbox(h, **setup)
    campaign_cap(h, CAMPAIGN, 20)
    recipients(h, 30)
    today = limits().today(h.s, h.b, NOW)
    box, camp = of(today, "inboxes", "mailbox_id", BOX), of(today, "campaigns", "campaign_id", CAMPAIGN)
    assert (box["headroom"], box["binding"], box["state"]) == (expected, binding, "sending")
    assert camp["headroom"] == expected
    sent, waiting, at = go(h, monkeypatch, campaign=CAMPAIGN)
    assert sent == expected
    assert WORDS[binding] in (waiting or "")
    after = of(limits().today(h.s, h.b, at[0]), "inboxes", "mailbox_id", BOX)
    assert (after["headroom"], after["state"]) == (0, "done_for_today")


def test_a_campaigns_own_limit_binds_first_and_says_so(h, monkeypatch):
    on(h)
    inbox(h)                                   # warm-up 10
    campaign_cap(h, CAMPAIGN, 5)
    recipients(h, 30)
    today = limits().today(h.s, h.b, NOW)
    camp, box = of(today, "campaigns", "campaign_id", CAMPAIGN), of(today, "inboxes", "mailbox_id", BOX)
    assert (camp["limit"], camp["headroom"], camp["binding"]) == (5, 5, "campaign")
    assert box["headroom"] == 10, "a campaign's limit never caps the inbox"
    sent, waiting, _ = go(h, monkeypatch, campaign=CAMPAIGN)
    assert sent == 5 and WORDS["campaign"] in waiting


def test_a_boosted_inbox_sends_thirty(h, monkeypatch):
    on(h)
    inbox(h, stage=20, days=40, reviewed=True)
    d = doc(h)
    d["outreach_boost"] = {BOX: {"level": 30, "at": STAMP}}
    h.s.execute(text("UPDATE business_settings SET settings = :s WHERE business_id = :b"), {"s": json.dumps(d), "b": A})
    h.s.commit()
    campaign_cap(h, CAMPAIGN, 20)                # the seed's campaign limit is 5; let the inbox decide
    recipients(h, 40)
    box = of(limits().today(h.s, h.b, NOW), "inboxes", "mailbox_id", BOX)
    assert (box["cold_limit"], box["headroom"], box["binding"]) == (30, 30, "boost")
    assert go(h, monkeypatch, campaign=CAMPAIGN)[0] == 30


# ------------------------------- (b) one inbox, all its campaigns: test 17 ---

def test_two_campaigns_capped_at_two_on_a_roomy_inbox_send_four(h, monkeypatch):
    on(h)
    inbox(h)                                   # warm-up 10
    campaign_cap(h, CAMPAIGN, 2)
    recipients(h, 10)
    other, _ = second_campaign(h, mailbox=BOX, due=10, stop_seeded=False)
    campaign_cap(h, other, 2)
    today = limits().today(h.s, h.b, NOW)
    assert of(today, "inboxes", "mailbox_id", BOX)["headroom"] == 10
    assert [of(today, "campaigns", "campaign_id", c)["headroom"] for c in (CAMPAIGN, other)] == [2, 2]
    assert go(h, monkeypatch)[0] == 4          # min(10, 2 + 2)


def test_one_small_campaign_never_stops_the_inbox_filling_from_another(h, monkeypatch):
    on(h)
    inbox(h)
    campaign_cap(h, CAMPAIGN, 2)
    recipients(h, 10)
    other, _ = second_campaign(h, mailbox=BOX, due=15, stop_seeded=False)
    assert go(h, monkeypatch)[0] == 10         # min(10, 2 + 20)


# ------------------------------- (c) two inboxes, one brand: test 17 ---

def two_inboxes(h, *, stage, days):
    on(h)
    inbox(h, stage=stage, days=days)
    inbox(h, DEFAULT, stage=stage, days=days, new=True)
    recipients(h, 25)
    second_campaign(h, mailbox=DEFAULT, due=25, stop_seeded=False)


def test_a_brands_twenty_with_two_inboxes_warming_up_at_five_sends_ten_not_twenty(h, monkeypatch):
    two_inboxes(h, stage=5, days=0)
    today = limits().today(h.s, h.b, NOW)
    brand = of(today, "brands", "brand_id", BRAND)
    assert (brand["daily_left"], brand["allowance_left"]) == (20, 20)
    assert [of(today, "inboxes", "mailbox_id", m)["headroom"] for m in (BOX, DEFAULT)] == [5, 5]
    assert go(h, monkeypatch)[0] == 10


def test_a_brands_eight_shared_by_two_inboxes_of_ten_sends_eight(h, monkeypatch):
    two_inboxes(h, stage=10, days=6)
    brand_cap(h, 8)
    today = limits().today(h.s, h.b, NOW)
    boxes = [of(today, "inboxes", "mailbox_id", m) for m in (BOX, DEFAULT)]
    assert [b["headroom"] for b in boxes] == [8, 8], "headroom is conditional: each could take all 8"
    assert {b["binding"] for b in boxes} == {"brand_day"}
    sent, _, at = go(h, monkeypatch)
    assert sent == 8
    assert of(limits().today(h.s, h.b, at[0]), "brands", "brand_id", BRAND)["allowance_left"] == 0


# ------------------------------- what's already used today: test 17 ---

def test_held_and_unknown_emails_today_reduce_every_level(h, monkeypatch):
    on(h)
    inbox(h)                                   # warm-up 10
    campaign_cap(h, CAMPAIGN, 20)
    recipients(h, 20)
    sent_today(h, 2, BRAND, states=("reserved", "unknown"))      # on DEFAULT, same brand
    for state in ("reserved", "unknown"):
        message = add(h.s, "messages", campaign_id=CAMPAIGN, mailbox_id=BOX, direction="outbound",
                      state="accepted", kind="initial")
        add(h.s, "usage_events", operation_key=f"held:{state}", kind="outreach_emails_sent", quantity=1, state=state,
            mailbox_id=BOX, local_send_date="2026-10-23", message_id=message, period_start=STAMP, period_end=STAMP)
    h.s.commit()
    h.s.execute(text("INSERT INTO outreach_daily_usage (id, business_id, scope_type, scope_id, local_date, "
                     "reserved, accepted, unknown) VALUES (:i, :b, 'mailbox', :m, '2026-10-23', 1, 0, 1)"),
                {"i": str(__import__("uuid").uuid4()), "b": A, "m": BOX})
    h.s.commit()                                                       # the inbox's all-mail aggregate, as admission keeps it
    today = limits().today(h.s, h.b, NOW)
    assert of(today, "brands", "brand_id", BRAND)["daily_used"] == 4
    assert of(today, "inboxes", "mailbox_id", BOX)["cold_used"] == 2
    assert of(today, "campaigns", "campaign_id", CAMPAIGN)["used"] == 2
    assert of(today, "campaigns", "campaign_id", CAMPAIGN)["headroom"] == 8  # min(20 - 2, inbox 8)
    box = of(today, "inboxes", "mailbox_id", BOX)
    assert box["headroom"] == 8                                               # min(10 - 2, 30 - 2, 20 - 4)
    assert box["all_used"] == 2, "held and unknown count against the safety ceiling too"
    assert go(h, monkeypatch)[0] == 8


def test_an_open_card_is_not_usage(h, monkeypatch):
    on(h)
    inbox(h, stage=5, days=0)
    recipients(h, 10)
    aria_actions.propose(h.s, h.b, OWNER, "send_outreach",
                         {"campaign_id": CAMPAIGN, "enrolment_id": ENROLMENT, "step_id": STEP})
    assert of(limits().today(h.s, h.b, NOW), "inboxes", "mailbox_id", BOX)["headroom"] == 5
    assert go(h, monkeypatch)[0] == 5


def test_replies_count_against_the_inboxs_safety_ceiling(h, monkeypatch):
    """Warm-up 10, provider ceiling 10, nine replies the owner sent today: one more cold email."""
    on(h)
    inbox(h, provider=10)
    recipients(h, 10)
    add(h.s, "daily_usage", scope_type="mailbox", scope_id=BOX, local_date="2026-10-23", accepted=9, reserved=0,
        unknown=0)
    h.s.commit()
    box = of(limits().today(h.s, h.b, NOW), "inboxes", "mailbox_id", BOX)
    assert (box["ceiling"], box["all_used"], box["cold_used"]) == (10, 9, 0)
    assert (box["headroom"], box["binding"]) == (1, "ceiling")
    sent, waiting, _ = go(h, monkeypatch, campaign=CAMPAIGN)
    assert sent == 1 and WORDS["ceiling"] in waiting


def test_one_slot_left_in_the_month_means_one_email_today(h, monkeypatch):
    """October 2026 has 22 weekdays: the brand's month is 20 x 22 = 440. 439 used earlier this month."""
    on(h)
    inbox(h)
    recipients(h, 10)
    sent_today(h, 439, BRAND, day="2026-10-05")
    brand = of(limits().today(h.s, h.b, NOW), "brands", "brand_id", BRAND)
    assert (brand["month_limit"], brand["month_used"], brand["month_left"], brand["allowance_left"]) == (440, 439, 1, 1)
    box = of(limits().today(h.s, h.b, NOW), "inboxes", "mailbox_id", BOX)
    assert (box["headroom"], box["binding"]) == (1, "brand_month")
    sent, waiting, _ = go(h, monkeypatch, campaign=CAMPAIGN)
    assert sent == 1 and WORDS["brand_month"] in waiting


# ------------------------------- the warm-up step mid-run: test 17 ---

def test_the_first_email_of_a_fifth_sending_day_steps_the_inbox_to_ten(h, monkeypatch):
    """The transition case (Codex packet review 4): warm-up 5, 4 sending days, nothing sent today.
    The first acceptance makes it a 5th sending day, so the inbox moves to 10 and 10 go."""
    on(h)
    inbox(h, stage=5, days=4)
    campaign_cap(h, CAMPAIGN, 20)
    recipients(h, 20)
    box = of(limits().today(h.s, h.b, NOW), "inboxes", "mailbox_id", BOX)
    assert box["headroom"] == 5 and "10" in json.dumps(box["next_step"])
    at = clock(h, monkeypatch)
    scoped_provider(h, monkeypatch)
    assert autopilot.send_next(h.s, h.b, CAMPAIGN, rng=lambda: 0.0)["sent"]
    after_first = of(limits().today(h.s, h.b, at[0]), "inboxes", "mailbox_id", BOX)
    assert (after_first["cold_limit"], after_first["headroom"]) == (10, 9)
    sent, _, _ = go(h, monkeypatch, campaign=CAMPAIGN, start=NOW + GAP)
    assert 1 + sent == 10


# ------------------------------- when nothing can go: test 18 ---

@pytest.mark.parametrize("state, change, moment", [
    ("paused", "UPDATE outreach_settings SET pause_all = 1", NOW),
    ("outside_hours", None, NOW.replace(hour=17, minute=30)),          # 18:30 UK (BST)
    ("weekend", None, NOW + timedelta(days=1)),                        # Saturday
    ("check_not_run", "UPDATE outreach_mailboxes SET health_checked_at = '2026-10-22T06:00:00+00:00'", NOW),
    ("check_not_run", "UPDATE outreach_mailboxes SET health_checked_at = '2026-10-22T06:00:00+00:00'",
     NOW.replace(hour=5, minute=30)),                                  # 06:30 UK: today's check runs from 07:00
    ("check_failed", "UPDATE outreach_mailboxes SET health_status = 'fail'", NOW),
])
def test_when_nothing_can_go_headroom_is_zero_and_the_state_says_why(h, monkeypatch, state, change, moment):
    on(h)
    inbox(h)
    recipients(h, 5)
    if change:
        h.s.execute(text(change))
        h.s.commit()
    box = of(limits().today(h.s, h.b, moment), "inboxes", "mailbox_id", BOX)
    assert (box["state"], box["headroom"]) == (state, 0)
    assert go(h, monkeypatch, start=moment)[0] == 0


def test_a_campaign_inbox_not_set_up_for_outreach_is_reported_as_such(h, monkeypatch):
    """A campaign points at DEFAULT, which has no outreach_mailboxes row: it is listed, not hidden."""
    on(h)
    second_campaign(h, mailbox=DEFAULT, due=3, stop_seeded=True)
    today = limits().today(h.s, h.b, NOW)
    other = of(today, "inboxes", "mailbox_id", DEFAULT)
    assert (other["state"], other["headroom"]) == ("not_registered", 0)
    assert go(h, monkeypatch)[0] == 0


def test_headroom_is_never_negative(h):
    on(h)
    inbox(h, stage=5, days=0)
    for i in range(7):                          # more than the limit already held (an older bigger limit)
        message = add(h.s, "messages", campaign_id=CAMPAIGN, mailbox_id=BOX, direction="outbound",
                      state="accepted", kind="initial")
        add(h.s, "usage_events", operation_key=f"over:{i}", kind="outreach_emails_sent", quantity=1, state="committed",
            mailbox_id=BOX, local_send_date="2026-10-23", message_id=message, period_start=STAMP, period_end=STAMP)
    h.s.commit()
    today = limits().today(h.s, h.b, NOW)
    assert of(today, "inboxes", "mailbox_id", BOX)["headroom"] == 0
    assert of(today, "campaigns", "campaign_id", CAMPAIGN)["headroom"] == 0
    for b in today["brands"]:
        assert min(b["daily_left"], b["month_left"], b["allowance_left"]) >= 0
    assert of(today, "brands", "brand_id", BRAND)["daily_left"] == 13      # 20 - 7


def test_another_businesss_inboxes_and_campaigns_never_appear(h):
    on(h)
    today = limits().today(h.s, h.b, NOW)
    from test_outreach_send import FOREIGN, uid
    assert FOREIGN not in {str(b["mailbox_id"]) for b in today["inboxes"]}
    assert uid("foreign-campaign") not in {str(c["campaign_id"]) for c in today["campaigns"]}


# ------------------------------- the cap-only change: tests 19-20 ---

def manage():
    from services import outreach_manage
    return outreach_manage


def snapshot(h, campaign=CAMPAIGN):
    row = dict(h.s.execute(text("SELECT * FROM outreach_campaigns WHERE id = :c"), {"c": campaign}).mappings().one())
    row.pop("updated_at", None)
    steps = [tuple(r) for r in h.s.execute(text("SELECT id, approved_by, approved_at, template_hash FROM "
                                                "outreach_sequence_steps WHERE campaign_id = :c ORDER BY id"),
                                           {"c": campaign})]
    cards = [tuple(r) for r in h.s.execute(text("SELECT id, status, payload FROM aria_actions ORDER BY id"))]
    settings = doc(h)
    h.s.rollback()
    return row, steps, cards, settings


def test_removing_a_campaigns_limit_changes_the_limit_and_nothing_else(h, monkeypatch):
    on(h)
    inbox(h)                                   # warm-up 10
    campaign_cap(h, CAMPAIGN, 5)
    recipients(h, 20)
    aria_actions.propose(h.s, h.b, OWNER, "send_outreach",
                         {"campaign_id": CAMPAIGN, "enrolment_id": ENROLMENT, "step_id": STEP})
    row, steps, cards, settings = snapshot(h)
    review = str(__import__("uuid").uuid4())
    h.s.execute(text("UPDATE outreach_campaigns SET first_batch_review_id = :r WHERE id = :c"),
                {"r": review, "c": CAMPAIGN})
    h.s.commit()
    row, steps, cards, settings = snapshot(h)
    out = manage().campaign_cap(h.s, h.b, OWNER, CAMPAIGN, {"daily_cap": 20})
    assert out["daily_cap"] == 20
    row2, steps2, cards2, settings2 = snapshot(h)
    assert row2["first_batch_review_id"] == review
    assert row2 == dict(row, daily_cap=20), "no pause, no version bump"
    assert (steps2, cards2, settings2) == (steps, cards, settings), "wording, approvals, cards and grants untouched"
    assert go(h, monkeypatch, campaign=CAMPAIGN)[0] == 10 - 0, "the inbox decides now"


def test_lowering_a_campaigns_limit_binds_at_the_new_number(h, monkeypatch):
    on(h)
    inbox(h)
    campaign_cap(h, CAMPAIGN, 20)
    recipients(h, 20)
    manage().campaign_cap(h.s, h.b, OWNER, CAMPAIGN, {"daily_cap": 3})
    camp = of(limits().today(h.s, h.b, NOW), "campaigns", "campaign_id", CAMPAIGN)
    assert (camp["limit"], camp["binding"]) == (3, "campaign")
    assert go(h, monkeypatch, campaign=CAMPAIGN)[0] == 3


@pytest.mark.parametrize("who, status", [("staff", 403), ("admin", 403), ("former_owner", 403)])
def test_only_the_active_owner_changes_a_campaigns_limit(h, who, status):
    on(h)
    campaign_cap(h, CAMPAIGN, 5)
    user = STAFF
    if who == "admin":
        user = str(__import__("uuid").uuid4())
        h.s.execute(text("INSERT INTO business_members (business_id, user_id, role, is_active) VALUES "
                         "(:b, :u, 'admin', 1)"), {"b": A, "u": user})
        h.s.commit()
    if who == "former_owner":
        user = OWNER
        h.s.execute(text("UPDATE business_members SET is_active = 0 WHERE user_id = :u"), {"u": OWNER})
        h.s.commit()
    with pytest.raises(Exception) as exc:
        manage().campaign_cap(h.s, h.b, user, CAMPAIGN, {"daily_cap": 20})
    assert getattr(exc.value, "status_code", None) == status
    assert snapshot(h)[0]["daily_cap"] == 5


def test_a_business_without_outreach_cannot_change_a_limit(h):
    on(h)
    campaign_cap(h, CAMPAIGN, 5)
    h.s.execute(text("UPDATE businesses SET plan_tier = 'starter', subscription_status = 'canceled' WHERE id = :b"),
                {"b": A})
    h.s.commit()
    h.b.plan_tier, h.b.subscription_status = "starter", "canceled"
    with pytest.raises(Exception) as exc:
        manage().campaign_cap(h.s, h.b, OWNER, CAMPAIGN, {"daily_cap": 20})
    assert getattr(exc.value, "status_code", None) in (402, 403)
    assert snapshot(h)[0]["daily_cap"] == 5


def test_another_businesss_campaign_is_not_found(h):
    from test_outreach_send import uid
    on(h)
    with pytest.raises(Exception) as exc:
        manage().campaign_cap(h.s, h.b, OWNER, uid("foreign-campaign"), {"daily_cap": 20})
    assert getattr(exc.value, "status_code", None) == 404


@pytest.mark.parametrize("body", [{"daily_cap": 0}, {"daily_cap": 21}, {"daily_cap": "20"}, {"daily_cap": 20.5},
                                  {"daily_cap": None}, {}])
def test_the_route_refuses_anything_but_a_whole_number_from_1_to_20(body):
    """The request model (strict, as MailboxCap): 422 before any service code runs."""
    import outreach_manage as router
    from pydantic import ValidationError
    with pytest.raises(ValidationError):
        router.CampaignCap(**body)


def test_the_route_is_registered():
    import outreach_manage as router
    paths = {(r.path, tuple(sorted(r.methods))) for r in router.router.routes}
    assert any(p.endswith("/campaigns/{campaign_id}/daily-cap") and "PUT" in m for p, m in paths)


def test_raising_a_limit_checks_the_plan_as_raising_an_inbox_limit_does(h, monkeypatch):
    on(h)
    campaign_cap(h, CAMPAIGN, 5)
    seen = []
    monkeypatch.setattr(manage(), "growth", lambda business, fresh: seen.append("growth"))
    manage().campaign_cap(h.s, h.b, OWNER, CAMPAIGN, {"daily_cap": 20})
    manage().campaign_cap(h.s, h.b, OWNER, CAMPAIGN, {"daily_cap": 3})
    assert seen == ["growth"], "raising checks, lowering doesn't"


# ------------------------------- copy: no promise the fields can't keep ---

def test_no_owner_facing_text_promises_more_than_twenty_in_a_field_capped_at_twenty():
    from pathlib import Path
    root = Path(__file__).parents[2] / "frontend/client/src"
    text_all = "\n".join(p.read_text() for p in root.rglob("*.tsx") if "Outreach" in p.name or "outreach" in str(p))
    import re
    assert not re.search(r"up to\n\s*\{", text_all), "JSX drops the space at a line break: 'up to40'"
    assert "after that you can choose 30 or 40" not in text_all

