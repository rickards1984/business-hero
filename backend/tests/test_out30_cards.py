"""OUT-30 Part A1 (RED): a person is never offered a card they can't approve,
and no automatic card is left stranded (docs/OUT-30-TICKET.md A1, tests 1-16).

Mike, 11 Dec 2026: "I'm still getting approval cards ... despite it being
switched to automatic ... I just approved it and got 'Outreach is sent only
when the owner approves it'. I am the owner!"

Contract written here first (Codex packet reviews 1-4):
  * outreach_autopilot.card_kind(payload, grant_valid) -> "owner" | "automatic"
    | "automatic_stopped" | "invalid";
  * aria_actions.list_open / get add "kind" and "can_approve" to send_outreach cards;
  * outreach_autopilot.STRANDED_AFTER == 10 minutes;
  * outreach_autopilot.clear_stranded(session, business, moment) -> [card ids cleared],
    conditional dismissal only: no pace, usage, job, message or enrolment change;
  * send_next dismisses its own card on ANY Exception from the self-approve and re-raises;
  * revoke_business / revoke clear still-proposed automatic cards at once.

Every clearing test checks provider calls, the enrolment, usage events, dispatch
jobs and the pace record, not only the card's status (Codex packet review 1).

The OUT-6 harness (SQLite, fake provider, pinned clock Friday 23 Oct 2026 12:00 UK)
and the REAL aria_actions path; no network.
"""
# ruff: noqa: F811 - pytest fixtures imported from the OUT-6 harness are parameters by design
import json
import logging
import uuid
from datetime import timedelta

import pytest
from sqlalchemy import text
from sqlmodel import Session as S

from test_outreach_send import (  # noqa: F401 - fixtures are used by name
    A, BOX, CAMPAIGN, EMAIL, ENROLMENT, NOW, OWNER, STAFF, STEP, database, h, real_aria_actions)
from test_outreach_autopilot import clock
from test_out29_autosend import doc, on, recipients, status_of

from services import aria_actions
from services import outreach_autopilot as autopilot

pytestmark = pytest.mark.usefixtures("real_aria_actions")

ARGS = {"campaign_id": CAMPAIGN, "enrolment_id": ENROLMENT, "step_id": STEP}


# ------------------------------------------------------------- helpers ---

def stranded(h, *, args=None):
    """An automatic card exactly as a crash between propose and approve leaves it."""
    out = aria_actions.propose(h.s, h.b, None, "send_outreach", dict(args or ARGS), automation=autopilot.MARKER)
    assert "proposal" in out, out
    return out["proposal"]


def forged(h, args=None, **payload_changes):
    """A send_outreach card propose would refuse today (legacy or invalid), written directly."""
    out = aria_actions.propose(h.s, h.b, OWNER, "send_outreach", dict(args or ARGS))
    assert "proposal" in out, out
    card = out["proposal"]
    payload = json.loads(h.s.execute(text("SELECT payload FROM aria_actions WHERE id = :i"),
                                     {"i": card["id"]}).scalar())
    for k, v in payload_changes.items():
        if v is ...:
            payload.pop(k, None)
        else:
            payload[k] = v
    h.s.execute(text("UPDATE aria_actions SET payload = :p WHERE id = :i"), {"p": json.dumps(payload), "i": card["id"]})
    h.s.commit()
    return card["id"]


def ledger(h):
    """Everything clearing must never touch, read at once."""
    rows = lambda sql: [tuple(r) for r in h.s.execute(text(sql), {"b": A}).fetchall()]  # noqa: E731
    out = {
        "sends": len(h.p.sends),
        "enrolments": rows("SELECT id, state, next_step, next_due_at FROM outreach_enrolments "
                           "WHERE business_id = :b ORDER BY id"),
        "usage": rows("SELECT id, state FROM outreach_usage_events WHERE business_id = :b ORDER BY id"),
        "jobs": rows("SELECT id, status FROM outreach_dispatch_jobs WHERE business_id = :b ORDER BY id"),
        "messages": rows("SELECT id, state FROM outreach_messages WHERE business_id = :b ORDER BY id"),
        "pace": doc(h).get(autopilot.PACE_KEY),
    }
    h.s.rollback()
    return out


def view(h, card_id):
    return aria_actions.get(h.s, h.b, card_id)


def listed(h):
    return {c["id"]: c for c in aria_actions.list_open(h.s, h.b)}


class Killed(BaseException):
    """The worker process dying mid-attempt: nothing in it runs afterwards."""


# ------------------------------------------------- A1 kinds: test 1 ---

@pytest.mark.parametrize("payload, grant_valid, kind", [
    ({}, True, "owner"),
    ({}, False, "owner"),
    ({"automation": "outreach_autopilot"}, True, "automatic"),
    ({"automation": "outreach_autopilot"}, False, "automatic_stopped"),
    ({"raised_by": "invoice_chasing"}, True, "invalid"),
    ({"automation": "outreach_autopilot", "raised_by": "x"}, True, "invalid"),
    ({"authority_snapshot": {}}, True, "invalid"),                     # present and empty: presence decides
    ({"authority_snapshot": {"user_id": "u"}}, True, "invalid"),
    ({"automation": "invoice_chasing"}, True, "invalid"),              # an unknown marker
    ({"automation": ""}, True, "invalid"),                             # key present, falsy: prepare_claim refuses it
    ({"automation": None}, True, "invalid"),
    ({"automation": ["outreach_autopilot"]}, True, "invalid"),         # not a string
    ({"automation": "outreach_autopilot", "authority_snapshot": None}, True, "invalid"),
    ({"raised_by": ""}, True, "owner"),                                # raised_by is judged by truthiness
    ({"raised_by": None}, True, "owner"),
])
def test_who_can_act_on_a_card(payload, grant_valid, kind):
    assert autopilot.card_kind(payload, grant_valid) == kind


# ----------------------------------------- A1 screens: tests 2-5 ---

def test_only_an_owner_card_offers_approve_and_only_automatic_counts_as_being_sent(h):
    on(h)
    recipients(h, 2)
    auto = stranded(h)
    enrolments = [r[0] for r in h.s.execute(text(
        "SELECT id FROM outreach_enrolments WHERE business_id = :b AND id <> :e AND state = 'active'"),
        {"b": A, "e": ENROLMENT})]
    h.s.rollback()
    owner = aria_actions.propose(h.s, h.b, OWNER, "send_outreach",
                                 dict(ARGS, enrolment_id=enrolments[0]))["proposal"]
    bad = forged(h, dict(ARGS, enrolment_id=enrolments[1]), raised_by="someone")
    cards = listed(h)
    assert (cards[owner["id"]]["kind"], cards[owner["id"]]["can_approve"]) == ("owner", True)
    assert (cards[auto["id"]]["kind"], cards[auto["id"]]["can_approve"]) == ("automatic", False)
    assert (cards[bad]["kind"], cards[bad]["can_approve"]) == ("invalid", False)
    assert view(h, auto["id"])["can_approve"] is False and view(h, owner["id"])["can_approve"] is True


@pytest.mark.parametrize("how, kind, words", [
    ("automatic", "automatic", "sending this one automatically"),
    ("malformed", "invalid", "can't be sent"),
    ("snapshot_populated", "invalid", "can't be sent"),
    ("switched_off", "automatic_stopped", "switched off"),
    ("owner_left", "automatic_stopped", "switched off"),
    ("raised_by", "invalid", "can't be sent"),
    ("snapshot", "invalid", "can't be sent"),
])
def test_a_person_approving_a_card_they_cannot_approve_is_told_why_and_nothing_moves(h, how, kind, words):
    """Test 3: through the API directly, as a stale screen would. The approver is the business's
    CURRENT owner (after "owner_left", the new one: the grantor left, so the switch is void)."""
    on(h)
    approver = OWNER
    if how in ("automatic", "switched_off", "owner_left"):
        card_id = stranded(h)["id"]
        if how == "switched_off":
            h.s.execute(text("UPDATE business_settings SET settings = :s WHERE business_id = :b"),
                        {"s": json.dumps({k: v for k, v in doc(h).items() if k != autopilot.BUSINESS_KEY}), "b": A})
            h.s.commit()
        if how == "owner_left":
            approver = str(uuid.uuid4())
            h.s.execute(text("UPDATE business_members SET is_active = 0 WHERE user_id = :u"), {"u": OWNER})
            h.s.execute(text("INSERT INTO business_members (business_id, user_id, role, is_active) "
                             "VALUES (:b, :u, 'owner', 1)"), {"b": A, "u": approver})
            h.s.commit()
    else:
        card_id = forged(h, **{"raised_by": {"raised_by": "someone"}, "snapshot": {"authority_snapshot": {}},
                               "malformed": {"automation": ["outreach_autopilot"]},
                               "snapshot_populated": {"authority_snapshot": {"user_id": OWNER}}}[how])
    assert view(h, card_id)["kind"] == kind
    before = ledger(h)
    with pytest.raises(aria_actions.ActionRefused) as exc:
        aria_actions.approve(h.s, h.b, card_id, approver, view(h, card_id)["version"])
    assert exc.value.status_code == 403 and words in exc.value.detail
    assert status_of(h, card_id) == "proposed" and ledger(h) == before


def test_a_departed_owner_is_refused_whatever_the_card(h):
    on(h)
    card = stranded(h)
    h.s.execute(text("UPDATE business_members SET is_active = 0 WHERE user_id = :u"), {"u": OWNER})
    h.s.commit()
    with pytest.raises(aria_actions.ActionRefused) as exc:
        aria_actions.approve(h.s, h.b, card["id"], OWNER, card["version"])
    assert exc.value.status_code == 403 and len(h.p.sends) == 0


def test_losing_outreach_makes_a_waiting_automatic_card_stopped(h):
    """Test 1, the grant's derivation: entitlement lost -> automatic_stopped."""
    on(h)
    card = stranded(h)
    h.s.execute(text("UPDATE businesses SET plan_tier = 'starter', subscription_status = 'canceled' WHERE id = :b"),
                {"b": A})
    h.s.commit()
    h.b.plan_tier, h.b.subscription_status = "starter", "canceled"
    assert view(h, card["id"])["kind"] == "automatic_stopped"


def test_an_owner_card_on_screen_re_reads_after_automatic_sending_takes_over(h):
    """Test 4 as written in the packet: an owner card fetched; the switch goes on (OUT-29 A3 withdraws
    Aria's own waiting cards); a fresh automatic card replaces it. The screen's re-read shows no Approve
    on the old card (gone) and none on the new one."""
    from test_out29_autosend import earned
    earned(h)
    old = aria_actions.propose(h.s, h.b, None, "send_outreach", dict(ARGS))["proposal"]   # Aria's, for a tap
    assert view(h, old["id"])["can_approve"] is True
    autopilot.grant_business(h.s, h.b, OWNER)
    assert view(h, old["id"])["status"] == "dismissed"
    new = stranded(h)
    assert (view(h, new["id"])["kind"], view(h, new["id"])["can_approve"]) == ("automatic", False)


def test_a_card_on_screen_re_reads_its_kind_after_automatic_sending_is_switched_off(h):
    """Test 4, the other direction: the single-card get is what the screen re-reads before Approve."""
    on(h)
    card = stranded(h)
    assert view(h, card["id"])["kind"] == "automatic"
    h.s.execute(text("UPDATE business_settings SET settings = :s WHERE business_id = :b"),
                {"s": json.dumps({k: v for k, v in doc(h).items() if k != autopilot.BUSINESS_KEY}), "b": A})
    h.s.commit()
    seen = view(h, card["id"])
    assert seen["kind"] == "automatic_stopped" and seen["can_approve"] is False


@pytest.mark.parametrize("kind", ["automatic", "automatic_stopped", "invalid"])
def test_a_hidden_button_never_frees_an_enrolment(h, kind):
    """Test 5: the duplicate guards count every open card, whatever its kind."""
    on(h)
    if kind == "invalid":
        forged(h, raised_by="someone")
    else:
        stranded(h)
        if kind == "automatic_stopped":
            h.s.execute(text("UPDATE business_settings SET settings = :s WHERE business_id = :b"),
                        {"s": json.dumps({k: v for k, v in doc(h).items() if k != autopilot.BUSINESS_KEY}), "b": A})
            h.s.commit()
    assert ENROLMENT in h.m.open_card_enrolments(h.s, A)


def test_an_executing_card_still_guards_its_enrolment(h, monkeypatch):
    on(h)
    clock(h, monkeypatch)
    h.p.outcome = TimeoutError("quiet")
    autopilot.send_next(h.s, h.b, CAMPAIGN, rng=lambda: 0.0)
    assert ENROLMENT in h.m.open_card_enrolments(h.s, A)
    autopilot.clear_stranded(h.s, h.b, NOW + timedelta(hours=1))
    assert ENROLMENT in h.m.open_card_enrolments(h.s, A)


def test_arias_own_list_of_cards_never_says_an_automatic_card_awaits_the_owner(h):
    import assistant_tools
    on(h)
    stranded(h)
    out = assistant_tools._list_aria_actions(h.engine, A, {})
    meaning = out["actions"][0]["meaning"]
    assert "owner" not in meaning and "automatically" in meaning


# ----------------------------------------- A1 clearing: tests 6-14 ---

def test_an_automatic_card_is_cleared_at_ten_minutes_and_not_before(h, monkeypatch, caplog):
    assert autopilot.STRANDED_AFTER == timedelta(minutes=10)
    on(h)
    at = clock(h, monkeypatch)
    card = stranded(h)
    before = ledger(h)
    at[0] = NOW + timedelta(minutes=9, seconds=59)
    assert autopilot.clear_stranded(h.s, h.b, at[0]) == []
    assert status_of(h, card["id"]) == "proposed"
    at[0] = NOW + timedelta(minutes=10)                                 # exactly ten minutes counts
    with caplog.at_level(logging.INFO):
        assert autopilot.clear_stranded(h.s, h.b, at[0]) == [card["id"]]
    assert status_of(h, card["id"]) == "dismissed"
    assert ledger(h) == before, "clearing touches the card only"
    lines = [r.getMessage() for r in caplog.records if card["id"] in r.getMessage()]
    assert len(lines) == 1 and "automatic" in lines[0] and "10" in lines[0]
    assert not any(EMAIL in r.getMessage() or "Synthetic Ltd" in r.getMessage() or "Person" in r.getMessage()
                   for r in caplog.records)
    assert autopilot.clear_stranded(h.s, h.b, NOW + timedelta(minutes=11)) == []


def test_eleven_minutes_is_cleared_too(h, monkeypatch):
    on(h)
    clock(h, monkeypatch)
    card = stranded(h)
    assert autopilot.clear_stranded(h.s, h.b, NOW + timedelta(minutes=10, seconds=1)) == [card["id"]]


@pytest.mark.parametrize("kind", ["automatic_stopped", "invalid_raised_by", "invalid_snapshot"])
def test_stopped_and_invalid_cards_are_cleared_at_any_age(h, monkeypatch, kind):
    """Test 7."""
    on(h)
    clock(h, monkeypatch)
    if kind == "automatic_stopped":
        card_id = stranded(h)["id"]
        h.s.execute(text("UPDATE business_settings SET settings = :s WHERE business_id = :b"),
                    {"s": json.dumps({k: v for k, v in doc(h).items() if k != autopilot.BUSINESS_KEY}), "b": A})
        h.s.commit()
    else:
        card_id = forged(h, **({"raised_by": "x"} if kind == "invalid_raised_by" else {"authority_snapshot": {}}))
    before = ledger(h)
    assert autopilot.clear_stranded(h.s, h.b, NOW + timedelta(seconds=1)) == [card_id]
    assert status_of(h, card_id) == "dismissed" and ledger(h) == before


def test_an_owner_card_is_never_cleared(h, monkeypatch):
    clock(h, monkeypatch)
    card = aria_actions.propose(h.s, h.b, OWNER, "send_outreach", dict(ARGS))["proposal"]
    assert autopilot.clear_stranded(h.s, h.b, NOW + timedelta(hours=5)) == []
    assert status_of(h, card["id"]) == "proposed"


def test_after_clearing_the_same_email_goes_once_on_the_next_run(h, monkeypatch):
    """Test 8."""
    on(h)
    at = clock(h, monkeypatch)
    stranded(h)
    at[0] = NOW + timedelta(minutes=10)
    autopilot.clear_stranded(h.s, h.b, at[0])
    out = autopilot.send_next(h.s, h.b, CAMPAIGN, rng=lambda: 0.0)
    assert out["sent"] and len(h.p.sends) == 1
    payload = json.loads(h.s.execute(text("SELECT payload FROM aria_actions WHERE id = :i"),
                                     {"i": out["sent"]}).scalar())
    assert payload["enrolment_id"] == ENROLMENT
    h.s.rollback()
    enrolment = h.s.execute(text("SELECT next_step, state FROM outreach_enrolments WHERE id = :e"),
                            {"e": ENROLMENT}).one()
    usage = h.s.execute(text("SELECT state FROM outreach_usage_events")).fetchall()
    jobs = h.s.execute(text("SELECT status FROM outreach_dispatch_jobs")).fetchall()
    h.s.rollback()
    assert int(enrolment[0]) == 1, "moved on to the next email in the sequence"
    assert [u[0] for u in usage] == ["committed"] and [j[0] for j in jobs] == ["completed"]
    due = h.s.execute(text("SELECT next_due_at FROM outreach_enrolments WHERE id = :e"), {"e": ENROLMENT}).scalar()
    h.s.rollback()
    if due is not None:                                   # one-step sequence: normally no next due at all
        from datetime import datetime as _dt
        when = due if isinstance(due, _dt) else _dt.fromisoformat(str(due))
        assert when.replace(tzinfo=when.tzinfo or NOW.tzinfo) > NOW, "nothing more is due now"
    for minutes in (13, 16, 30):                        # later loops never send it again
        at[0] = NOW + timedelta(minutes=minutes)
        autopilot.run_due(h.s, moment=at[0])
    assert len(h.p.sends) == 1


@pytest.mark.parametrize("outcome, status", [
    (TimeoutError("provider went quiet"), "executing"),                # unknown outcome: never retried
    ("accepted", "done"),
    ("definitely_not_accepted", "failed"),
])
def test_once_approval_has_won_clearing_leaves_the_card_and_everything_else_alone(h, monkeypatch, outcome, status):
    """Tests 9-10."""
    on(h)
    at = clock(h, monkeypatch)
    h.p.outcome = outcome
    autopilot.send_next(h.s, h.b, CAMPAIGN, rng=lambda: 0.0)
    (card_id, got), = h.s.execute(text("SELECT id, status FROM aria_actions WHERE business_id = :b"), {"b": A}).fetchall()
    h.s.rollback()
    assert got == status
    before = ledger(h)
    at[0] = NOW + timedelta(minutes=30)
    assert autopilot.clear_stranded(h.s, h.b, at[0]) == []
    assert status_of(h, card_id) == status and ledger(h) == before and len(h.p.sends) == 1
    if status in ("executing", "done"):
        for minutes in (31, 34):                         # an unknown outcome is never retried; a done one moved on
            at[0] = NOW + timedelta(minutes=minutes)
            autopilot.run_due(h.s, moment=at[0])
        assert len(h.p.sends) == 1


def test_another_businesss_stranded_cards_are_never_touched(h, monkeypatch):
    from test_outreach_send import B, uid
    on(h)
    clock(h, monkeypatch)
    foreign = str(uuid.uuid4())
    h.s.execute(text("INSERT INTO aria_actions (id, business_id, proposed_by, action_type, payload, status, expires_at, "
                     "created_at) VALUES (:i, :b, NULL, 'send_outreach', :p, 'proposed', :x, :t)"),
                {"i": foreign, "b": B, "p": json.dumps({"campaign_id": uid("foreign-campaign"),
                                                         "automation": "outreach_autopilot"}),
                 "x": (NOW + timedelta(days=3)).isoformat(), "t": (NOW - timedelta(hours=1)).isoformat()})
    h.s.commit()
    assert autopilot.clear_stranded(h.s, h.b, NOW + timedelta(hours=1)) == []
    assert status_of(h, foreign) == "proposed"


def test_the_scheduler_clears_stranded_cards_before_sending(h, monkeypatch):
    """The wiring: run_due itself clears, then the freed email goes (no explicit helper call)."""
    on(h)
    at = clock(h, monkeypatch)
    card = stranded(h)
    at[0] = NOW + timedelta(minutes=10)
    sent = autopilot.run_due(h.s, moment=at[0])
    assert status_of(h, card["id"]) == "dismissed"
    assert len(sent) == 1 and len(h.p.sends) == 1


def test_clearing_that_wins_during_the_reply_search_stops_the_send(h, monkeypatch):
    """Test 11: the attempt has searched for replies and not yet claimed; a sweep (judging the card ten
    minutes old) dismisses it in between. The claim must then refuse because the card is no longer
    proposed: nothing sent, nothing reserved, the enrolment unchanged, the attempt's own slot released.
    The sweep runs AFTER the search wrapper returns (the wrapper turns errors into "search unavailable",
    so a sweep inside the provider call would prove nothing), and the clock does not move (an expired
    pace slot would be a second, different reason to refuse; Codex test review 1)."""
    on(h)
    clock(h, monkeypatch)
    before = ledger(h)
    real_search, real_prepare = h.m.search_before_claim, h.m.prepare_claim
    seen = {}

    def search_then_sweep(*args, **kwargs):
        out = real_search(*args, **kwargs)
        with S(h.engine) as other:
            seen["cleared"] = autopilot.clear_stranded(other, h.b, NOW + timedelta(minutes=10))
        return out

    def prepare_records(*args, **kwargs):
        try:
            return real_prepare(*args, **kwargs)
        except Exception as exc:
            seen["prepare_refused"] = exc
            raise
    monkeypatch.setattr(h.m, "search_before_claim", search_then_sweep)
    monkeypatch.setattr(h.m, "prepare_claim", prepare_records)
    out = autopilot.send_next(h.s, h.b, CAMPAIGN, rng=lambda: 0.0)
    assert len(seen["cleared"]) == 1, "the sweep really dismissed the card"
    assert "prepare_refused" in seen, "the claim was reached and refused"
    refusal = seen["prepare_refused"]
    assert isinstance(refusal, aria_actions.ActionRefused) and refusal.status_code in (404, 409), \
        "refused because the card is no longer proposed, not for some other reason"
    assert out["sent"] is None and len(h.p.sends) == 0
    after = ledger(h)
    assert {k: after[k] for k in ("enrolments", "usage", "jobs", "messages")} == \
        {k: before[k] for k in ("enrolments", "usage", "jobs", "messages")}
    assert (after["pace"] or {}).get("token") == (before["pace"] or {}).get("token"), "own slot released"


def test_two_sweepers_at_once_each_card_is_cleared_once_without_error(h, monkeypatch):
    """Test 12: the second finds approval or the first already won (409) and moves on."""
    on(h)
    clock(h, monkeypatch)
    card = stranded(h)
    real = aria_actions.dismiss
    inner = {}

    def first_dismiss_races(session, business, action_id):
        if "started" not in inner:
            inner["started"] = True                      # set BEFORE the competing sweep: no recursion
            with S(h.engine) as other:
                inner["cleared"] = autopilot.clear_stranded(other, h.b, NOW + timedelta(minutes=10))
        return real(session, business, action_id)
    monkeypatch.setattr(aria_actions, "dismiss", first_dismiss_races)
    outer = autopilot.clear_stranded(h.s, h.b, NOW + timedelta(minutes=10))
    assert inner["cleared"] == [card["id"]] and outer == []
    assert status_of(h, card["id"]) == "dismissed"


def test_clearing_never_touches_a_newer_pace_slot(h, monkeypatch):
    """Test 13: another attempt's token and last_claim_at survive a sweep."""
    on(h)
    recipients(h, 1)
    at = clock(h, monkeypatch)
    stranded(h)
    at[0] = NOW + timedelta(minutes=9)
    assert autopilot.send_next(h.s, h.b, CAMPAIGN, rng=lambda: 0.0)["sent"]  # the other recipient goes
    pace = doc(h).get(autopilot.PACE_KEY)
    assert pace and pace.get("last_claim_at")
    at[0] = NOW + timedelta(minutes=10)
    assert len(autopilot.clear_stranded(h.s, h.b, at[0])) == 1
    assert doc(h).get(autopilot.PACE_KEY) == pace


def test_a_worker_that_died_after_proposing_is_cleared_on_restart(h, monkeypatch):
    """Test 14: no token in hand after a restart; the pace record is left to expire."""
    on(h)
    clock(h, monkeypatch)
    real = aria_actions.approve

    def dies(*args, **kwargs):
        raise Killed()
    monkeypatch.setattr(aria_actions, "approve", dies)
    with pytest.raises(Killed):
        autopilot.send_next(h.s, h.b, CAMPAIGN, rng=lambda: 0.0)
    monkeypatch.setattr(aria_actions, "approve", real)
    h.s.rollback()
    clock(h, monkeypatch, start=NOW + timedelta(minutes=10))
    (card_id,), = h.s.execute(text("SELECT id FROM aria_actions WHERE status = 'proposed'")).fetchall()
    h.s.rollback()
    pace = doc(h).get(autopilot.PACE_KEY)
    assert pace and pace.get("token"), "the dead attempt's slot is still recorded"
    assert autopilot.clear_stranded(h.s, h.b, NOW + timedelta(minutes=10)) == [card_id]
    assert doc(h).get(autopilot.PACE_KEY) == pace, "clearing leaves the pace alone; it expires by itself"
    assert autopilot.send_next(h.s, h.b, CAMPAIGN, rng=lambda: 0.0)["sent"] and len(h.p.sends) == 1


# ----------------------------------------- A1 send_next: test 15 ---

def test_any_error_in_the_self_approve_dismisses_the_card_releases_the_slot_and_is_raised(h, monkeypatch):
    """ActionRefused keeps today's behaviour (dismissed, slot released, returned as `waiting`);
    any OTHER Exception is handled the same way and then re-raised (ticket A1)."""
    on(h)
    clock(h, monkeypatch)
    pace_before = doc(h).get(autopilot.PACE_KEY)
    before = ledger(h)

    def breaks(*args, **kwargs):
        raise RuntimeError("connection lost")
    monkeypatch.setattr(aria_actions, "approve", breaks)
    with pytest.raises(RuntimeError):
        autopilot.send_next(h.s, h.b, CAMPAIGN, rng=lambda: 0.0)
    h.s.rollback()
    statuses = [r[0] for r in h.s.execute(text("SELECT status FROM aria_actions")).fetchall()]
    h.s.rollback()
    assert statuses == ["dismissed"] and len(h.p.sends) == 0
    assert (doc(h).get(autopilot.PACE_KEY) or {}).get("token") == (pace_before or {}).get("token")
    after = ledger(h)
    assert {k: after[k] for k in ("enrolments", "usage", "jobs", "messages")} == \
        {k: before[k] for k in ("enrolments", "usage", "jobs", "messages")}


def test_an_error_after_the_send_was_claimed_never_undoes_it(h, monkeypatch):
    """The approve committed (done) and THEN something raised: the card stays done, nothing is dismissed,
    nothing is sent again."""
    on(h)
    at = clock(h, monkeypatch)
    real = aria_actions.approve

    def sends_then_breaks(*args, **kwargs):
        real(*args, **kwargs)
        raise RuntimeError("lost the connection after commit")
    monkeypatch.setattr(aria_actions, "approve", sends_then_breaks)
    with pytest.raises(RuntimeError):
        autopilot.send_next(h.s, h.b, CAMPAIGN, rng=lambda: 0.0)
    h.s.rollback()
    monkeypatch.setattr(aria_actions, "approve", real)
    assert [r[0] for r in h.s.execute(text("SELECT status FROM aria_actions")).fetchall()] == ["done"]
    h.s.rollback()
    at[0] = NOW + timedelta(minutes=15)
    autopilot.run_due(h.s, moment=at[0])
    assert len(h.p.sends) == 1


def test_an_error_never_releases_a_newer_attempts_slot(h, monkeypatch):
    on(h)
    clock(h, monkeypatch)

    def newer_takes_the_slot_then_breaks(*args, **kwargs):
        with S(h.engine) as other:
            d = json.loads(other.execute(text("SELECT settings FROM business_settings WHERE business_id = :b"),
                                         {"b": A}).scalar() or "{}")
            d[autopilot.PACE_KEY] = {"token": "newer", "next_at": (NOW + timedelta(minutes=5)).isoformat()}
            other.execute(text("UPDATE business_settings SET settings = :s WHERE business_id = :b"),
                          {"s": json.dumps(d), "b": A})
            other.commit()
        raise RuntimeError("connection lost")
    monkeypatch.setattr(aria_actions, "approve", newer_takes_the_slot_then_breaks)
    with pytest.raises(RuntimeError):
        autopilot.send_next(h.s, h.b, CAMPAIGN, rng=lambda: 0.0)
    h.s.rollback()
    assert doc(h)[autopilot.PACE_KEY]["token"] == "newer"


@pytest.mark.parametrize("outcome, status", [(TimeoutError("quiet"), "executing"), ("definitely_not_accepted", "failed")])
def test_a_returned_failed_or_executing_card_is_left_as_it_is(h, monkeypatch, outcome, status):
    on(h)
    clock(h, monkeypatch)
    h.p.outcome = outcome
    autopilot.send_next(h.s, h.b, CAMPAIGN, rng=lambda: 0.0)
    statuses = [r[0] for r in h.s.execute(text("SELECT status FROM aria_actions")).fetchall()]
    h.s.rollback()
    assert statuses == [status]


# ----------------------------------------- A1 switching off: test 16 ---

@pytest.mark.parametrize("how", ["business", "campaign"])
def test_switching_off_clears_waiting_automatic_cards_at_once_and_owner_cards_follow(h, monkeypatch, how):
    from services import outreach_research
    from test_outreach_autopilot import versions
    if how == "business":
        on(h)
    else:
        from test_out29_autosend import earned
        earned(h)
        autopilot.grant(h.s, h.b, OWNER, CAMPAIGN, versions(h))
    clock(h, monkeypatch)
    card = stranded(h)
    payload_before = h.s.execute(text("SELECT payload FROM aria_actions WHERE id = :i"), {"i": card["id"]}).scalar()
    h.s.rollback()
    if how == "business":
        autopilot.revoke_business(h.s, h.b, OWNER)
    else:
        autopilot.revoke(h.s, h.b, OWNER, CAMPAIGN)
    assert status_of(h, card["id"]) == "dismissed"
    assert h.s.execute(text("SELECT payload FROM aria_actions WHERE id = :i"), {"i": card["id"]}).scalar() == payload_before
    h.s.rollback()
    raised = outreach_research._prepare_cards(h.s, h.b, [r[0] for r in h.s.execute(text(
        "SELECT prospect_id FROM outreach_enrolments WHERE business_id = :b AND state = 'active'"), {"b": A})])
    assert len(raised) == 1
    owner_card = listed(h)
    assert [c["kind"] for c in owner_card.values()] == ["owner"]
    assert len(h.p.sends) == 0, "switching off never sends"


def test_switching_off_with_no_room_left_today_raises_no_owner_cards(h, monkeypatch):
    from services import outreach_research
    from test_out29_autosend import sent_on_box
    on(h)
    clock(h, monkeypatch)
    stranded(h)
    sent_on_box(h, 5)                                     # the inbox's 5 are used
    autopilot.revoke_business(h.s, h.b, OWNER)
    assert outreach_research._prepare_cards(h.s, h.b, [r[0] for r in h.s.execute(text(
        "SELECT prospect_id FROM outreach_enrolments WHERE business_id = :b AND state = 'active'"), {"b": A})]) == []


def test_staff_never_see_an_approve_button_on_an_automatic_card_either(h):
    on(h)
    card = stranded(h)
    with pytest.raises(aria_actions.ActionRefused) as exc:
        aria_actions.approve(h.s, h.b, card["id"], STAFF, card["version"])
    assert exc.value.status_code == 403 and len(h.p.sends) == 0
