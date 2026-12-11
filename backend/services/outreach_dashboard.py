"""OUT-14 — the outreach dashboard (docs/OUT-14-TICKET.md). YELLOW.

Mike, 30 Oct 2026: the approved layout (brand switcher, Aria's summary, Needs
you, pipeline, results for a period, spend); meetings and wins are marked by
the owner and never inferred from interest; spend is the owner's only.

One function, `build`, computes every number for the screen and for Aria's
`get_outreach_dashboard` tool, by the design's definitions
(docs/OUT-1-DESIGN.md line 46):
  * "accepted" is the provider's acceptance, not delivery;
  * imported history never counts as contact;
  * a human reply is one of HUMAN (bounces, out-of-office, our own messages,
    complaints and unknown categories are not);
  * a rate with nobody contacted is unavailable (None), never 0%.
Reads are tenant-scoped by business_id on every table; nothing here sends.
"""
from datetime import datetime, timedelta
from types import SimpleNamespace
from typing import Optional

from sqlalchemy import text

from services import outreach_send as send

HUMAN = ("interested", "question", "not_now", "unsubscribe", "objection", "wrong_person", "referral")
POSITIVE = ("interested", "referral")
OUTCOMES = ("meeting", "won", "closed")
STAGES = ("found", "ready", "contacted", "replied", "interested", "meeting", "won", "closed")
PERIODS = ("today", "week", "month", "all")
OUTCOMES_KEY = "outreach_outcomes"
APPROVAL_KINDS = ("send_outreach", "reply_outreach")
FAILURE_WINDOW = timedelta(days=7)


def now() -> datetime:
    return send.now()


def refuse(status: int, detail: str):
    raise send.ActionRefused(status, detail)


def _london():
    from services.metering import LONDON
    return LONDON


def _window(period: str, moment: datetime) -> Optional[datetime]:
    """The start of the period: the last 7 UK days, the UK calendar month, or
    None for all time."""
    if period not in PERIODS:
        refuse(422, "The period must be today, week, month or all.")
    local = moment.astimezone(_london())
    if period == "today":
        first = local.date()
    elif period == "week":
        first = (local - timedelta(days=6)).date()
    elif period == "month":
        first = local.date().replace(day=1)
    else:
        return None
    return datetime(first.year, first.month, first.day, tzinfo=_london())


def _parse(value) -> Optional[datetime]:
    return send._parse(value)


def _in(value, start: Optional[datetime], moment: datetime) -> bool:
    when = _parse(value)
    return when is not None and when <= moment and (start is None or when >= start)


def _doc(session, bid: str) -> dict:
    from services import outreach_setup as setup
    return setup._settings_doc(session, bid)


def _outcomes(session, bid: str) -> dict:
    """{prospect_id: {"events": [{"outcome", "by", "at"}, ...]}}: each mark is
    a dated event, so marking Won after a Meeting keeps the meeting (Codex
    review 1). Undo removes the latest event only."""
    out = {}
    for k, v in (_doc(session, bid).get(OUTCOMES_KEY) or {}).items():
        if isinstance(v, dict) and isinstance(v.get("events"), list):
            out[k] = {"events": [e for e in v["events"] if isinstance(e, dict) and e.get("outcome") in OUTCOMES]}
    return out


def _records(session, bid: str) -> dict:
    """Everything the dashboard counts, for one business, in one pass."""
    q = lambda sql: [dict(r) for r in session.execute(text(sql), {"b": bid}).mappings()]   # noqa: E731
    brands = q("SELECT id, name FROM outreach_brands WHERE business_id = :b ORDER BY name, id")
    lia_brand = {str(r["id"]): str(r["brand_id"]) for r in q(
        "SELECT id, brand_id FROM outreach_compliance WHERE business_id = :b")}
    campaigns = {str(r["id"]): r for r in q(
        "SELECT id, brand_id, mailbox_id FROM outreach_campaigns WHERE business_id = :b")}
    prospects = q("SELECT id, company, name, role, eligibility, lia_id, stage, captured_at, retention_due_at, "
                  "notice_due_at, notice_provided_at "
                  "FROM outreach_prospects WHERE business_id = :b")
    messages = q("SELECT prospect_id, campaign_id, origin, direction, state, kind, accepted_at, created_at "
                 "FROM outreach_messages WHERE business_id = :b AND direction = 'outbound'")
    replies = q("SELECT prospect_id, category, resolution, received_at FROM outreach_replies WHERE business_id = :b")
    return {"brands": brands, "lia_brand": lia_brand, "campaigns": campaigns, "prospects": prospects,
            "messages": messages, "replies": replies}


def counts(session, business, period: str, moment: Optional[datetime] = None, brand_id=None) -> dict:
    """OUT-30 A3 (D2): THE count of "sent", for every screen and for Aria.
    "emails sent" = outreach emails (first emails and follow-ups) the provider
    ACCEPTED, by the UK date of acceptance; the owner's replies are counted
    apart ("replies you sent"); "people contacted" = people whose FIRST email was
    accepted in the period; "automatic" = how many of the emails sent were sent
    by Aria under the standing permission. Imported, failed and unknown-outcome
    messages are never sent. Periods: today (UK date), week (the last 7 UK
    dates), month (from the 1st, UK), all."""
    moment = moment or now()
    start = _window(period, moment)
    bid = str(business.id)
    brand = None if brand_id in (None, "", "all") else str(brand_id)
    first, emails, replies, automatic = {}, 0, 0, 0
    for m in session.execute(text(
            "SELECT m.prospect_id, m.kind, m.accepted_at, m.authority_snapshot, c.brand_id "
            "FROM outreach_messages m LEFT JOIN outreach_campaigns c "
            "ON c.business_id = m.business_id AND c.id = m.campaign_id "
            "WHERE m.business_id = :b AND m.direction = 'outbound' AND m.origin = 'live' AND m.state = 'accepted'"),
            {"b": bid}).mappings():
        if brand is not None and str(m["brand_id"]) != brand:
            continue
        when = _parse(m["accepted_at"])
        if when is None or when > moment:
            continue
        bespoke = m["kind"] == "bespoke"
        if not bespoke:
            pid = str(m["prospect_id"])
            if pid not in first or when < first[pid]:
                first[pid] = when
        if start is not None and when < start:
            continue
        if bespoke:
            replies += 1
        else:
            emails += 1
            if (send.loads(m["authority_snapshot"]) or {}).get("automation"):
                automatic += 1
    contacted = sum(1 for when in first.values() if start is None or when >= start)
    return {"emails_sent": emails, "people_contacted": contacted, "replies_you_sent": replies, "automatic": automatic}


def _accepted_live(m: dict) -> bool:
    return m["direction"] == "outbound" and m["origin"] == "live" and m["state"] == "accepted"


def _scope(rec: dict, brand_id: Optional[str]) -> tuple:
    """The prospects and messages in view: one brand's, or the business's."""
    by_id = {str(p["id"]): p for p in rec["prospects"]}

    def prospect_brand(p) -> Optional[str]:
        return rec["lia_brand"].get(str(p["lia_id"])) if p.get("lia_id") else None

    if brand_id is None:
        return by_id, rec["messages"]
    people = {k: p for k, p in by_id.items() if prospect_brand(p) == brand_id}
    sends = [m for m in rec["messages"]
             if str((rec["campaigns"].get(str(m["campaign_id"])) or {}).get("brand_id")) == brand_id]
    return people, sends


def _stages(people: dict, sends: list, replies: list) -> dict:
    """Each prospect's furthest stage."""
    contacted = {str(m["prospect_id"]) for m in sends if _accepted_live(m)}
    human, positive = set(), set()
    for r in replies:
        if r["category"] in HUMAN:
            human.add(str(r["prospect_id"]))
        if r["category"] in POSITIVE:
            positive.add(str(r["prospect_id"]))
    out = {}
    for pid, p in people.items():
        if p.get("stage") in OUTCOMES:
            out[pid] = p["stage"]
        elif pid in positive:
            out[pid] = "interested"
        elif pid in human:
            out[pid] = "replied"
        elif pid in contacted:
            out[pid] = "contacted"
        elif p.get("eligibility") == "eligible":
            out[pid] = "ready"
        else:
            out[pid] = "found"
    return out


def _check_brand(rec: dict, brand_id) -> Optional[str]:
    if brand_id in (None, "", "all"):
        return None
    brand_id = str(brand_id)
    if brand_id not in {str(b["id"]) for b in rec["brands"]}:
        refuse(404, "That brand isn't one of this business's brands.")
    return brand_id


def build(session, business, *, brand_id=None, period: str = "week", moment: Optional[datetime] = None,
          include_spend: bool = False) -> dict:
    """The dashboard: pipeline, results for the period, Needs you, Aria's
    summary, and (for the owner) spend this month. Read-only."""
    bid = str(business.id)
    moment = moment or now()
    start = _window(period, moment)
    rec = _records(session, bid)
    brand = _check_brand(rec, brand_id)
    people, sends = _scope(rec, brand)
    replies = [r for r in rec["replies"] if str(r["prospect_id"]) in people]
    stages = _stages(people, sends, replies)
    pipeline = {s: 0 for s in STAGES}
    for s in stages.values():
        pipeline[s] += 1

    # Results. The cohort is the people FIRST contacted in the period.
    first = {}
    for m in sends:
        if _accepted_live(m) and str(m["prospect_id"]) in people:
            when = _parse(m["accepted_at"])
            pid = str(m["prospect_id"])
            if when is not None and (pid not in first or when < first[pid]):
                first[pid] = when
    cohort = {pid for pid, when in first.items() if when <= moment and (start is None or when >= start)}
    replied = {str(r["prospect_id"]) for r in replies if r["category"] in HUMAN and str(r["prospect_id"]) in cohort}
    positive = {str(r["prospect_id"]) for r in replies if r["category"] in POSITIVE and str(r["prospect_id"]) in cohort}
    outcomes = _outcomes(session, bid)

    def marked(kind: str) -> int:
        """People with a `kind` mark dated in the period (still standing:
        undone marks are removed; a prospect deleted by retention drops out)."""
        return sum(1 for pid, o in outcomes.items() if pid in people
                   and any(e["outcome"] == kind and _in(e.get("at"), start, moment) for e in o["events"]))
    shared = counts(session, business, period, moment, brand_id=brand)   # the one count (OUT-30 A3)
    contacted = shared["people_contacted"]
    results = {
        "contacted": contacted,
        "emails_sent": shared["emails_sent"],
        "automatic": shared["automatic"],
        "replies_you_sent": shared["replies_you_sent"],
        "replied": len(replied),
        "positive": len(positive),
        "reply_rate": len(replied) / contacted if contacted else None,
        "positive_rate": len(positive) / contacted if contacted else None,
        "objections": sum(1 for r in replies if r["category"] == "objection" and _in(r["received_at"], start, moment)),
        "bounces": sum(1 for r in replies if r["category"] == "bounce" and _in(r["received_at"], start, moment)),
        "meetings": marked("meeting"),
        "wins": marked("won"),
    }

    needs = _needs_you(session, bid, rec, brand, replies, sends, moment)
    out = {"brand_id": brand, "period": period, "as_of": moment.isoformat(),
           "brands": [{"id": str(b["id"]), "name": b["name"]} for b in rec["brands"]],
           "pipeline": pipeline, "results": results, "needs_you": needs,
           "summary": _summary(period, results, needs),
           "definitions": {
               "contacted": "People whose first accepted email falls in the period",
               "emails_sent": "Emails the provider accepted in the period (accepted, not necessarily delivered)",
               "replied": "Of those people, how many replied themselves (not bounces or auto-replies)",
               "positive": "Of those people, how many were interested or referred you on",
               "meetings": "Meetings you marked as booked in the period",
               "wins": "Wins you marked in the period"}}
    if include_spend:
        out["spend"] = _spend(session, business, rec, brand, moment)
    return out


def _needs_you(session, bid: str, rec: dict, brand: Optional[str], replies: list, sends: list,
               moment: datetime) -> dict:
    from services import outreach_billing
    waiting = sum(1 for r in replies if r["category"] in HUMAN and r["resolution"] in ("pending", "handed_over"))
    approvals, queued = 0, 0
    from services import outreach_autopilot
    cache = {}
    for kind, payload in session.execute(text(
            "SELECT action_type, payload FROM aria_actions WHERE business_id = :b AND status = 'proposed' "
            "AND action_type IN ('send_outreach', 'reply_outreach')"), {"b": bid}).fetchall():
        if kind == "send_outreach":
            # OUT-30 A1: only a card a person can approve is "waiting for you"; the ones Aria is
            # sending are counted apart; stopped and invalid ones are counted nowhere.
            who = outreach_autopilot.kind_of(session, SimpleNamespace(id=bid), send.loads(payload) or {}, cache)
            if who == "automatic":
                queued += 1
            if who != "owner":
                continue
        if brand is None:
            approvals += 1
            continue
        campaign = (send.loads(payload) or {}).get("campaign_id")
        if str((rec["campaigns"].get(str(campaign)) or {}).get("brand_id")) == brand:
            approvals += 1
    since = moment - FAILURE_WINDOW
    failed = sum(1 for m in sends if m["origin"] == "live" and m["state"] in ("unknown", "failed")
                 and _in(m["created_at"], since, moment))
    inboxes = {str(c["mailbox_id"]) for c in rec["campaigns"].values()
               if brand is None or str(c["brand_id"]) == brand}
    paused = 0
    for mailbox_id, reason, enabled in session.execute(text(
            "SELECT mailbox_id, pause_reason, enabled FROM outreach_mailboxes WHERE business_id = :b"), {"b": bid}):
        if str(mailbox_id) in inboxes and reason:
            paused += 1
    # Only brands actually waiting for a payment (Codex review 1): a brand the
    # owner stopped, whose paid month has ended, isn't a payment problem.
    from services import outreach_allowance
    billing = outreach_billing._billing(outreach_billing._doc(session, bid))["brands"]
    prices = outreach_allowance.prices(session, bid)
    awaiting = 0 if outreach_billing.free(session, bid) else sum(
        1 for b in rec["brands"] if (brand is None or str(b["id"]) == brand)
        and not (prices.get(str(b["id"])) or (0, False))[1]          # an included brand never waits for payment
        and (billing.get(str(b["id"])) or {}).get("state") in ("awaiting_payment", "pending"))
    # OUT-13 core (T6): contacts whose erasure is held, by reason and age.
    # Counts only: their details are already withheld.
    held = {}
    for reason, first_seen in session.execute(text(
            "SELECT reason, first_seen_at FROM outreach_erasure_exceptions WHERE business_id = :b "
            "AND reason <> 'contacted'"), {"b": bid}):   # contacted is not a problem (Codex code review 2)
        entry = held.setdefault(reason, {"count": 0, "oldest_days": 0})
        entry["count"] += 1
        seen = _parse(first_seen)
        if seen:
            entry["oldest_days"] = max(entry["oldest_days"], (moment - seen).days)
    return {"replies_waiting": waiting, "approvals": approvals, "queued_automatically": queued,
            "failures": {"emails": failed, "paused_inboxes": paused, "awaiting_payment": awaiting},
            "erasure_held": held}


def _plural(n: int, one: str, many: str) -> str:
    return f"{n} {one if n == 1 else many}"


def _summary(period: str, results: dict, needs: dict) -> str:
    """Aria's one sentence, from the numbers alone (no AI call, no cost)."""
    when = {"today": "today", "week": "this week", "month": "this month", "all": "so far"}[period]
    parts = [f"{_plural(results['contacted'], 'person', 'people')} contacted {when}"]
    if results["contacted"]:
        parts.append(f"{results['replied']} replied")
        parts.append(f"{results['positive']} interested or referred you on")
    sentence = ", ".join(parts) + "."
    waiting = needs["replies_waiting"]
    if waiting:
        sentence += f" {_plural(waiting, 'reply needs', 'replies need')} you."
    elif needs["approvals"]:
        sentence += f" {_plural(needs['approvals'], 'email is', 'emails are')} waiting for your approval."
    elif sum(needs["failures"].values()):
        sentence += f" {_plural(sum(needs['failures'].values()), 'problem needs', 'problems need')} a look."
    else:
        sentence += " Nothing needs you right now."
    return sentence


def _spend(session, business, rec: dict, brand: Optional[str], moment: datetime) -> dict:
    """This month's money, for the owner: per brand, AI spend against its
    allowance, paid top-ups and billing; for the business, the budget."""
    from services import metering, outreach_allowance, outreach_billing
    bid = str(business.id)
    period = metering.period_for(moment)
    billing = outreach_billing._billing(outreach_billing._doc(session, bid))["brands"]
    prices = outreach_allowance.prices(session, bid)
    is_free = outreach_billing.free(session, bid)
    rows = []
    for b in rec["brands"]:
        brand_id = str(b["id"])
        if brand is not None and brand_id != brand:
            continue
        topups = float(session.execute(text(
            "SELECT coalesce(sum(value), 0) FROM usage_meters WHERE business_id = :b AND period = :p AND meter = :m"),
            {"b": bid, "p": period, "m": f"outreach_topup_pence:{brand_id}"}).scalar() or 0)
        rows.append({"brand_id": brand_id, "name": b["name"],
                     "allowance_pence": outreach_allowance.allowance_pence(session, bid, brand_id, period),
                     "spent_pence": outreach_allowance.spent_pence(session, bid, brand_id, period),
                     "topups_pence": int(topups),
                     "billing": _billing_label(billing.get(brand_id), moment, prices.get(brand_id), is_free),
                     "live": outreach_billing.brand_live(session, bid, brand_id, moment)})
    return {"period": period, "brands": rows,
            "budget": outreach_allowance.budget_status(session, business, moment=moment)}


def _billing_label(entry: Optional[dict], moment: datetime, price: Optional[tuple] = None, free: bool = False) -> str:
    """As the billing service sees it (Codex review 2): free, included in the
    plan, an existing paid brand with no billing record, or its record."""
    if free:
        return "free"
    if price and price[1]:                # inclusion wins over an old billing record (as brand_live; review 3)
        return "included in the plan"
    if not entry:
        return f"paid (existing brand, £{price[0] / 100:.0f} a month)" if price and price[0] else "existing brand"
    state = entry.get("state")
    if state == "ending":
        ends = _parse(entry.get("ends_at"))
        return "stopped" if ends is not None and moment >= ends else "stopping at the end of the paid month"
    return {"awaiting_payment": "waiting for payment", "pending": "payment being confirmed",
            "active": "paid"}.get(state, str(state))


def stage_list(session, bid: str, stage: str, *, brand_id=None, limit: int = 20, offset: int = 0,
               moment: Optional[datetime] = None) -> dict:
    """The people at one pipeline stage, most recent activity first. Past a
    prospect's retention date their details are withheld, as everywhere else
    (outreach_read._project; Codex review 1)."""
    moment = moment or now()
    if stage not in STAGES:
        refuse(422, "Unknown pipeline stage.")
    if not (1 <= int(limit) <= 50) or int(offset) < 0:
        refuse(422, "Invalid paging.")
    bid = str(bid)
    rec = _records(session, bid)
    brand = _check_brand(rec, brand_id)
    people, sends = _scope(rec, brand)
    replies = [r for r in rec["replies"] if str(r["prospect_id"]) in people]
    stages = _stages(people, sends, replies)
    last = {pid: _parse(p.get("captured_at")) for pid, p in people.items()}
    for m in sends:
        when, pid = _parse(m["accepted_at"]), str(m["prospect_id"])
        if pid in last and when and (last[pid] is None or when > last[pid]):
            last[pid] = when
    for r in replies:
        when, pid = _parse(r["received_at"]), str(r["prospect_id"])
        if pid in last and when and (last[pid] is None or when > last[pid]):
            last[pid] = when
    for pid, o in _outcomes(session, bid).items():
        for e in o["events"]:
            when = _parse(e.get("at"))
            if pid in last and when and (last[pid] is None or when > last[pid]):
                last[pid] = when
    chosen = sorted((pid for pid, s in stages.items() if s == stage),
                    key=lambda pid: (last[pid].isoformat() if last[pid] else "", pid), reverse=True)
    items = []
    from services import outreach_erasure
    contacted = outreach_erasure.contacted_ids(session, bid, chosen[int(offset):int(offset) + int(limit)])
    for pid in chosen[int(offset):int(offset) + int(limit)]:
        due = _parse(people[pid].get("retention_due_at"))
        # OUT-13 core: past the first email's deadline, withheld at once too.
        from services import outreach_erasure
        never = not people[pid].get("notice_provided_at") and pid not in contacted
        deadline = outreach_erasure.deadline(people[pid]) if people[pid].get("captured_at") else None
        expired = (due is not None and due <= moment) or (never and deadline is not None and deadline <= moment)
        items.append({"id": pid, "company": None if expired else people[pid].get("company"),
                      "name": None if expired else people[pid].get("name"),
                      "role": None if expired else people[pid].get("role"), "details_withheld": expired,
                      # The browser hides an item by its own clock at this moment
                      # too, so a stale or failed refresh never keeps showing it.
                      "withhold_at": deadline.isoformat() if never and deadline else None,
                      "last_activity_at": last[pid].isoformat() if last[pid] else None})
    return {"stage": stage, "items": items, "total": len(chosen)}


def _lock(session, bid: str) -> None:
    from services import settings_row
    settings_row.ensure(session, bid)   # OUT-22: locked and read only once it exists
    if send.pg(session):
        session.execute(text("SELECT 1 FROM business_settings WHERE business_id = :b FOR UPDATE"), {"b": bid})
    else:
        session.execute(text("UPDATE business_settings SET business_id = business_id WHERE business_id = :b"), {"b": bid})


def mark_outcome(session, business, user, prospect_id, outcome, *, moment: Optional[datetime] = None,
                 expected: Optional[str] = None) -> dict:
    """The owner marks a meeting, a win or a close, or undoes it (None).
    Who and when are recorded; no free text is kept. `expected` names the mark
    the owner is looking at; if it has changed (a second click, another tab),
    nothing happens (Codex review 2: one click undoes one mark)."""
    from services import aria_actions, outreach_setup as setup
    bid = str(business.id)
    moment = moment or now()
    if outcome is not None and outcome not in OUTCOMES:
        refuse(422, "Mark a meeting, a win or a close (or undo the mark).")
    if not user or not aria_actions._is_active_owner(session, business, user):
        session.rollback()
        refuse(403, "Only the business owner can mark meetings and wins.")
    _lock(session, bid)
    prospect = send.one(session, "outreach_prospects", bid, prospect_id, True)   # 404 for another business's
    doc = _doc(session, bid)
    marks = dict(doc.get(OUTCOMES_KEY) or {})
    events = list(((marks.get(str(prospect_id)) or {}).get("events")) or [])
    if expected is not None and (events[-1]["outcome"] if events else "none") != expected:
        session.rollback()
        refuse(409, "This person's mark changed just now. Please refresh and try again.")
    if outcome is None:
        if events:
            events.pop()                  # undo the latest mark; an earlier one stands
    elif not events or events[-1].get("outcome") != outcome:
        events.append({"outcome": outcome, "by": str(user), "at": moment.isoformat()})
    current = events[-1]["outcome"] if events else None
    stage = current or ("ready" if prospect.get("eligibility") == "eligible" else "new")
    session.execute(text("UPDATE outreach_prospects SET stage = :s, updated_at = :at "
                         "WHERE business_id = :b AND id = :p"),
                    {"s": stage, "at": moment, "b": bid, "p": str(prospect_id)})
    if events:
        marks[str(prospect_id)] = {"events": events}
    else:
        marks.pop(str(prospect_id), None)
    doc[OUTCOMES_KEY] = marks
    setup._save_settings_doc(session, bid, doc)
    session.commit()
    return {"prospect_id": str(prospect_id), "outcome": current}


# ------------------------------------------------------------------ Aria ---

def _session_and_business(business_id):
    """A session and the business, for Aria's tool, with outreach history access."""
    import json as _json
    from fastapi import HTTPException
    from sqlmodel import Session
    from auth import assert_feature_access
    from db import engine
    from services import outreach_setup
    session = Session(engine)
    business = outreach_setup.load_business_row(session, str(business_id))
    if business is None:
        session.close()
        refuse(404, "Business not found.")
    business.feature_flags = business.feature_flags if isinstance(business.feature_flags, dict) \
        else _json.loads(business.feature_flags or "{}")
    try:
        assert_feature_access(business, "outreach", retained_history=True)
    except HTTPException as exc:
        session.close()
        refuse(exc.status_code, str(exc.detail))
    return session, business


def aria(business_id, arguments: dict) -> dict:
    """Aria's `get_outreach_dashboard`: the same numbers, without spend."""
    arguments = arguments or {}
    if set(arguments) - {"brand_id", "period"}:
        return {"status_code": 422, "error": "Invalid arguments"}
    try:
        session, business = _session_and_business(business_id)
        try:
            out = build(session, business, brand_id=arguments.get("brand_id"),
                        period=arguments.get("period", "week"), include_spend=False)
            # OUT-29 (Codex code review 1): what Aria needs to explain why
            # sending stopped or rose: today's sends, each inbox's limit and
            # what sets it, the warm-up steps, and the automatic-sending switch.
            try:
                out["sending_today"] = today(session, business)
            except Exception:
                session.rollback()
                out["sending_today"] = {"status": "unavailable"}
            return out
        finally:
            session.rollback()
    except send.ActionRefused as exc:
        return {"status_code": exc.status_code, "error": exc.detail}


def today(session, business, moment: Optional[datetime] = None) -> dict:
    """OUT-29 B2 (Mike, 10 Dec 2026: "a summary of the campaign/sends in the
    dashboard each day"): per campaign inbox, what went today against its
    limit, what sets the limit and the next step; replies and bounces today;
    whether Aria sends by herself; how many emails wait for the owner and how
    many can still go today. Read-only; tenant-scoped on every table."""
    from services import outreach_autopilot, outreach_research, outreach_warmup
    moment = moment or now()
    bid = str(business.id)
    local = moment.astimezone(_london())
    day = local.date().isoformat()
    start = datetime(local.year, local.month, local.day, tzinfo=_london())
    sent = {}
    for mailbox, accepted in session.execute(text(
            "SELECT m.mailbox_id, m.accepted_at FROM outreach_messages m WHERE m.business_id = :b AND m.direction = 'outbound' "
            "AND m.origin = 'live' AND m.state = 'accepted' AND m.accepted_at IS NOT NULL "
            "AND (m.kind IS NULL OR m.kind <> 'bespoke')"), {"b": bid}).fetchall():
        when = send._parse(accepted)       # D2: the provider's acceptance, by UK date (as counts() does)
        if when is not None and start <= when <= moment:
            sent[str(mailbox)] = sent.get(str(mailbox), 0) + 1
    replies = {"human": 0, "bounces": 0}
    for (category, received) in session.execute(text(
            "SELECT category, received_at FROM outreach_replies WHERE business_id = :b"), {"b": bid}):
        when = send._parse(received)
        if when is None or when < start or when > moment:
            continue
        if category == "bounce":
            replies["bounces"] += 1
        elif category in HUMAN:
            replies["human"] += 1
    session.rollback()
    inboxes = []
    for box in send.rows(session, "outreach_mailboxes", bid):
        address = session.execute(text("SELECT email_address FROM email_accounts WHERE business_id = :b AND id = :m"),
                                  {"b": bid, "m": str(box["mailbox_id"])}).scalar()
        session.rollback()
        status = outreach_warmup.status(session, bid, box["mailbox_id"], moment)
        stepped_today = [s for s in status["steps"] if str(s.get("at", ""))[:10] == day]
        inboxes.append({"mailbox_id": str(box["mailbox_id"]), "address": address,
                        "sent_today": sent.get(str(box["mailbox_id"]), 0), "limit": status["limit"],
                        "binding": status["binding"], "stage": status["stage"], "next": status["next"],
                        "holding": status["unmet"] if status["stage"] == 10 and status["next"]
                        and status["next"]["sending_days_to_go"] == 0 else [],
                        "stepped_today": [s["to"] for s in stepped_today],
                        # Code review 2, finding 7: every recorded step, with when and why.
                        "steps": status["steps"],
                        "own_limit": int(box["daily_cap"] or 20)})
    room, campaigns = outreach_research._today_room(session, business, moment)
    session.rollback()
    from services import outreach_limits
    # OUT-30 A1: only a card a person can approve is "waiting for you"; the ones Aria is sending are counted apart.
    kinds, cache = {"owner": 0, "automatic": 0}, {}
    for (payload,) in session.execute(text(
            "SELECT payload FROM aria_actions WHERE business_id = :b AND action_type = 'send_outreach' "
            "AND status = 'proposed' AND expires_at > :at"), {"b": bid, "at": send.now()}).fetchall():
        kind = outreach_autopilot.kind_of(session, business, send.loads(payload) or {}, cache)
        if kind in kinds:
            kinds[kind] += 1
    session.rollback()
    autosend = outreach_autopilot.status_business(session, business)
    limits = outreach_limits.today(session, business, moment)
    by_box = {i["mailbox_id"]: i for i in limits["inboxes"]}
    for box in inboxes:                                      # the one limit per inbox (OUT-30 D1)
        shown = by_box.get(box["mailbox_id"]) or {}
        box.update(state=shown.get("state"), headroom=shown.get("headroom", 0), next_step=shown.get("next_step"),
                   limit=shown.get("cold_limit", box["limit"]), binding_word=shown.get("binding"))
    shared = counts(session, business, "today", moment)
    plan_all = outreach_autopilot.plan(session, business, moment, limit=None) if autosend["on"] or \
        autosend["campaign_grants"] else []
    shown_now = plan_all[:COMING_UP_SHOWN]
    rest = plan_all[COMING_UP_SHOWN:]
    coming = {"items": shown_now, "more_today": sum(1 for i in rest if i["when"] == "today"),
              "waiting": sum(1 for i in rest if i["when"] == "waiting")}
    pace = send._parse((_doc(session, bid).get(outreach_autopilot.PACE_KEY) or {}).get("next_at"))
    next_in = max(1, int((pace - moment).total_seconds() // 60) + 1) if pace and pace > moment and autosend["on"] else None
    return {"as_of": moment.isoformat(), "inboxes": inboxes, "sent_today": shared["emails_sent"],
            "next_automatic_minutes": next_in,
            "automatic_today": shared["automatic"], "replies_you_sent_today": shared["replies_you_sent"],
            "replies_today": replies["human"], "bounces_today": replies["bounces"],
            "waiting_for_you": kinds["owner"], "being_sent_automatically": kinds["automatic"],
            "room_left_today": outreach_research.left_today(room, campaigns),
            "autosend": {k: autosend[k] for k in ("on", "valid", "offer", "needed", "earned", "campaign_grants")},
            "limits": limits, "coming_up": coming,
            "timeline": _timeline(session, bid, shared, replies, inboxes, moment, local)}


COMING_UP_SHOWN = 10


def coming_up_detail(session, business, enrolment_id, moment: Optional[datetime] = None) -> dict:
    """OUT-30 A4/D3 "names on tap": who one Coming up row is. Tenant-scoped (another business's or an
    unknown enrolment is a 404) and retention-aware: past the person's retention date, or their unsent
    first-email deadline, every personal field is None and `details_withheld` is True."""
    import uuid as _uuid
    from services import outreach_erasure
    moment = moment or now()
    bid = str(business.id)
    try:
        _uuid.UUID(str(enrolment_id))
    except ValueError:
        refuse(404, "Not found.")
    found = send.rows(session, "outreach_enrolments", bid, "AND id = :e", {"e": str(enrolment_id)})
    if not found:
        session.rollback()
        refuse(404, "Not found.")
    e = found[0]
    people = send.rows(session, "outreach_prospects", bid, "AND id = :p", {"p": str(e["prospect_id"])})
    if not people:
        session.rollback()
        refuse(404, "Not found.")
    p = people[0]
    due = _parse(p.get("retention_due_at"))
    contacted = outreach_erasure.contacted_ids(session, bid, [str(p["id"])])
    never = not p.get("notice_provided_at") and str(p["id"]) not in contacted
    deadline = outreach_erasure.deadline(p) if p.get("captured_at") else None
    withheld = (due is not None and due <= moment) or (never and deadline is not None and deadline <= moment)
    session.rollback()
    keep = (lambda v: None) if withheld else (lambda v: v)
    return {"enrolment_id": str(e["id"]), "campaign_id": str(e["campaign_id"]), "step": int(e["next_step"]) + 1,
            "company": keep(p.get("company")), "role": keep(p.get("role")), "name": keep(p.get("name")),
            "email": keep(p.get("email")), "details_withheld": bool(withheld),
            "withhold_at": deadline.isoformat() if never and deadline is not None else None}


def _timeline(session, bid: str, shared: dict, replies: dict, inboxes: list, moment: datetime, local) -> list:
    """Today, from stored rows only: nothing estimated, nothing parsed out of prose."""
    day = local.date().isoformat()
    lines = []
    if shared["emails_sent"]:
        lines.append({"kind": "sent", "at": None, "count": shared["emails_sent"],
                      "automatic": shared["automatic"],
                      "text": f"{_plural(shared['emails_sent'], 'email', 'emails')} sent"
                              + (f", {shared['automatic']} of them automatically" if shared["automatic"] else "")})
    for box in inboxes:
        for step in box.get("steps") or []:
            when = _parse(step.get("at"))
            if when and when.astimezone(_london()).date().isoformat() == day:
                lines.append({"kind": "warmup", "at": step.get("at"), "mailbox_id": box["mailbox_id"],
                              "text": f"{box.get('address') or 'An inbox'} stepped up to {step.get('to')} emails a day"})
    if replies["human"]:
        lines.append({"kind": "replies", "at": None, "count": replies["human"],
                      "text": f"{_plural(replies['human'], 'reply', 'replies')} received"})
    cfg = _doc(session, bid).get("outreach_research") or {}
    written = _parse(cfg.get("last_summary_at"))
    if written is not None and written.astimezone(_london()).date().isoformat() == day and cfg.get("summary"):
        lines.append({"kind": "research", "at": cfg.get("last_summary_at"),
                      "text": f"Latest research ({written.astimezone(_london()).strftime('%H:%M')}): {cfg['summary']}"})
    elif cfg.get("last_run") == day:
        lines.append({"kind": "research", "at": None, "text": "Research started today; no results recorded yet"})
    else:
        lines.append({"kind": "research", "at": None, "text": "No research today"})
    return lines
