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
    A, B, BOX, BRAND, CAMPAIGN, DEFAULT, EMAIL, ENROLMENT, NOW, OWNER, PROSPECT, STAFF, STAMP, STEP, add,
    database, h, insert, sent_today, uid)
from test_outreach_autopilot import clock
from test_outreach_replies import r  # noqa: F401 - the reply harness, for a valid answer card

from services import aria_actions
from services import outreach_autopilot as autopilot


def earned(h, n=5, campaign=CAMPAIGN, *, business=A, mailbox=BOX, state="accepted", origin="live",
           snapshot=None):
    """n earlier emails approved by the owner and accepted, in `campaign`."""
    for i in range(n):
        insert(h.s, "outreach_messages", id=str(uuid.uuid4()), business_id=business, campaign_id=campaign,
               prospect_id=uid(f"earlier-{uuid.uuid4().hex}"), mailbox_id=mailbox, direction="outbound",
               state=state, origin=origin, kind="initial",
               authority_snapshot=json.dumps(snapshot or {"user_id": OWNER}),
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


def second_campaign(h, *, mailbox=BOX, due=1, stop_seeded=True):
    """Another ready campaign of the same brand, with its own approved step,
    `due` active due recipients and NO per-campaign grant. The seeded
    campaign's own recipient is stopped AFTER copying it (Codex review 1,
    finding 6), so only this campaign has anything due."""
    cid = add(h.s, "campaigns", brand_id=BRAND, mailbox_id=mailbox, name="Second", target_rules="{}",
              target_hash="audience-v1", sequence_version=1, version=1, status="ready",
              timezone="Europe/London", daily_cap=20)
    step = dict(h.s.execute(text("SELECT * FROM outreach_sequence_steps WHERE id = :s"), {"s": STEP}).mappings().one())
    step.update(id=uid("step-" + cid), campaign_id=cid)
    insert(h.s, "outreach_sequence_steps", **step)
    h.s.commit()
    made = recipients(h, due, cid)
    if stop_seeded:
        h.s.execute(text("UPDATE outreach_enrolments SET state = 'stopped' WHERE id = :e"), {"e": ENROLMENT})
        h.s.commit()
    return cid, made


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

def test_the_switch_needs_five_emails_approved_by_hand_in_any_campaign_or_inbox(h):
    """R4: trust is the business's, not one campaign's or one inbox's."""
    other = add(h.s, "campaigns", brand_id=BRAND, mailbox_id=DEFAULT, name="Earlier", target_rules="{}",
                target_hash="x", sequence_version=1, version=1, status="ready", timezone="Europe/London",
                daily_cap=20)
    earned(h, 3)
    earned(h, 1, campaign=other, mailbox=DEFAULT)
    with pytest.raises(aria_actions.ActionRefused) as exc:
        autopilot.grant_business(h.s, h.b, OWNER)
    assert exc.value.status_code == 409 and "1 more" in exc.value.detail
    assert autopilot.status_business(h.s, h.b)["needed"] == 1
    earned(h, 1, campaign=other, mailbox=DEFAULT)
    assert autopilot.grant_business(h.s, h.b, OWNER)["on"] is True
    assert doc(h)["outreach_autosend"]["granted_by"] == OWNER


@pytest.mark.parametrize("kind", ["automatic", "failed", "unknown", "imported", "staff", "other_business"])
def test_only_owner_approved_accepted_live_sends_of_this_business_earn_trust(h, kind):
    """Codex review 1, finding 9."""
    options = {
        "automatic": dict(snapshot={"automation": "outreach_autopilot", "granted_by": OWNER}),
        "failed": dict(state="failed"),
        "unknown": dict(state="unknown"),
        "imported": dict(origin="imported"),
        "staff": dict(snapshot={"user_id": STAFF}),
        "other_business": dict(business=B, campaign=uid("foreign-campaign")),
    }[kind]
    earned(h, 5, **options)
    assert autopilot.status_business(h.s, h.b)["needed"] == 5
    with pytest.raises(aria_actions.ActionRefused):
        autopilot.grant_business(h.s, h.b, OWNER)


@pytest.mark.parametrize("who", [STAFF, uid("platform-admin"), None])
def test_only_the_active_owner_switches_it_on(h, who):
    earned(h)
    with pytest.raises(aria_actions.ActionRefused) as exc:
        autopilot.grant_business(h.s, h.b, who)
    assert exc.value.status_code == 403


def test_with_the_switch_on_every_ready_campaign_sends_by_itself(h):
    """D1: a campaign with no grant of its own sends automatically."""
    cid, made = second_campaign(h)
    on(h)
    assert autopilot.valid_grant(h.s, h.b, cid)[0] is not None
    out = autopilot.send_next(h.s, h.b, cid, moment=NOW, rng=lambda: 0.0)
    assert out["sent"] and len(h.p.sends) == 1
    payload = json.loads(h.s.execute(text("SELECT payload FROM aria_actions WHERE id = :id"),
                                     {"id": out["sent"]}).scalar())
    assert payload["automation"] == "outreach_autopilot" and payload["campaign_id"] == cid
    snapshot = json.loads(h.s.execute(text("SELECT authority_snapshot FROM outreach_messages WHERE action_id = :id"),
                                      {"id": out["sent"]}).scalar())
    assert snapshot["automation"] == "outreach_autopilot" and snapshot["granted_by"] == OWNER


def test_run_due_sends_only_for_this_business(h):
    """Codex review 4: business B is fully sendable but has no switch. A's
    switch is on: only A's email goes, never B's."""
    from out29_second_business import B_ADDRESS, seed_b
    seed_b(h)
    on(h)
    autopilot.run_due(h.s, moment=NOW)
    autopilot.run_due(h.s, moment=NOW + timedelta(minutes=5))
    assert len(h.p.sends) == 1 and all(account == BOX for account, _ in h.p.sends)
    assert not any(B_ADDRESS in json.dumps(m) for _, m in h.p.sends)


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
    assert not (doc(h).get("outreach_autosend") or {}).get("on")


def test_switching_off_also_ends_any_older_campaign_permission(h):
    """Codex review 1, finding 1: one switch means off is off. An OUT-11
    campaign grant held alongside the business switch does not survive it."""
    on(h)
    from test_outreach_autopilot import versions
    autopilot.grant(h.s, h.b, OWNER, CAMPAIGN, versions(h))
    autopilot.revoke_business(h.s, h.b, OWNER)
    assert not (doc(h).get("outreach_autopilot") or {})
    assert autopilot.valid_grant(h.s, h.b, CAMPAIGN)[0] is None
    assert autopilot.send_next(h.s, h.b, CAMPAIGN, moment=NOW)["sent"] is None and not h.p.sends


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


# ---------------------------- the switch rechecked at the send (finding 3) ---

def _meanwhile(h, monkeypatch, change):
    """`change` happens in another session after the reply search, just before
    the claim: the permission must be re-read under the claim's lock."""
    from sqlmodel import Session as S
    real = h.m.search_before_claim

    def search_then_change(*args, **kwargs):
        out = real(*args, **kwargs)
        with S(h.engine) as other:
            change(other)
            other.commit()
        return out
    monkeypatch.setattr(h.m, "search_before_claim", search_then_change)


@pytest.mark.parametrize("change", ["revoked", "owner_left", "owner_deactivated", "entitlement_lost", "paused"])
def test_a_change_during_the_send_stops_it(h, monkeypatch, change):
    on(h)

    def apply(other):
        if change == "revoked":
            autopilot.revoke_business(other, h.b, OWNER)
        elif change == "owner_left":
            other.execute(text("UPDATE business_members SET role = 'member' WHERE user_id = :u"), {"u": OWNER})
        elif change == "owner_deactivated":
            other.execute(text("UPDATE business_members SET is_active = :f WHERE user_id = :u"), {"f": False, "u": OWNER})
        elif change == "entitlement_lost":
            other.execute(text("UPDATE businesses SET feature_flags = :f WHERE id = :b"),
                          {"f": json.dumps({"outreach": False}), "b": A})
        else:
            other.execute(text("UPDATE outreach_settings SET pause_all = :t WHERE business_id = :b"), {"t": True, "b": A})
    _meanwhile(h, monkeypatch, apply)
    out = autopilot.send_next(h.s, h.b, CAMPAIGN, moment=NOW, rng=lambda: 0.0)
    assert out["sent"] is None and h.p.sends == []


def test_a_switch_turned_on_again_by_another_owner_is_theirs(h):
    """Codex review 2, finding 2: after off and on again, each automatic send
    records the permission that holds NOW, not the first one."""
    second = uid("second-owner")
    insert(h.s, "business_members", business_id=A, user_id=second, role="owner", is_active=True)
    h.s.commit()
    on(h)
    autopilot.revoke_business(h.s, h.b, OWNER)
    autopilot.grant_business(h.s, h.b, second)
    out = autopilot.send_next(h.s, h.b, CAMPAIGN, moment=NOW, rng=lambda: 0.0)
    assert out["sent"]
    snapshot = json.loads(h.s.execute(text("SELECT authority_snapshot FROM outreach_messages WHERE action_id = :id"),
                                      {"id": out["sent"]}).scalar())
    assert snapshot["granted_by"] == second
    h.s.execute(text("UPDATE business_members SET is_active = :f WHERE user_id = :u"), {"f": False, "u": second})
    h.s.commit()
    recipients(h, 1)
    later = autopilot.send_next(h.s, h.b, CAMPAIGN, moment=NOW + timedelta(minutes=5), rng=lambda: 0.0)
    assert later["sent"] is None and len(h.p.sends) == 1


@pytest.mark.parametrize("grantor", ["b_owner", "a_owner"])
def test_only_a_businesss_own_owner_can_switch_it_on_for_it(h, grantor):
    """Codex review 3, finding 1: business B is fully sendable. With a switch
    granted by B's own owner, the scheduler sends B's email (the control);
    with one naming A's owner, nothing of B's goes. Permission decides."""
    from out29_second_business import B_ADDRESS, B_OWNER, seed_b
    b = seed_b(h, switch_by=B_OWNER if grantor == "b_owner" else OWNER)
    held = autopilot.valid_grant(h.s, b.business, b.campaign)[0]
    autopilot.run_due(h.s, moment=NOW)
    sent_to_b = [m for account, m in h.p.sends if B_ADDRESS in json.dumps(m)]
    if grantor == "b_owner":
        assert held is not None and len(sent_to_b) == 1
    else:
        assert held is None and sent_to_b == []


def test_a_regrant_during_the_send_is_what_the_send_records(h, monkeypatch):
    """Codex review 3, finding 3: switched off and on again by another owner
    while the reply search runs: the send records the grant that held at the
    claim (its owner and time), not the one read at the start."""
    second = uid("second-owner")
    insert(h.s, "business_members", business_id=A, user_id=second, role="owner", is_active=True)
    h.s.commit()
    on(h)

    def regrant(other):
        autopilot.revoke_business(other, h.b, OWNER)
        autopilot.grant_business(other, h.b, second)
    _meanwhile(h, monkeypatch, regrant)
    out = autopilot.send_next(h.s, h.b, CAMPAIGN, moment=NOW, rng=lambda: 0.0)
    assert out["sent"]
    snapshot = json.loads(h.s.execute(text("SELECT authority_snapshot FROM outreach_messages WHERE action_id = :id"),
                                      {"id": out["sent"]}).scalar())
    current = doc(h)["outreach_autosend"]
    assert snapshot["granted_by"] == second == current["granted_by"]
    assert snapshot["granted_at"] == current["granted_at"]


def test_a_switch_off_during_a_send_is_never_undone(h, monkeypatch):
    """The pace write after a send must not restore a switch turned off meanwhile."""
    from sqlmodel import Session as S
    on(h)
    real = aria_actions.approve

    def approve_then_off(*args, **kwargs):
        out = real(*args, **kwargs)
        with S(h.engine) as other:
            autopilot.revoke_business(other, h.b, OWNER)
        return out
    monkeypatch.setattr(aria_actions, "approve", approve_then_off)
    assert autopilot.send_next(h.s, h.b, CAMPAIGN, moment=NOW, rng=lambda: 0.0)["sent"]
    assert not (doc(h).get("outreach_autosend") or {}).get("on"), "the switch-off stands"


# -------------------------------------------- withdrawing waiting cards ---

def _card_row(h, *, business=A, status="proposed", proposed_by=None, payload=None):
    aid = str(uuid.uuid4())
    insert(h.s, "aria_actions", id=aid, business_id=business, proposed_by=proposed_by, action_type="send_outreach",
           payload=json.dumps(payload or {"campaign_id": CAMPAIGN, "enrolment_id": str(uuid.uuid4())}),
           status=status, expires_at=(NOW + timedelta(hours=72)).isoformat(), created_at=STAMP)
    h.s.commit()
    return aid


def test_switching_on_withdraws_only_arias_own_waiting_cards(h):
    """Codex review 1, finding 10: dismissed exactly Aria's waiting cards of
    this business; the owner's, an automation-raised tap card, an executing
    card and another business's cards are left; and the email Aria's card
    held is the one that then goes."""
    earned(h)
    held_by_owner = recipients(h, 1)[0]
    owner_enrolment = h.s.execute(text("SELECT id FROM outreach_enrolments WHERE prospect_id = :p"),
                                  {"p": held_by_owner}).scalar()
    h.s.rollback()
    arias = aria_actions.propose(h.s, h.b, None, "send_outreach",
                                 {"campaign_id": CAMPAIGN, "enrolment_id": ENROLMENT, "step_id": STEP})["proposal"]
    owners = aria_actions.propose(h.s, h.b, OWNER, "send_outreach",
                                  {"campaign_id": CAMPAIGN, "enrolment_id": str(owner_enrolment), "step_id": STEP},
                                  owner_name="Owner")["proposal"]
    tap = _card_row(h, payload={"campaign_id": CAMPAIGN, "enrolment_id": str(uuid.uuid4()), "raised_by": "automation"})
    marked = _card_row(h, payload={"campaign_id": CAMPAIGN, "enrolment_id": str(uuid.uuid4()),
                                   "automation": "outreach_autopilot"})
    executing = _card_row(h, status="executing")
    foreign = _card_row(h, business=B)
    autopilot.grant_business(h.s, h.b, OWNER)
    assert status_of(h, arias["id"]) == "dismissed"
    assert [status_of(h, c) for c in (owners["id"], tap, marked, executing, foreign)] == \
        ["proposed", "proposed", "proposed", "executing", "proposed"]
    # The harness's fake provider asserts exactly one card is mid-send: retire the synthetic one.
    h.s.execute(text("UPDATE aria_actions SET status = 'done' WHERE id = :id"), {"id": executing})
    h.s.commit()
    out = autopilot.send_next(h.s, h.b, CAMPAIGN, moment=NOW, rng=lambda: 0.0)
    assert out["sent"] and len(h.p.sends) == 1
    sent = json.loads(h.s.execute(text("SELECT payload FROM aria_actions WHERE id = :id"), {"id": out["sent"]}).scalar())
    assert sent["enrolment_id"] == ENROLMENT and EMAIL in json.dumps(h.p.sends[0][1])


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


def test_an_answer_to_a_reply_still_waits_for_the_owner(r):
    """Codex review 1, finding 11: a VALID answer card, with the switch on, is
    never sent by itself; the owner's tap still sends it."""
    import test_outreach_replies as t
    h = r
    t.fact(r)
    t.incoming(r)
    t.scan(r)
    card = t.answer(r)
    on(h)
    autopilot.run_due(h.s, moment=NOW)
    with pytest.raises(aria_actions.ActionRefused):
        aria_actions.approve(h.s, h.b, card["id"], None, version=card["version"])
    assert status_of(h, card["id"]) == "proposed" and h.p.sends == []
    assert aria_actions.approve(h.s, h.b, card["id"], OWNER, version=card["version"])["status"] == "done"
    assert len(h.p.sends) == 1


# ---------------------------------------------- A4 cards for today's room ---

def due_ids(h):
    out = [str(p) for (p,) in h.s.execute(text("SELECT prospect_id FROM outreach_enrolments "
                                                "WHERE business_id = :b AND state = 'active'"), {"b": A})]
    h.s.rollback()
    return out


def sent_on_box(h, n, *, mailbox=BOX, states=("committed",)):
    other = add(h.s, "campaigns", brand_id=add(h.s, "brands", name="Other brand", version=1), mailbox_id=mailbox,
                name="Other", target_rules="{}", target_hash="other", sequence_version=1, version=1,
                status="ready", timezone="Europe/London", daily_cap=20)
    for i in range(n):
        # OUT-30 D2: "sent" means the provider accepted it, so the fixture records when and that it was live.
        message = add(h.s, "messages", campaign_id=other, mailbox_id=mailbox, direction="outbound",
                      state="accepted", kind="initial", origin="live", accepted_at=STAMP)
        add(h.s, "usage_events", operation_key=f"today:{other}:{i}", kind="outreach_emails_sent", quantity=1,
            state=states[i % len(states)], mailbox_id=mailbox, local_send_date="2026-10-23", message_id=message,
            period_start=STAMP, period_end=STAMP)
    h.s.commit()


def cards_on(h, mailbox):
    out = h.s.execute(text("SELECT count(*) FROM aria_actions a JOIN outreach_campaigns c "
                           "ON c.id = json_extract(a.payload, '$.campaign_id') WHERE a.status = 'proposed' "
                           "AND a.action_type = 'send_outreach' AND c.mailbox_id = :m"), {"m": mailbox}).scalar()
    h.s.rollback()
    return out


@pytest.mark.parametrize("states", [("committed",), ("reserved", "unknown", "committed")])
def test_only_as_many_cards_as_today_has_room_for(h, states):
    """The inbox sends 5 today (stage 5); 3 have gone or are held: 2 cards."""
    from services import outreach_research
    recipients(h, 4)
    sent_on_box(h, 3, states=states)
    cards = outreach_research._prepare_cards(h.s, h.b, due_ids(h))
    assert len(cards) == 2


def test_open_cards_use_up_the_room(h):
    from services import outreach_research
    recipients(h, 4)
    sent_on_box(h, 3)
    assert len(outreach_research._prepare_cards(h.s, h.b, due_ids(h))) == 2
    assert outreach_research._prepare_cards(h.s, h.b, due_ids(h)) == []


def test_the_brands_day_limits_the_cards_too(h):
    """The brand's own limit (here 3, all used by its other inbox) leaves no
    room even though this inbox has some."""
    from services import outreach_research
    h.s.execute(text("UPDATE outreach_settings SET business_daily_cap = 3"))
    h.s.commit()
    sent_today(h, 3, BRAND)
    recipients(h, 2)
    assert outreach_research._prepare_cards(h.s, h.b, due_ids(h)) == []


def test_the_brands_remaining_day_is_shared_across_its_inboxes(h):
    """Codex review 2, finding 6: brand limit 5; 1 already sent and 1 card
    already open; two inboxes each with room: 3 new cards in all, not 3 each."""
    from services import outreach_research
    h.s.execute(text("UPDATE outreach_settings SET business_daily_cap = 5"))
    h.s.execute(text("UPDATE outreach_mailboxes SET daily_cap = 20, warmup_stage = 10, sending_days = 6"))
    h.s.commit()
    add(h.s, "mailboxes", mailbox_id=DEFAULT, enabled=True, daily_cap=20, warmup_stage=10, sending_days=6,
        health_status="pass", health_checked_at=STAMP,
        health_evidence=json.dumps({"domain_control": True, "spf": "pass", "dkim": "pass", "dmarc": "pass",
                                    "from_aligned": True}))
    h.s.commit()
    sent_today(h, 1, BRAND)
    aria_actions.propose(h.s, h.b, None, "send_outreach",
                         {"campaign_id": CAMPAIGN, "enrolment_id": ENROLMENT, "step_id": STEP})
    second_campaign(h, mailbox=DEFAULT, due=4, stop_seeded=False)
    recipients(h, 4)
    outreach_research._prepare_cards(h.s, h.b, due_ids(h))
    assert cards_on(h, BOX) + cards_on(h, DEFAULT) == 1 + 3


def test_each_inbox_has_its_own_room(h):
    """Two campaign inboxes: each gets cards up to its own room."""
    from services import outreach_research
    add(h.s, "mailboxes", mailbox_id=DEFAULT, enabled=True, daily_cap=20, warmup_stage=5, sending_days=0,
        health_status="pass", health_checked_at=STAMP,
        health_evidence=json.dumps({"domain_control": True, "spf": "pass", "dkim": "pass", "dmarc": "pass",
                                    "from_aligned": True}))
    h.s.commit()
    second_campaign(h, mailbox=DEFAULT, due=4, stop_seeded=False)
    recipients(h, 3)                         # BOX: the seeded one and 3 more due
    sent_on_box(h, 2)                        # BOX room 3; DEFAULT room 5
    outreach_research._prepare_cards(h.s, h.b, due_ids(h))
    assert cards_on(h, BOX) == 3 and cards_on(h, DEFAULT) == 4


def test_the_longest_waiting_email_gets_the_room(h):
    from services import outreach_research
    newer = recipients(h, 1)[0]
    h.s.execute(text("UPDATE outreach_enrolments SET next_due_at = :t WHERE prospect_id = :p"),
                {"t": (NOW - timedelta(hours=1)).isoformat(), "p": newer})
    h.s.commit()
    sent_on_box(h, 4)                        # room for one
    cards = outreach_research._prepare_cards(h.s, h.b, [newer, PROSPECT])
    assert len(cards) == 1
    payload = json.loads(h.s.execute(text("SELECT payload FROM aria_actions WHERE id = :id"), {"id": cards[0]}).scalar())
    assert payload["enrolment_id"] == ENROLMENT


@pytest.mark.parametrize("moment", [NOW + timedelta(days=1),            # Saturday
                                    NOW + timedelta(days=3, hours=-6)])  # Monday 05:00 UK, before the check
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
