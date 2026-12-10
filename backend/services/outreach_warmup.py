"""OUT-29 A1 — the warm-up ladder runs itself (docs/OUT-29-TICKET.md). RED.

Mike, 10 Dec 2026: 5 a day, then 10, then 20, climbing by itself; then the
owner may choose 30 or 40 (OUT-19 G's boost, unchanged).

  * 5 → 10: after 5 sending days (unchanged, in metering's commit path);
  * 10 → 20: at a passing inbox check once the inbox has 10 sending days and
    a clean record over the last 14 UK days: at least 20 cold emails sent,
    bounces under 2%, no complaints, no failed daily check (R2). Unsubscribes
    don't hold the warm-up; the boost still measures them.

The step to 20 is automatic: `health_reviewed_at` records when it happened
and `health_reviewed_by` stays NULL (no owner review is needed). Each step is
logged once in the settings document (`outreach_warmup_log`) for the daily
summary. Everything is scoped by business: another business's inbox is a 404.
"""
from datetime import datetime
from typing import Optional

from sqlalchemy import text

from services import outreach_send as send

LOG_KEY = "outreach_warmup_log"
DAYS_FOR_TEN, DAYS_FOR_TWENTY = 5, 10
RECENT_DAYS, RECENT_MINIMUM = 14, 20


def _box(session, bid: str, mailbox_id) -> Optional[dict]:
    found = send.rows(session, "outreach_mailboxes", str(bid), "AND mailbox_id = :m", {"m": str(mailbox_id)})
    return dict(found[0]) if found else None


def _found(session, bid: str, mailbox_id) -> dict:
    box = _box(session, bid, mailbox_id)
    if box is None:
        raise send.ActionRefused(404, "This isn't one of this business's outreach inboxes")
    return box


def stage_of(box: dict) -> int:
    """The stage the send path honours today (metering.mailbox_daily_cap)."""
    days = int(box.get("sending_days") or 0)
    if box.get("warmup_stage") == 20 and days >= DAYS_FOR_TWENTY and box.get("health_reviewed_at"):
        return 20
    return 5 if days < DAYS_FOR_TEN else 10


def _unmet(session, bid: str, box: dict, moment: datetime) -> list:
    from services import outreach_boost as boost
    out = []
    if not box.get("enabled") or box.get("pause_reason"):
        out.append("The inbox is paused")
    elif not boost._passing_today(box, moment):
        out.append("Today's inbox check must pass")
    days = int(box.get("sending_days") or 0)
    if days < DAYS_FOR_TWENTY:
        more = DAYS_FOR_TWENTY - days
        out.append(f"{more} more sending day{'' if more == 1 else 's'} at 10 a day")
    ev = boost.evidence(session, bid, box["mailbox_id"], moment, days=RECENT_DAYS)
    if ev["cold"] < RECENT_MINIMUM:
        out.append(f"At least {RECENT_MINIMUM} cold emails in the last {RECENT_DAYS} days ({ev['cold']} so far)")
    if boost._rate(ev["bounces"], ev["cold"]) >= boost.BOUNCE_LIMIT:
        out.append(f"Bounces must stay under 2% ({ev['bounces']} of {ev['cold']} cold emails)")
    if ev["complaints"]:
        out.append(f"No complaints ({ev['complaints']} in the last {RECENT_DAYS} days)")
    if ev["failed_check_days"]:
        n = ev["failed_check_days"]
        out.append(f"No failed daily inbox check (failed on {n} day{'' if n == 1 else 's'} in the last {RECENT_DAYS})")
    return out


def step(session, bid, mailbox_id, moment: datetime) -> dict:
    """From a passing inbox check, in the caller's transaction (no commit):
    move a clean inbox from 10 to 20. Never moves another business's inbox."""
    bid = str(bid)
    box = _found(session, bid, mailbox_id)
    if box.get("warmup_stage") != 10:
        return {"stage": stage_of(box), "stepped": False, "unmet": []}
    unmet = _unmet(session, bid, box, moment)
    if unmet:
        return {"stage": stage_of(box), "stepped": False, "unmet": unmet}
    from services import outreach_boost as boost
    ev = boost.evidence(session, bid, box["mailbox_id"], moment, days=RECENT_DAYS)
    why = (f"{int(box.get('sending_days') or 0)} sending days; in the last {RECENT_DAYS} days {ev['cold']} cold emails, "
           f"{ev['bounces']} bounce{'' if ev['bounces'] == 1 else 's'}, no complaints, no failed check")
    changed = session.execute(text(
        "UPDATE outreach_mailboxes SET warmup_stage = 20, health_reviewed_at = :at, health_reviewed_by = NULL, "
        "updated_at = :at WHERE business_id = :b AND id = :id AND warmup_stage = 10"),
        {"at": moment, "b": bid, "id": str(box["id"])})
    if changed.rowcount != 1:
        return {"stage": stage_of(box), "stepped": False, "unmet": []}
    from services import outreach_setup as setup
    doc = setup._settings_doc(session, bid)
    log = doc.setdefault(LOG_KEY, {})
    entries = log.setdefault(str(box["mailbox_id"]), [])
    if not any(e.get("to") == 20 for e in entries):
        entries.append({"to": 20, "from": 10, "at": moment.isoformat(), "why": why})
        setup._save_settings_doc(session, bid, doc)
    return {"stage": 20, "stepped": True, "unmet": []}


def limit_and_reason(box: dict, health: dict, boost: int = 20) -> tuple:
    """Today's cold-email limit for the inbox and what sets it: 'warm-up',
    'your limit' (the owner's own cap for this inbox) or 'provider'."""
    from services import metering
    from services.outreach_boost import provider_limit
    limit = metering.mailbox_daily_cap(box, health, boost=boost)
    stage = stage_of(box)
    warm = boost if stage == 20 and boost in (30, 40, 50) else stage
    own = int(box.get("daily_cap") or 20)
    provider = provider_limit(health)
    if limit and own < warm and limit == own and (provider is None or own <= provider):
        return limit, "your limit"
    if limit and provider is not None and limit == provider and provider < warm:
        return limit, "provider"
    return limit, "warm-up"


def status(session, bid, mailbox_id, moment: datetime) -> dict:
    """For the settings screen and the daily summary."""
    from services import outreach_boost
    bid = str(bid)
    box = _found(session, bid, mailbox_id)
    health = send.loads(box.get("health_evidence")) or {}
    stage = stage_of(box)
    lvl = outreach_boost.level(session, bid, mailbox_id) if stage == 20 else 20
    limit, reason = limit_and_reason(box, health, lvl)
    days = int(box.get("sending_days") or 0)
    following = None
    if stage == 5:
        following = {"stage": 10, "sending_days_to_go": max(0, DAYS_FOR_TEN - days)}
    elif stage == 10:
        following = {"stage": 20, "sending_days_to_go": max(0, DAYS_FOR_TWENTY - days)}
    unmet = _unmet(session, bid, box, moment) if stage == 10 else []
    from services import outreach_setup as setup
    log = (setup._settings_doc(session, bid).get(LOG_KEY) or {}).get(str(box["mailbox_id"])) or []
    session.rollback()
    from services.metering import _inbox_name
    address = _inbox_name(session, bid, box["mailbox_id"])
    session.rollback()
    return {"mailbox_id": str(box["mailbox_id"]), "address": address, "stage": stage, "sending_days": days, "limit": limit,
            "binding": reason, "next": following, "unmet": unmet, "steps": log}
