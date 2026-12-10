"""OUT-29 Part A — one switch for the whole business, cards only for today's
room, and a 90–120 second gap (docs/OUT-29-TICKET.md A3, A4, A5, R4).
RED: automatic customer contact under a standing permission.

Mike, 10 Dec 2026: "one switch for the whole business"; after the first five
emails approved by hand, "it's automatic"; "a 90-120 second gap between email
sends to further protect the inbox". Production: MSC had 14 cards waiting
that could never all send that day.

Tests first. The OUT-6 harness (fake provider, pinned clock Friday 23 Oct 2026
12:00 UK) and the REAL services.aria_actions path; no network.
"""
# ruff: noqa: F811 - pytest fixtures imported from the OUT-6 harness are parameters by design
import json
import uuid
from datetime import timedelta

import pytest
from sqlalchemy import text

from test_outreach_send import (  # noqa: F401 - fixtures are used by name
    A, BOX, BRAND, CAMPAIGN, ENROLMENT, NOW, OWNER, PROSPECT, STAFF, STAMP, STEP, add, database, h, insert, uid)
from test_outreach_autopilot import clock

from services import aria_actions
from services import outreach_autopilot as autopilot


def earned(h, n=5, campaign=CAMPAIGN):
    """n earlier emails approved by the owner and accepted, in `campaign`."""
    for i in range(n):
        insert(h.s, "outreach_messages", id=str(uuid.uuid4()), business_id=A, campaign_id=campaign,
               prospect_id=uid(f"earlier-{campaign}-{i}"), mailbox_id=BOX, direction="outbound", state="accepted",
               origin="live", kind="initial", authority_snapshot=json.dumps({"user_id": OWNER}),
               accepted_at=(NOW - timedelta(days=3)).isoformat())
    h.s.commit()


def recipients(h, n, campaign=CAMPAIGN):
    """n more due first emails in `campaign` (copies of the seeded prospect)."""
    made = []
    for i in range(n):
        tag = uuid.uuid4().hex[:8]
        label = f"extra-{campaign}-{tag}"
        new, address = uid(label), f"extra-{tag}@example.invalid"
        for table, where in [("outreach_prospects", "id"), ("outreach_evidence", "prospect_id"),
                             ("outreach_enrolments", "prospect_id")]:
            row = dict(h.s.execute(text(f"SELECT * FROM {table} WHERE {where} = :p"), {"p": PROSPECT}).mappings().first())
            row["id"] = uid(label + table)
            if table == "outreach_prospects":
                row["id"], row["email"] = new, address
                row["email_key"] = h.m.suppression_digest(A, "email", address)
            else:
                row["prospect_id"] = new
                if table == "outreach_evidence":
                    row["verification_subject_email_key"] = h.m.suppression_digest(A, "email", address)
                if table == "outreach_enrolments":
                    row["campaign_id"] = campaign
            insert(h.s, table, **row)
        made.append(new)
    h.s.commit()
    return made


def second_campaign(h):
    """Another ready campaign on the same inbox, with its own approved step and
    NO per-campaign grant."""
    cid = add(h.s, "campaigns", brand_id=BRAND, mailbox_id=BOX, name="Second", target_rules="{}",
              target_hash="audience-v1", sequence_version=1, version=1, status="ready",
              timezone="Europe/London", daily_cap=20)
    step = dict(h.s.execute(text("SELECT * FROM outreach_sequence_steps WHERE id = :s"), {"s": STEP}).mappings().one())
    step.update(id=uid("second-step"), campaign_id=cid)
    insert(h.s, "outreach_sequence_steps", **step)
    h.s.execute(text("UPDATE outreach_enrolments SET state = 'stopped' WHERE id = :e"), {"e": ENROLMENT})
    h.s.commit()
    recipients(h, 1, cid)
    return cid


def on(h):
    earned(h)
    return autopilot.grant_business(h.s, h.b, OWNER)


def doc(h):
    out = json.loads(h.s.execute(text("SELECT settings FROM business_settings WHERE business_id = :b"),
                                 {"b": A}).scalar() or "{}")
    h.s.rollback()
    return out


def status_of(h, card_id):
    out = h.s.execute(text("SELECT status FROM aria_actions WHERE id = :id"), {"id": card_id}).scalar()
    h.s.rollback()
    return out


# ------------------------------------------------------- A3 the switch ---

def test_the_switch_needs_five_emails_approved_by_hand_in_any_campaign(h):
    """R4: trust is the business's, not one campaign's."""
    other = add(h.s, "campaigns", brand_id=BRAND, mailbox_id=BOX, name="Earlier", target_rules="{}",
                target_hash="x", sequence_version=1, version=1, status="ready", timezone="Europe/London",
                daily_cap=20)
    earned(h, 3)
    earned(h, 1, campaign=other)
    with pytest.raises(aria_actions.ActionRefused) as exc:
        autopilot.grant_business(h.s, h.b, OWNER)
    assert exc.value.status_code == 409 and "1 more" in exc.value.detail
    assert autopilot.status_business(h.s, h.b)["needed"] == 1
    earned(h, 1, campaign=other)
    assert autopilot.grant_business(h.s, h.b, OWNER)["on"] is True
    assert doc(h)["outreach_autosend"]["granted_by"] == OWNER


@pytest.mark.parametrize("who", [STAFF, uid("platform-admin"), None])
def test_only_the_active_owner_switches_it_on(h, who):
    earned(h)
    with pytest.raises(aria_actions.ActionRefused) as exc:
        autopilot.grant_business(h.s, h.b, who)
    assert exc.value.status_code == 403


def test_with_the_switch_on_every_ready_campaign_sends_by_itself(h):
    """D1: a campaign with no grant of its own sends automatically."""
    cid = second_campaign(h)
    on(h)
    assert autopilot.valid_grant(h.s, h.b, cid)[0] is not None
    out = autopilot.send_next(h.s, h.b, cid, moment=NOW, rng=lambda: 0.0)
    assert out["sent"] and len(h.p.sends) == 1
    payload = json.loads(h.s.execute(text("SELECT payload FROM aria_actions WHERE id = :id"),
                                     {"id": out["sent"]}).scalar())
    assert payload["automation"] == "outreach_autopilot"


def test_run_due_sends_for_a_business_with_the_switch_on(h):
    on(h)
    assert autopilot.run_due(h.s, moment=NOW) and len(h.p.sends) == 1


def test_editing_the_wording_does_not_switch_it_off(h):
    """OUT-28 E3: the owner's saved wording is approved wording."""
    on(h)
    h.s.execute(text("UPDATE outreach_campaigns SET version = version + 1, sequence_version = sequence_version + 1"))
    h.s.execute(text("UPDATE outreach_sequence_steps SET sequence_version = sequence_version + 1"))
    h.s.execute(text("UPDATE outreach_enrolments SET sequence_version = sequence_version + 1"))
    h.s.commit()
    assert autopilot.valid_grant(h.s, h.b, CAMPAIGN)[0] is not None


def test_switching_off_stops_the_next_send(h):
    on(h)
    autopilot.revoke_business(h.s, h.b, OWNER)
    out = autopilot.send_next(h.s, h.b, CAMPAIGN, moment=NOW)
    assert out["sent"] is None and len(h.p.sends) == 0
    assert "outreach_autosend" not in doc(h) or not doc(h)["outreach_autosend"].get("on")


def test_an_owner_who_leaves_takes_the_switch_with_them(h):
    on(h)
    h.s.execute(text("UPDATE business_members SET role = 'member' WHERE user_id = :u"), {"u": OWNER})
    h.s.commit()
    out = autopilot.send_next(h.s, h.b, CAMPAIGN, moment=NOW)
    assert out["sent"] is None and len(h.p.sends) == 0


def test_pause_all_stops_it(h):
    on(h)
    h.s.execute(text("UPDATE outreach_settings SET pause_all = :t"), {"t": True})
    h.s.commit()
    assert autopilot.send_next(h.s, h.b, CAMPAIGN, moment=NOW)["sent"] is None and not h.p.sends


def test_switching_on_withdraws_arias_waiting_cards_but_not_the_owners(h):
    earned(h)
    other = recipients(h, 1)[0]
    enrolment = h.s.execute(text("SELECT id FROM outreach_enrolments WHERE prospect_id = :p"), {"p": other}).scalar()
    h.s.rollback()
    arias = aria_actions.propose(h.s, h.b, None, "send_outreach",
                                 {"campaign_id": CAMPAIGN, "enrolment_id": ENROLMENT, "step_id": STEP})["proposal"]
    owners = aria_actions.propose(h.s, h.b, OWNER, "send_outreach",
                                  {"campaign_id": CAMPAIGN, "enrolment_id": str(enrolment), "step_id": STEP},
                                  owner_name="Owner")["proposal"]
    autopilot.grant_business(h.s, h.b, OWNER)
    assert status_of(h, arias["id"]) == "dismissed"
    assert status_of(h, owners["id"]) == "proposed"
    # The withdrawn email now goes automatically.
    assert autopilot.send_next(h.s, h.b, CAMPAIGN, moment=NOW, rng=lambda: 0.0)["sent"]


def test_aria_asks_once_when_the_switch_is_earned(h):
    assert autopilot.status_business(h.s, h.b)["offer"] is False
    earned(h)
    assert autopilot.status_business(h.s, h.b)["offer"] is True
    autopilot.dismiss_offer(h.s, h.b, OWNER)
    assert autopilot.status_business(h.s, h.b)["offer"] is False
    with clock_at(NOW + timedelta(days=8)):
        assert autopilot.status_business(h.s, h.b)["offer"] is True
    autopilot.grant_business(h.s, h.b, OWNER)
    assert autopilot.status_business(h.s, h.b)["offer"] is False


def clock_at(moment):
    from unittest import mock
    from services import outreach_send
    return mock.patch.object(outreach_send, "now", lambda: moment)


def test_answers_to_replies_are_still_never_automatic(h):
    on(h)
    out = aria_actions.propose(h.s, h.b, None, "reply_outreach", {"body": "x"}, automation="outreach_autopilot")
    assert "error" in out


# ---------------------------------------------- A4 cards for today's room ---

def due_ids(h):
    out = [str(p) for (p,) in h.s.execute(text("SELECT prospect_id FROM outreach_enrolments WHERE state = 'active'"))]
    h.s.rollback()
    return out


def sent_on_box(h, n):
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


def test_only_as_many_cards_as_today_has_room_for(h):
    """The inbox sends 5 today (stage 5); 3 have gone: 2 cards, not 5."""
    from services import outreach_research
    recipients(h, 4)
    sent_on_box(h, 3)
    cards = outreach_research._prepare_cards(h.s, h.b, due_ids(h))
    assert len(cards) == 2


def test_open_cards_use_up_the_room(h):
    from services import outreach_research
    recipients(h, 4)
    sent_on_box(h, 3)
    assert len(outreach_research._prepare_cards(h.s, h.b, due_ids(h))) == 2
    assert outreach_research._prepare_cards(h.s, h.b, due_ids(h)) == []


@pytest.mark.parametrize("moment", [NOW + timedelta(days=1),            # Saturday
                                    NOW + timedelta(days=3, hours=-6)])  # Monday 06:00 UK, before the check
def test_no_cards_when_nothing_can_go_today(h, moment):
    from services import outreach_research
    recipients(h, 2)
    with clock_at(moment):
        assert outreach_research.prepare_due_cards(h.s, h.b, moment) == []


def test_no_cards_with_the_switch_on(h):
    from services import outreach_research
    on(h)
    recipients(h, 2)
    assert outreach_research._prepare_cards(h.s, h.b, due_ids(h)) == []


def test_follow_ups_get_the_room_first(h):
    """A follow-up already promised a date; a new contact can wait a day."""
    from services import outreach_research
    recipients(h, 4)
    sent_on_box(h, 4)
    follow = recipients(h, 1)[0]
    h.s.execute(text("UPDATE outreach_enrolments SET next_step = 1 WHERE prospect_id = :p"), {"p": follow})
    h.s.commit()
    order = outreach_research._room_order(h.s, h.b, due_ids(h))
    assert order[0] == follow


# ------------------------------------------------------------- A5 the gap ---

def test_automatic_sends_are_ninety_to_one_hundred_and_twenty_seconds_apart(h, monkeypatch):
    assert autopilot.MIN_GAP == timedelta(seconds=90) and autopilot.RANDOM_GAP == timedelta(seconds=30)
    on(h)
    recipients(h, 2)
    at = clock(h, monkeypatch)
    assert autopilot.send_next(h.s, h.b, CAMPAIGN, rng=lambda: 0.0)["sent"]
    at[0] = NOW + timedelta(seconds=60)
    assert autopilot.send_next(h.s, h.b, CAMPAIGN, rng=lambda: 0.0)["sent"] is None
    at[0] = NOW + timedelta(seconds=91)
    assert autopilot.send_next(h.s, h.b, CAMPAIGN, rng=lambda: 0.0)["sent"]
    assert len(h.p.sends) == 2


def test_the_scheduler_tries_every_loop():
    from services import briefing_scheduler
    assert briefing_scheduler.OUTREACH_AUTOPILOT_EVERY <= timedelta(seconds=60)
