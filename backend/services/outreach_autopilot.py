"""OUT-11 — auto-approve outreach (docs/OUT-11-TICKET.md); OUT-29 A3/A5 —
one switch for the whole business and a 90–120 second gap (docs/OUT-29-TICKET.md).

A standing permission, per campaign, that the owner grants once trust is
earned (5 emails approved by hand and accepted). While valid, Aria prepares
due emails and approves them herself, one at a time and spread out. The
permission is re-read FRESH at the moment of every send: who granted it,
whether they are still the active owner, the campaign's wording and sender
versions, and the business's entitlement. Answers to replies are never
automatic. Every OUT-6 send rule still applies inside the claim.
"""

import logging
import random
from datetime import datetime, timedelta
from types import SimpleNamespace
from typing import Callable, Optional
from zoneinfo import ZoneInfo

from fastapi import HTTPException
from sqlalchemy import text

from services import aria_actions
from services import outreach_send as send
from services import outreach_setup as setup
from services.chase_replies import _parse

KEY, PACE_KEY = "outreach_autopilot", "outreach_autopilot_pace"
BUSINESS_KEY, OFFER_KEY = "outreach_autosend", "outreach_autosend_offer_dismissed_at"   # OUT-29 A3
OFFER_AGAIN = timedelta(days=7)
SENDING = ("ready", "running")
PACE_TOKEN = "outreach_autopilot_pace_token"   # session.info: the slot this attempt reserved
MARKER = "outreach_autopilot"
TRUST_NEEDED = 5                                   # decision A
# Decision C, changed by Mike on 10 Dec 2026 (OUT-29 D3): 90–120 seconds apart.
MIN_GAP, RANDOM_GAP = timedelta(seconds=90), timedelta(seconds=30)
LONDON = ZoneInfo("Europe/London")
refuse = setup.refuse
logger = logging.getLogger(__name__)
STRANDED_AFTER = timedelta(minutes=10)   # OUT-30 A1: an automatic card older than this was never approved


def now() -> datetime:
    return send.now()


def _grants(session, bid: str) -> dict:
    return dict(setup._settings_doc(session, bid).get(KEY) or {})


def manual_accepted(session, bid: str, campaign_id: str) -> int:
    """Sends in this campaign that the OWNER approved by hand and the
    provider accepted. Automatic sends never earn trust."""
    count = 0
    for (snapshot,) in session.execute(text(
            "SELECT authority_snapshot FROM outreach_messages WHERE business_id = :b AND campaign_id = :c "
            "AND direction = 'outbound' AND origin = 'live' AND state = 'accepted'"),
            {"b": bid, "c": str(campaign_id)}):
        snap = send.loads(snapshot) or {}
        if snap.get("user_id") and not snap.get("automation"):
            count += 1
    return count


def _entitled(session, bid: str) -> bool:
    row = session.execute(text(
        "SELECT plan_tier, feature_flags, subscription_status, is_active, trial_ends_at FROM businesses "
        "WHERE id = :b"), {"b": bid}).mappings().first()
    if row is None:
        return False
    business = SimpleNamespace(**row)
    business.feature_flags = send.loads(business.feature_flags) or {}
    business.trial_ends_at = _parse(business.trial_ends_at)
    from auth import assert_feature_access
    try:
        assert_feature_access(business, "outreach")
    except HTTPException:
        return False
    return True


def valid_grant(session, business, campaign_id, *, lock: bool = False):
    """(grant, None) when the permission still holds RIGHT NOW, else
    (None, reason). Never trusts anything cached."""
    bid = str(business.id)
    whole = _business_grant(session, bid)
    if whole:
        return _valid_business_grant(session, business, whole, campaign_id, lock=lock)
    grant = _grants(session, bid).get(str(campaign_id))
    if not grant:
        return None, "Automatic sending is off for this campaign"
    found = send.rows(session, "outreach_campaigns", bid, "AND id = :c", {"c": str(campaign_id)}, lock)
    if not found:
        return None, "Campaign unavailable"
    c = found[0]
    if (int(c["version"]) != int(grant["campaign_version"])
            or int(c["sequence_version"]) != int(grant["sequence_version"])
            or str(c["mailbox_id"]) != str(grant["mailbox_id"])):
        return None, "The campaign's wording or sender changed: review it and switch automatic sending on again"
    owner = SimpleNamespace(id=bid)
    if not aria_actions._is_active_owner(session, owner, grant["granted_by"], lock=lock):
        return None, "The owner who allowed automatic sending is no longer the active owner"
    if not _entitled(session, bid):
        return None, "Outreach isn't switched on for this business"
    return grant, None


def _business_grant(session, bid: str) -> Optional[dict]:
    grant = setup._settings_doc(session, bid).get(BUSINESS_KEY) or {}
    return dict(grant) if grant.get("on") and grant.get("granted_by") else None


def _valid_business_grant(session, business, whole: dict, campaign_id, *, lock: bool = False):
    """OUT-29 A3: the business-wide switch, re-read FRESH like a campaign
    grant: the grantor still this business's active owner, the business
    entitled, and the campaign this business's, ready, with approved wording
    (OUT-28 E3: an edit the owner saved is approved; it doesn't switch off)."""
    bid = str(business.id)
    found = send.rows(session, "outreach_campaigns", bid, "AND id = :c", {"c": str(campaign_id)}, lock)
    if not found:
        return None, "Campaign unavailable"
    if found[0]["status"] not in SENDING:
        return None, "This campaign isn't ready to send"
    owner = SimpleNamespace(id=bid)
    if not aria_actions._is_active_owner(session, owner, whole["granted_by"], lock=lock):
        return None, "The owner who switched on automatic sending is no longer the active owner"
    if not _entitled(session, bid):
        return None, "Outreach isn't switched on for this business"
    return {**whole, "scope": "business", "campaign_id": str(campaign_id)}, None


def manual_accepted_business(session, bid: str) -> int:
    """R4: emails in THIS business approved by an owner by hand and accepted
    by the provider, in any campaign and inbox. Automatic sends, failed or
    unknown outcomes, imported history and a non-owner's approval never count."""
    owners = {str(u) for (u,) in session.execute(text(
        "SELECT user_id FROM business_members WHERE business_id = :b AND role = 'owner'"), {"b": bid})}
    count = 0
    for (snapshot,) in session.execute(text(
            "SELECT authority_snapshot FROM outreach_messages WHERE business_id = :b "
            "AND direction = 'outbound' AND origin = 'live' AND state = 'accepted'"), {"b": bid}):
        snap = send.loads(snapshot) or {}
        if snap.get("user_id") and not snap.get("automation") and str(snap["user_id"]) in owners:
            count += 1
    return count


def grant_business(session, business, user) -> dict:
    """The owner switches on automatic sending for the whole business, once
    they have approved TRUST_NEEDED emails themselves. Aria's own waiting
    cards are then withdrawn so she can send those emails herself."""
    setup._authority(session, business, user)
    bid = str(business.id)
    earned = manual_accepted_business(session, bid)
    if earned < TRUST_NEEDED:
        more = TRUST_NEEDED - earned
        refuse(409, f"Approve {more} more email{'' if more == 1 else 's'} yourself first")
    doc = setup._settings_doc(session, bid)
    moment = now()
    doc[BUSINESS_KEY] = {"on": True, "granted_by": str(user), "granted_at": moment.isoformat()}
    doc.pop(OFFER_KEY, None)
    setup._save_settings_doc(session, bid, doc)
    session.commit()
    withdrawn = _withdraw_arias_cards(session, business)
    return {"on": True, "granted_at": moment.isoformat(), "withdrawn": withdrawn}


def _withdraw_arias_cards(session, business) -> int:
    """This business's waiting send cards that Aria raised for a tap: not the
    owner's, not an automation's own, not one being sent."""
    bid, gone = str(business.id), 0
    rows = session.execute(text(
        "SELECT id, payload FROM aria_actions WHERE business_id = :b AND action_type = 'send_outreach' "
        "AND status = 'proposed' AND proposed_by IS NULL"), {"b": bid}).fetchall()
    session.rollback()
    for ident, raw in rows:
        payload = send.loads(raw) or {}
        if payload.get("raised_by") or payload.get("automation"):
            continue
        try:
            aria_actions.dismiss(session, business, str(ident))
            gone += 1
        except aria_actions.ActionRefused:
            session.rollback()
    return gone


def revoke_business(session, business, user) -> dict:
    """Off is off: the business switch and every OUT-11 campaign grant."""
    setup._authority(session, business, user, growth=False)
    bid = str(business.id)
    doc = setup._settings_doc(session, bid)
    doc.pop(BUSINESS_KEY, None)
    doc.pop(KEY, None)
    setup._save_settings_doc(session, bid, doc)
    session.commit()
    clear_stranded(session, business, spare_in_flight=True)   # OUT-30 A1: waiting automatic cards are now "stopped"
    return {"on": False}


def dismiss_offer(session, business, user) -> dict:
    """The owner says "not now" to Aria's ask; she asks again in a week."""
    setup._authority(session, business, user, growth=False)
    bid = str(business.id)
    doc = setup._settings_doc(session, bid)
    doc[OFFER_KEY] = now().isoformat()
    setup._save_settings_doc(session, bid, doc)
    session.commit()
    return {"offer": False}


def status_business(session, business) -> dict:
    bid = str(business.id)
    doc = setup._settings_doc(session, bid)
    whole = _business_grant(session, bid)
    earned = manual_accepted_business(session, bid)
    valid, reason = None, None
    if whole:
        owner = SimpleNamespace(id=bid)
        valid = aria_actions._is_active_owner(session, owner, whole["granted_by"]) and _entitled(session, bid)
        reason = None if valid else "The owner who switched it on is no longer the active owner, or outreach is off"
    # Codex code review 1: OUT-11 campaign grants made before the business
    # switch still send. Shown, and switched off by the same "Switch off".
    legacy = [cid for cid in (doc.get(KEY) or {}) if valid_grant(session, business, cid)[0] is not None] if not whole else []
    dismissed = _parse(doc.get(OFFER_KEY))
    offer = (not whole and not legacy and earned >= TRUST_NEEDED
             and (dismissed is None or now() - dismissed >= OFFER_AGAIN))
    session.rollback()
    return {"on": bool(whole), "valid": bool(valid), "reason": reason, "earned": earned,
            "campaign_grants": len(legacy),
            "needed": max(0, TRUST_NEEDED - earned), "offer": offer,
            "granted_by": (whole or {}).get("granted_by"), "granted_at": (whole or {}).get("granted_at")}


def grant(session, business, user, campaign_id, data: dict) -> dict:
    setup._authority(session, business, user)
    bid = str(business.id)
    c = send.one(session, "outreach_campaigns", bid, campaign_id, True)
    send.require(int(c["version"]) == int(data.get("version", -1))
                 and int(c["sequence_version"]) == int(data.get("sequence_version", -1)),
                 "The campaign changed since you looked: review it again", 409)
    earned = manual_accepted(session, bid, str(c["id"]))
    if earned < TRUST_NEEDED:
        refuse(409, f"Approve this campaign's first {TRUST_NEEDED} emails yourself first "
                    f"({TRUST_NEEDED - earned} to go)")
    doc = setup._settings_doc(session, bid)
    moment = now()
    doc.setdefault(KEY, {})[str(c["id"])] = {
        "granted_by": str(user), "granted_at": moment.isoformat(), "campaign_version": int(c["version"]),
        "sequence_version": int(c["sequence_version"]), "mailbox_id": str(c["mailbox_id"])}
    setup._save_settings_doc(session, bid, doc)
    session.commit()
    return {"campaign_id": str(c["id"]), "granted_at": moment.isoformat()}


def revoke(session, business, user, campaign_id) -> dict:
    setup._authority(session, business, user, growth=False)
    bid = str(business.id)
    doc = setup._settings_doc(session, bid)
    (doc.get(KEY) or {}).pop(str(campaign_id), None)
    setup._save_settings_doc(session, bid, doc)
    session.commit()
    clear_stranded(session, business, spare_in_flight=True)
    return {"campaign_id": str(campaign_id), "enabled": False}


def status(session, business) -> dict:
    bid = str(business.id)
    grants = _grants(session, bid)
    out = {}
    for c in send.rows(session, "outreach_campaigns", bid):
        cid = str(c["id"])
        earned = manual_accepted(session, bid, cid)
        held, reason = valid_grant(session, business, cid)
        g = grants.get(cid) or {}
        out[cid] = {"enabled": bool(g), "valid": bool(held), "reason": None if held else (reason if g else None),
                    "manual_accepted": earned, "needed": max(0, TRUST_NEEDED - earned),
                    "granted_by": g.get("granted_by"), "granted_at": g.get("granted_at")}
    session.rollback()
    return out


def _lock(session, bid: str) -> None:
    """The shared business lock (OUT-6's order) for pace and settings writes."""
    if not send.pg(session):
        session.execute(text("UPDATE business_settings SET business_id = business_id WHERE business_id = :b"), {"b": bid})
    send.lock_business(session, bid)


def _reserve_pace(session, bid: str, moment: datetime, gap: timedelta):
    """Claim the business's next automatic-send slot BEFORE sending, under the
    lock, changing only the pace key (Codex OUT-11 review 1: pace written
    after the send let two runs both send, and a whole-document write could
    restore a permission revoked meanwhile). Returns (token, previous) or
    (None, waiting message)."""
    import uuid as _uuid
    _lock(session, bid)
    doc = setup._settings_doc(session, bid)
    current = doc.get(PACE_KEY) or {}
    pace = _parse(current.get("next_at"))
    if pace and moment < pace:
        session.rollback()
        minutes = max(1, int((pace - moment).total_seconds() // 60) + 1)
        return None, f"Next automatic email in about {minutes} minute(s)"
    token = _uuid.uuid4().hex
    kept = {"last_claim_at": current["last_claim_at"]} if current.get("last_claim_at") else {}
    doc[PACE_KEY] = {**kept, "next_at": (moment + gap).isoformat(), "token": token, "reserved_at": moment.isoformat()}
    setup._save_settings_doc(session, bid, doc)
    session.commit()
    return token, current


def _release_pace(session, bid: str, token: str, previous: dict) -> None:
    """A send that did not happen gives its slot back, if still ours."""
    _lock(session, bid)
    doc = setup._settings_doc(session, bid)
    if (doc.get(PACE_KEY) or {}).get("token") == token:
        if previous:
            doc[PACE_KEY] = previous
        else:
            doc.pop(PACE_KEY, None)
        setup._save_settings_doc(session, bid, doc)
    session.commit()


def claim_pace(session, bid: str, at: datetime) -> None:
    """At the send boundary (Codex OUT-11 review 3 P1): called inside the
    claim, holding its business lock, with `at` read under that lock. The
    attempt must still own the current slot, the slot must not have expired,
    and the last automatic claim must be at least MIN_GAP ago; the claim time
    is then recorded in the same transaction as the claim. So a delayed or
    superseded attempt can never send outside its slot, and two automatic
    sends are never closer than MIN_GAP, whatever the schedulers do."""
    token = session.info.pop(PACE_TOKEN, None)
    doc = setup._settings_doc(session, bid)
    pace = doc.get(PACE_KEY) or {}
    if not token or pace.get("token") != token:
        raise aria_actions.ActionRefused(409, "Another automatic email took this slot")
    until = _parse(pace.get("next_at"))
    if until is None or at >= until:
        raise aria_actions.ActionRefused(409, "This automatic email missed its slot; it goes in a later one")
    last = _parse(pace.get("last_claim_at"))
    if last is not None and at < last + MIN_GAP:
        raise aria_actions.ActionRefused(409, "Too soon after the last automatic email")
    doc[PACE_KEY] = {**pace, "last_claim_at": at.isoformat()}
    setup._save_settings_doc(session, bid, doc)



# ---- OUT-30 A1: who can act on a proposed send_outreach card ----------------

def card_kind(payload, grant_valid: bool) -> str:
    """Who can act on a proposed `send_outreach` card: "owner" (a person taps
    Approve), "automatic" (Aria is sending it under the standing permission),
    "automatic_stopped" (that permission no longer holds) or "invalid" (it
    can never be sent). `authority_snapshot` and `automation` are judged by key
    presence, as prepare_claim does; `raised_by` by truthiness."""
    if not isinstance(payload, dict):
        return "invalid"
    if "authority_snapshot" in payload or payload.get("raised_by"):
        return "invalid"
    if "automation" not in payload:
        return "owner"
    marker = payload["automation"]
    if not isinstance(marker, str) or marker != MARKER:
        return "invalid"
    return "automatic" if grant_valid else "automatic_stopped"


def kind_of(session, business, payload, cache: Optional[dict] = None) -> str:
    """card_kind with the grant re-read right now (never cached across calls;
    `cache` only spares a list of cards the same read twice)."""
    valid = False
    if isinstance(payload, dict) and payload.get("automation") == MARKER:
        cid = str(payload.get("campaign_id"))
        if cache is not None and cid in cache:
            valid = cache[cid]
        else:
            valid = valid_grant(session, business, cid)[0] is not None
            if cache is not None:
                cache[cid] = valid
    return card_kind(payload, valid)


def clear_stranded(session, business, moment: Optional[datetime] = None, *, spare_in_flight: bool = False) -> list:
    """OUT-30 A1: clear this business's waiting send cards that nothing will
    ever approve: an automatic card older than STRANDED_AFTER (its attempt died
    between propose and approve), and an automatic_stopped or invalid card of
    any age. Each goes through aria_actions.dismiss, a conditional
    `proposed -> dismissed` UPDATE with no other lock: if approval won, it
    answers 409 and the card is left alone. Nothing else is touched: no
    enrolment, usage, job, message or pace record."""
    moment = moment or now()
    bid = str(business.id)
    spare_after = None
    if spare_in_flight:
        # Called from a switch-off: an attempt that holds the pace slot right now may be
        # between propose and approve. Its approve re-reads the permission under lock and
        # refuses if it is off (then send_next dismisses the card itself), or sends if it
        # was switched back on at once. The next run's sweep clears it if the attempt died.
        pace = setup._settings_doc(session, bid).get(PACE_KEY) or {}
        session.rollback()
        slot, reserved, claimed = _parse(pace.get("next_at")), _parse(pace.get("reserved_at")), _parse(pace.get("last_claim_at"))
        # In flight = a slot reserved and not yet claimed. An ordinary cooldown after a send (its claim
        # is recorded at or after its reservation) is not in flight: its cards are cleared.
        # Only the in-flight attempt's OWN card (raised at or after its reservation) is spared; a legacy
        # record with no `reserved_at` cannot say which card that is, so it spares nothing.
        if slot is not None and moment < slot and pace.get("token") and reserved is not None and (
                claimed is None or claimed < reserved):
            spare_after = reserved
    found = session.execute(text(
        "SELECT id, payload, created_at FROM aria_actions WHERE business_id = :b "
        "AND action_type = 'send_outreach' AND status = 'proposed' ORDER BY created_at, id"),
        {"b": bid}).fetchall()
    session.rollback()
    cache, cleared = {}, []
    for ident, raw, created in found:
        kind = kind_of(session, business, send.loads(raw) or {}, cache)
        session.rollback()
        made = _parse(created)
        age = moment - made if made else None
        if spare_after is not None and made is not None and made >= spare_after:
            continue
        if kind == "owner" or (kind == "automatic" and (age is None or age < STRANDED_AFTER)):
            continue
        try:
            aria_actions.dismiss(session, business, str(ident))
        except aria_actions.ActionRefused:
            session.rollback()          # approval (or another sweeper) won: leave it
            continue
        cleared.append(str(ident))
        logger.info("Cleared outreach card %s: kind=%s, waiting %d minutes", ident, kind,
                    int(age.total_seconds() // 60) if age else -1)
    return cleared


def _sendable(session, bid: str, e, moment: datetime) -> bool:
    """False for a due enrolment whose person can never be sent to now: opted
    out (by address or domain), already replied, or past their first-email
    deadline. The scheduler skips them, so one cannot hold its campaign back,
    and "Coming up" never shows them. (prepare_claim still refuses them.)"""
    found = send.rows(session, "outreach_prospects", bid, "AND id = :p", {"p": str(e["prospect_id"])})
    if not found:
        return False
    p = found[0]
    try:
        from services import outreach_erasure
        if not outreach_erasure.first_send_allowed(p, moment):
            return False
        address = send._address(p["email"])
        for kind, value in (("email", p["email"]), ("domain", address.split("@")[-1])):
            digest = send.suppression_digest(bid, kind, value)
            if send.rows(session, "outreach_suppressions", bid,
                         "AND key_type = :k AND (key_digest = :d OR key_digest = :s)",
                         {"k": kind, "d": digest, "s": p["email_key"] if kind == "email" else digest}):
                return False
    except send.ActionRefused:
        return True          # cannot tell (no key configured): let the claim decide
    return not send.rows(session, "outreach_replies", bid, "AND prospect_id = :p", {"p": str(p["id"])})


def due_enrolments(session, bid: str, campaign_id: str, moment: datetime, skip=frozenset()):
    """THE selection: this campaign's due, sendable enrolments with no open card,
    in the order the scheduler takes them (soonest due, then id). send_next
    takes the first; plan() walks the rest, so the two cannot drift."""
    open_for = send.open_card_enrolments(session, bid)   # OUT-24: ids only, one query
    for e in send.rows(session, "outreach_enrolments", bid,
                       "AND campaign_id = :c AND state = 'active' AND takeover_at IS NULL ORDER BY next_due_at, id",
                       {"c": campaign_id}):
        due = _parse(e["next_due_at"])
        if due and due <= moment and str(e["id"]) not in open_for and str(e["id"]) not in skip \
                and _sendable(session, bid, e, moment):
            yield e


def _due_enrolment(session, bid: str, campaign_id: str, moment: datetime):
    return next(due_enrolments(session, bid, campaign_id, moment), None)


def campaign_ids(session, bid: str, doc: dict) -> list:
    """The campaigns the scheduler tries, in the order it tries them: those
    with an OUT-11 grant, plus (OUT-29 A3, switch on) every sending campaign
    of the business; valid_grant re-checks each one."""
    grants = dict(doc.get(KEY) or {})
    if (doc.get(BUSINESS_KEY) or {}).get("on"):
        for (cid,) in session.execute(text(
                "SELECT id FROM outreach_campaigns WHERE business_id = :b AND status IN ('ready', 'running')"),
                {"b": str(bid)}):
            grants.setdefault(str(cid), {})
        session.rollback()
    # The shared selection only ever offers a campaign that can send (ready or running), whichever
    # kind of permission it holds: a paused campaign keeping an old grant is not selected.
    live = {str(cid) for (cid,) in session.execute(text(
        "SELECT id FROM outreach_campaigns WHERE business_id = :b AND status IN ('ready', 'running')"), {"b": str(bid)})}
    session.rollback()
    return sorted(cid for cid in grants if cid in live)


def send_next(session, business, campaign_id, *, moment: Optional[datetime] = None,
              rng: Callable = random.random) -> dict:
    """At most one automatic send for this campaign. Returns why not, if not."""
    moment = moment or now()
    bid, cid = str(business.id), str(campaign_id)
    held, reason = valid_grant(session, business, cid)
    if not held:
        session.rollback()
        return {"sent": None, "waiting": reason}
    settings = send.rows(session, "outreach_settings", bid)
    if not settings or settings[0]["pause_all"]:
        session.rollback()
        return {"sent": None, "waiting": "Outreach is paused"}
    local = moment.astimezone(LONDON)
    if local.weekday() >= 5 or not 9 <= local.hour < 17:
        session.rollback()
        return {"sent": None, "waiting": "Outside sending hours (weekdays 9–5 UK)"}
    pace = _parse((setup._settings_doc(session, bid).get(PACE_KEY) or {}).get("next_at"))
    if pace and moment < pace:
        minutes = max(1, int((pace - moment).total_seconds() // 60) + 1)
        session.rollback()
        return {"sent": None, "waiting": f"Next automatic email in about {minutes} minute(s)"}
    c = send.one(session, "outreach_campaigns", bid, cid)
    e = _due_enrolment(session, bid, cid, moment)
    if e is None:
        session.rollback()
        return {"sent": None, "waiting": "Nothing is due"}
    step = next((s for s in send.rows(session, "outreach_sequence_steps", bid,
                                      "AND campaign_id = :c AND sequence_version = :v",
                                      {"c": cid, "v": c["sequence_version"]})
                 if int(s["ordinal"]) == int(e["next_step"])), None)
    session.rollback()
    if step is None:
        return {"sent": None, "waiting": "No approved step is due"}
    # Reserve from the CURRENT time, never a moment captured earlier in the
    # run (Codex OUT-11 review 2: a stale moment could hand out an expired slot).
    token, previous = _reserve_pace(session, bid, max(moment, now()), MIN_GAP + RANDOM_GAP * float(rng()))
    if token is None:
        return {"sent": None, "waiting": previous}
    proposed = aria_actions.propose(session, business, None, "send_outreach",
                                    {"campaign_id": cid, "enrolment_id": str(e["id"]), "step_id": str(step["id"])},
                                    automation=MARKER)
    if "proposal" not in proposed:
        _release_pace(session, bid, token, previous)
        return {"sent": None, "waiting": proposed.get("error") or "Could not prepare the email"}
    card = proposed["proposal"]
    session.info[PACE_TOKEN] = token   # checked and consumed by claim_pace inside the claim
    try:
        result = aria_actions.approve(session, business, card["id"], None, card["version"])
    except aria_actions.ActionRefused as exc:
        try:
            aria_actions.dismiss(session, business, card["id"])
        except aria_actions.ActionRefused:
            pass
        _release_pace(session, bid, token, previous)
        return {"sent": None, "waiting": exc.detail}
    except Exception:
        # OUT-30 A1: a crash must not strand the card. If approval never claimed it,
        # dismiss it (conditional) and give back THIS attempt's slot (and only if
        # still ours); a card approval already moved on is left exactly as it is.
        session.rollback()
        gave_up = False
        try:
            aria_actions.dismiss(session, business, card["id"])
            gave_up = True
        except aria_actions.ActionRefused:
            session.rollback()
            gave_up = _status_of(session, bid, card["id"]) == "failed"
        except Exception:
            session.rollback()
            logger.exception("Could not clear outreach card %s after an error", card["id"])
        if gave_up:
            try:
                _release_pace(session, bid, token, previous)
            except Exception:
                session.rollback()
                logger.exception("Could not release the automatic-send slot after an error")
        raise
    finally:
        # Whatever happened, the token never outlives this attempt (Codex OUT-11 review 4).
        session.info.pop(PACE_TOKEN, None)
    went = result.get("status") in ("done", "executing")
    if not went:
        _release_pace(session, bid, token, previous)
    return {"sent": card["id"] if went else None,
            "waiting": None if went else f"Send {result.get('status')}"}


def _status_of(session, bid: str, action_id: str):
    status = session.execute(text("SELECT status FROM aria_actions WHERE id = :i AND business_id = :b"),
                             {"i": str(action_id), "b": bid}).scalar()
    session.rollback()
    return status


def run_due(session, *, moment: Optional[datetime] = None) -> list:
    """From the scheduler: one automatic send per business per call, at most,
    for any campaign with a valid permission. The pace does the spreading.
    Each business's stranded cards are cleared first (OUT-30 A1)."""
    moment = moment or now()
    sent = []
    rows = session.execute(text("SELECT business_id, settings FROM business_settings")).fetchall()
    with_cards = {str(b) for (b,) in session.execute(text(
        "SELECT DISTINCT business_id FROM aria_actions WHERE action_type = 'send_outreach' AND status = 'proposed'"))}
    session.rollback()
    for bid, raw in rows:
        doc = send.loads(raw) or {}
        cids = campaign_ids(session, str(bid), doc)
        if not cids and str(bid) not in with_cards:
            continue
        row = session.execute(text("SELECT * FROM businesses WHERE id = :b"), {"b": str(bid)}).mappings().first()
        session.rollback()
        if row is None:
            continue
        business = SimpleNamespace(**row)
        business.feature_flags = send.loads(business.feature_flags) or {}
        try:
            clear_stranded(session, business, moment)
        except Exception:
            session.rollback()
            logger.exception("Clearing stranded outreach cards failed")
        for cid in cids:
            try:
                out = send_next(session, business, cid)   # each reads the clock afresh
            except Exception:
                session.rollback()
                continue
            if out["sent"]:
                sent.append(out["sent"])
                break
    return sent


# ---- OUT-30 A4: "Coming up", the scheduler's own order, projected -----------

PLAN_SCAN = 200   # due emails looked at per campaign: more is never shown


def _withhold_at(session, bid: str, p: dict) -> Optional[str]:
    """OUT-13: the first-email deadline while it can still apply (no notice given, not contacted), else None."""
    if not p or p.get("notice_provided_at") or not p.get("captured_at"):
        return None
    from services import outreach_erasure
    if str(p["id"]) in outreach_erasure.contacted_ids(session, bid, [str(p["id"])]):
        return None
    return outreach_erasure.deadline(p).isoformat()


def plan(session, business, moment: Optional[datetime] = None, limit: Optional[int] = 10) -> list:
    """What will be sent next, in the order run_due/send_next will take it, and
    what stops the rest. Read-only: it writes nothing, reserves nothing, and
    shares the scheduler's selection (`campaign_ids`, `due_enrolments`) and its
    limits (`outreach_limits.today`, which reads admission's own helpers), so the
    two cannot drift. Empty while automatic sending is off.

    Each item: enrolment_id, campaign_id, company, role, step (1-based), when
    ("today" | "waiting") and, for "waiting", reason. No names or addresses."""
    from services import outreach_limits
    moment = moment or now()
    bid = str(business.id)
    doc = setup._settings_doc(session, bid)
    cids = []
    for cid in campaign_ids(session, bid, doc):
        held, _ = valid_grant(session, business, cid)
        if held:
            cids.append(cid)
    session.rollback()
    if not cids:
        return []
    lim = outreach_limits.today(session, business, moment)
    campaigns = {c["campaign_id"]: c for c in lim["campaigns"]}
    inboxes = {i["mailbox_id"]: i for i in lim["inboxes"]}
    brands = {b["brand_id"]: b for b in lim["brands"]}
    cap_left = {k: max(0, c["limit"] - c["used"]) for k, c in campaigns.items()}
    inbox_left = {k: min(i["cold_room"], i["ceiling_room"]) if "cold_room" in i else 0 for k, i in inboxes.items()}
    day_left = {k: b["daily_left"] for k, b in brands.items()}
    month_left = {k: b["month_left"] for k, b in brands.items()}

    def refusal(cid: str) -> Optional[str]:
        """Why this campaign cannot send its next email now, in admission's order."""
        c = campaigns.get(cid)
        if c is None:
            return "held: campaign unavailable"
        box = inboxes.get(c["mailbox_id"]) or {}
        state = box.get("state")
        if state == "paused":
            return "paused"
        if state == "outside_hours":
            return "outside hours"
        if state in ("weekend",):
            return "outside hours (weekdays 9am to 5pm)"
        if state in ("check_not_run", "check_failed", "not_registered"):
            return "held: " + {"check_not_run": "today's inbox check hasn't run yet",
                               "check_failed": "the inbox failed its check",
                               "not_registered": "the inbox isn't set up for outreach"}[state]
        if cap_left[cid] <= 0:
            return "campaign limit reached; waits for tomorrow's room"
        if day_left.get(c["brand_id"], 0) <= 0:
            return "brand limit reached; waits for tomorrow's room"
        if month_left.get(c["brand_id"], 0) <= 0:
            return "monthly allowance used up"
        if inbox_left.get(c["mailbox_id"], 0) <= 0:
            return "inbox limit reached; waits for tomorrow's room"
        return None

    prospects = {}

    def item(cid, e, when, reason=None):
        pid = str(e["prospect_id"])
        if pid not in prospects:
            found = send.rows(session, "outreach_prospects", bid, "AND id = :p", {"p": pid})
            prospects[pid] = found[0] if found else {}
        p = prospects[pid]
        return {"enrolment_id": str(e["id"]), "campaign_id": cid, "company": p.get("company"),
                "role": p.get("role"), "step": int(e["next_step"]) + 1, "when": when, "reason": reason,
                "withhold_at": _withhold_at(session, bid, p)}

    queues = {cid: due_enrolments(session, bid, cid, moment) for cid in cids}
    heads = {cid: next(queues[cid], None) for cid in cids}
    out, today_items = [], 0
    while True:
        picked = False
        for cid in cids:                       # run_due's order; one send per loop
            e = heads[cid]
            if e is None or refusal(cid) is not None:
                continue
            c = campaigns[cid]
            out.append(item(cid, e, "today"))
            cap_left[cid] -= 1
            inbox_left[c["mailbox_id"]] -= 1
            day_left[c["brand_id"]] -= 1
            month_left[c["brand_id"]] -= 1
            heads[cid] = next(queues[cid], None)
            today_items, picked = today_items + 1, True
            break
        if not picked or (limit is not None and len(out) >= limit):
            break
    scanned = 0
    for cid in cids:                           # the rest wait, each with what holds its campaign
        e = heads[cid]
        while e is not None and scanned < PLAN_SCAN * len(cids) and (limit is None or len(out) < limit):
            out.append(item(cid, e, "waiting", refusal(cid)))
            scanned += 1
            e = next(queues[cid], None)
    session.rollback()
    return out if limit is None else out[:limit]
