"""OUT-30 A2 — one daily limit the owner can read (docs/OUT-30-TICKET.md).

Mike, 11 Dec 2026: the screens showed 20, 25 and "10 a day until warmed up" while
a hidden campaign limit of 5 was the one holding sends back.

`today()` reports three levels (brand, inbox, campaign). It holds NO copy of the
rules: every number comes from the helpers and rows admission itself reads
(`metering.mailbox_daily_cap`, `metering.cold_counts` and `brand_limits`,
`metering.mailbox_ceiling`, `outreach_boost.follow`, the daily-usage rows), so
what is shown is what the send path will allow. Read-only; tenant-scoped on
every table. Headroom is conditional ("if no other inbox of the brand sends").
"""
from datetime import datetime
from typing import Optional

from sqlalchemy import text

from services import outreach_send as send

LONDON = None   # set lazily from metering (avoids an import cycle)


def _london():
    from services.metering import LONDON as tz
    return tz


def refuse(status: int, detail: str):
    raise send.ActionRefused(status, detail)


STATES = ("sending", "done_for_today", "paused", "check_not_run", "check_failed", "outside_hours", "weekend",
          "not_registered")


def _address(session, bid: str, mailbox_id) -> Optional[str]:
    return session.execute(text("SELECT email_address FROM email_accounts WHERE business_id = :b AND id = :m"),
                           {"b": bid, "m": str(mailbox_id)}).scalar()


def _checked_today(box: dict, local, moment: datetime) -> bool:
    checked = send._parse(box.get("health_checked_at"))
    return bool(checked and checked <= moment and checked.astimezone(local.tzinfo).date() == local.date())


def _next_step(box: dict, stage: int, boost: int, sent_today: int) -> Optional[dict]:
    """What would raise this inbox's limit, as conditions and never a date."""
    days = int(box.get("sending_days") or 0)
    if stage == 5:
        n = 5 - days
        if n <= 1 and sent_today == 0:
            return {"to": 10, "text": "10 a day from the next email"}
        return {"to": 10, "text": f"10 a day after {max(1, n)} more sending day{'' if n == 1 else 's'}"}
    if stage == 10:
        n = 10 - days
        if n <= 0:
            return {"to": 20, "text": "20 a day at the next passing inbox check, if the record stays clean"}
        return {"to": 20, "text": f"20 a day after {n} more sending day{'' if n == 1 else 's'}, "
                                  "if the record stays clean"}
    return None


def today(session, business, moment: Optional[datetime] = None) -> dict:
    """{"brands": [...], "inboxes": [...], "campaigns": [...]} as the contract in
    backend/tests/test_out30_limits.py states it."""
    from services import metering, outreach_boost, outreach_warmup
    moment = moment or send.now()
    bid = str(business.id)
    local = moment.astimezone(_london())
    day = local.date().isoformat()
    settings = send.rows(session, "outreach_settings", bid)
    settings = settings[0] if settings else {"business_daily_cap": 20, "pause_all": False}
    brands = send.rows(session, "outreach_brands", bid)
    campaigns = send.rows(session, "outreach_campaigns", bid)
    boxes = {str(r["mailbox_id"]): dict(r) for r in send.rows(session, "outreach_mailboxes", bid)}
    session.rollback()

    # ---- brands: the day's and month's allowance, from admission's own counts
    out_brands, brand_left = [], {}
    for b in brands:
        brand_id = str(b["id"])
        daily_limit, month_limit = metering.brand_limits(
            settings, outreach_boost.brand_level(session, bid, brand_id), local.date())
        used = metering.cold_counts(session, bid, brand_id=brand_id, local=local)
        d_left, m_left = max(0, daily_limit - used["brand_day"]), max(0, month_limit - used["brand_month"])
        brand_left[brand_id] = (d_left, m_left)
        out_brands.append({"brand_id": brand_id, "name": b.get("name"), "daily_limit": daily_limit,
                           "daily_used": used["brand_day"], "daily_left": d_left, "month_limit": month_limit,
                           "month_used": used["brand_month"], "month_left": m_left,
                           "allowance_left": min(d_left, m_left)})
        session.rollback()

    # ---- inboxes: every outreach inbox, and any inbox a campaign uses
    inbox_ids = list(boxes) + [m for m in dict.fromkeys(str(c["mailbox_id"]) for c in campaigns) if m not in boxes]
    brands_of = {}
    for c in campaigns:
        brands_of.setdefault(str(c["mailbox_id"]), set()).add(str(c["brand_id"]))
    out_inboxes, by_inbox = [], {}
    for mailbox_id in inbox_ids:
        box = boxes.get(mailbox_id)
        entry = {"mailbox_id": mailbox_id, "address": _address(session, bid, mailbox_id), "cold_limit": 0,
                 "cold_used": 0, "ceiling": 0, "all_used": 0, "headroom": 0, "state": "not_registered",
                 "binding": None, "next_step": None, "stage": None}
        session.rollback()
        if box is None:
            out_inboxes.append(entry)
            by_inbox[mailbox_id] = entry
            continue
        health = send.loads(box.get("health_evidence")) or {}
        stage = outreach_warmup.stage_of(box)
        boost = outreach_boost.level(session, bid, mailbox_id) if box["warmup_stage"] == 20 else 20
        cap = metering.mailbox_daily_cap(box, health, boost=boost)
        ceiling = metering.mailbox_ceiling(box, cap, health)
        cold_used = metering.cold_counts(session, bid, mailbox_id=mailbox_id, local=local)["inbox"]
        usage = send.rows(session, "outreach_daily_usage", bid,
                          "AND scope_type = 'mailbox' AND scope_id = :i AND local_date = :d",
                          {"i": mailbox_id, "d": day})
        all_used = sum(int(usage[0][k] or 0) for k in ("reserved", "accepted", "unknown")) if usage else 0
        cap_room, ceiling_room = max(0, cap - cold_used), max(0, ceiling - all_used)
        mine = brands_of.get(mailbox_id) or set()
        brand_day = max((brand_left[b][0] for b in mine if b in brand_left), default=None)
        brand_month = max((brand_left[b][1] for b in mine if b in brand_left), default=None)
        terms = [("cap", cap_room), ("ceiling", ceiling_room)]
        if brand_day is not None:
            terms += [("brand_day", brand_day), ("brand_month", brand_month)]
        binding_term, headroom = min(terms, key=lambda t: t[1])    # a tie keeps the earlier (the inbox's own) term
        _, why = outreach_warmup.limit_and_reason(box, health, boost)
        cap_binding = {"your limit": "owner_inbox", "provider": "provider"}.get(
            why, "boost" if stage == 20 and boost in (30, 40, 50) else "warmup")
        binding = cap_binding if binding_term == "cap" else binding_term
        own_room, own_binding = (cap_room, cap_binding) if cap_room <= ceiling_room else (ceiling_room, "ceiling")
        # ---- what stops it sending at all right now (the order the owner reads it in)
        if settings.get("pause_all") or not box["enabled"] or box.get("pause_reason"):
            state = "paused"
        elif local.weekday() >= 5:
            state = "weekend"
        elif not _checked_today(box, local, moment):
            state = "check_not_run"
        elif box["health_status"] != "pass" or cap == 0:
            state = "check_failed"
        elif not 9 <= local.hour < 17:
            state = "outside_hours"
        elif headroom <= 0:
            state = "done_for_today"
        else:
            state = "sending"
        entry.update(cold_limit=cap, cold_used=cold_used, ceiling=ceiling, all_used=all_used,
                     headroom=max(0, headroom) if state == "sending" else 0, state=state, binding=binding,
                     stage=stage, next_step=_next_step(box, stage, boost, int(usage[0]["accepted"] or 0) if usage else 0),
                     boost=boost, provider_limit=outreach_boost.provider_limit(health),
                     own_limit=int(box.get("daily_cap") or 20), cold_room=cap_room, ceiling_room=ceiling_room,
                     inbox_room=own_room, inbox_binding=own_binding)
        session.rollback()
        out_inboxes.append(entry)
        by_inbox[mailbox_id] = entry

    # ---- campaigns
    out_campaigns = []
    for c in campaigns:
        mailbox_id, brand_id = str(c["mailbox_id"]), str(c["brand_id"])
        box = by_inbox.get(mailbox_id) or {}
        boost = box.get("boost") or 20
        limit = outreach_boost.follow(c["daily_cap"], boost)
        used = metering.cold_counts(session, bid, campaign_id=str(c["id"]), local=local)["campaign"]
        session.rollback()
        room = max(0, limit - used)
        # This campaign's own brand's allowance, never another brand's on a shared inbox (admission's).
        day_left, month_left = brand_left.get(brand_id, (0, 0))
        if box.get("state") == "sending":
            terms = [("campaign", room), (box.get("inbox_binding"), box.get("inbox_room", 0)),
                     ("brand_day", day_left), ("brand_month", month_left)]
            binding, headroom = min(terms, key=lambda t: t[1])      # a tie keeps the earlier term
        else:
            binding, headroom = box.get("binding"), 0
        out_campaigns.append({"campaign_id": str(c["id"]), "name": c.get("name"), "status": c.get("status"),
                              "mailbox_id": mailbox_id, "brand_id": brand_id, "limit": limit, "used": used,
                              "headroom": max(0, headroom), "binding": binding})
    return {"as_of": moment.isoformat(), "brands": out_brands, "inboxes": out_inboxes, "campaigns": out_campaigns}
