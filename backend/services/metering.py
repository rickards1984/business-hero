"""Usage metering — BH-012 (RC1 P0-2).

The receptionist's minutes are counted, capped and shown, so a plan's
allowance means something. Rules: ENTITLEMENT-SPEC PART E and DECISION 2;
Mike's decisions of 10 Oct 2026 (ADR 0001 D19):

  * allowances: Starter 0, Pro 120, Business 350, beta 350 minutes a month;
  * minutes counted to the second (stored 4dp, shown 1dp);
  * the month is the UK calendar month (`usage_meters.period`, YYYY-MM);
  * a call is never longer than 20 minutes; a call that exhausts the
    allowance completes, and the NEXT is refused;
  * opt-in overage at £0.45/min, on its own meter, up to an owner-set cap
    (£100 if they switch metering on without choosing);
  * the owner is told once a month per state (allowance used up; cap
    reached), by email + in-app banner (+ WhatsApp when switched on).

The meter is generic (`meter` is a name); the receptionist is metered first.
Aria voice gets its own meter in the ticket that repairs it.

`usage_meters` has UNIQUE (business_id, meter, period); every increment is a
single upsert on it, so two calls ending at once both count.
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal
from types import SimpleNamespace
from typing import Optional, Tuple
from zoneinfo import ZoneInfo

from sqlalchemy import text

logger = logging.getLogger(__name__)

LONDON = ZoneInfo("Europe/London")

RECEPTIONIST_METER = "receptionist_minutes"
OVERAGE_METER = "receptionist_overage_minutes"
# NS-V1 / Mike's V1 (14 Oct 2026): Aria's voice draws on the SAME pool of
# voice minutes as the receptionist. Its own meters keep the split visible;
# the allowance, the overage and the cap are judged on the total.
ARIA_VOICE_METER = "aria_voice_minutes"
ARIA_VOICE_OVERAGE_METER = "aria_voice_overage_minutes"
# BM-2 / Mike's decisions of 6 Nov 2026: board-meeting voice is its OWN pool,
# with its own allowance, so meetings never use the minutes that answer
# customers' calls. The spend cap is still one cap over every pool's overage.
BOARD_VOICE_METER = "board_meeting_voice_minutes"
BOARD_VOICE_OVERAGE_METER = "board_meeting_voice_overage_minutes"
_SOURCES = {
    "receptionist": (RECEPTIONIST_METER, OVERAGE_METER),
    "aria_voice": (ARIA_VOICE_METER, ARIA_VOICE_OVERAGE_METER),
    "board_meeting": (BOARD_VOICE_METER, BOARD_VOICE_OVERAGE_METER),
}
VOICE_POOL = "voice"
BOARD_POOL = "board_meeting"
_POOL_SOURCES = {VOICE_POOL: ("receptionist", "aria_voice"), BOARD_POOL: ("board_meeting",)}
_SOURCE_POOL = {src: pool for pool, sources in _POOL_SOURCES.items() for src in sources}
# A board-meeting voice session's id starts with this, so a lost session is
# recovered into the board pool.
BOARD_SESSION_PREFIX = "bm-"
BOARD_SESSION_MAX_SECONDS = 3600
WARN_AT_SHARE = Decimal("0.8")
# "Told this month" markers live in the same table, so they reset with it.
_NOTIFIED_PREFIX = "notified:"
# One row per metered call ("accrued:<calls.id>"), so a call is counted once.
_ACCRUED_PREFIX = "accrued:"
# The notice outbox: "pending:<state>" is written when a limit is reached and
# cleared only when a delivery is acknowledged (Codex BH-012 review 2).
_PENDING_PREFIX = "pending:"
RECONCILE_BATCH = 500
# NS-V1 (Codex review 1, finding 1): a live Aria voice session keeps a
# durable heartbeat — "voice-open:<session id>", value = minutes so far — so
# that if its end-of-session accrual fails, recovery bills it from the last
# beat. Removed only after a successful accrual. Not a meter: the ':' keeps
# it out of every usage sum, like the other markers.
_VOICE_OPEN_PREFIX = "voice-open:"
# Minutes already billed for one voice session (Codex NS-V1 review 2): the
# accrual TOPS UP to the session's total, so the end-of-session accrual and
# recovery can arrive in either order, or twice, and the session is billed
# exactly its total, once, in the month it STARTED.
_VOICE_ACCRUED_PREFIX = "voice-accrued:"

CALL_HARD_CAP_SECONDS = 1200
OVERAGE_RATE_GBP = Decimal("0.45")
DEFAULT_SPEND_CAP_GBP = Decimal("100")
MAX_SPEND_CAP_GBP = Decimal("10000")

_ALLOWANCES = {"starter": Decimal("0"), "pro": Decimal("120"),
               "business": Decimal("350"), "beta": Decimal("350")}
_BOARD_ALLOWANCES = {"starter": Decimal("0"), "pro": Decimal("60"),
                     "business": Decimal("150"), "beta": Decimal("150")}
_POOL_ALLOWANCES = {VOICE_POOL: _ALLOWANCES, BOARD_POOL: _BOARD_ALLOWANCES}

STATE_OK = "ok"
STATE_ALLOWANCE = "allowance_exhausted"
STATE_CAP = "spend_cap_reached"

_FOUR_DP = Decimal("0.0001")
_TWO_DP = Decimal("0.01")


def now() -> datetime:
    """The current time, aware. A function so tests can pin the clock."""
    return datetime.now(LONDON)


def period_for(moment: datetime) -> str:
    """The UK calendar month a moment falls in, as YYYY-MM."""
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=ZoneInfo("UTC"))
    return moment.astimezone(LONDON).strftime("%Y-%m")


def allowance_minutes(plan_tier: Optional[str], pool: str = VOICE_POOL) -> Decimal:
    """Unknown or missing tiers get nothing: an allowance is never guessed."""
    return _POOL_ALLOWANCES[pool].get((plan_tier or "").strip().lower(), Decimal("0"))


def minutes_from_seconds(seconds: Optional[int]) -> Decimal:
    if not seconds or seconds < 0:
        return Decimal("0.0000")
    return (Decimal(int(seconds)) / Decimal(60)).quantize(_FOUR_DP, rounding=ROUND_HALF_UP)


def call_time_limit_seconds(configured: Optional[int]) -> int:
    """A business's own setting may shorten a call, never lengthen it past 20
    minutes (DECISION 2: an AI talking to a voicemail loop can burn a day's
    budget unnoticed)."""
    if configured and 0 < int(configured) < CALL_HARD_CAP_SECONDS:
        return int(configured)
    return CALL_HARD_CAP_SECONDS


def load_business(session, business_id: str) -> Optional[SimpleNamespace]:
    """Read the metering fields straight from `businesses`: the ORM model does
    not declare metered_usage_enabled or monthly_spend_cap_gbp, so reading
    them off it would always look 'off'."""
    row = session.execute(
        text("SELECT id, name, plan_tier, metered_usage_enabled, monthly_spend_cap_gbp "
             "FROM businesses WHERE id = :business_id"),
        {"business_id": business_id},
    ).fetchone()
    if row is None:
        return None
    return SimpleNamespace(id=str(row[0]), name=row[1], plan_tier=row[2],
                           metered_usage_enabled=bool(row[3]),
                           monthly_spend_cap_gbp=_dec(row[4]))


def _dec(value) -> Optional[Decimal]:
    if value is None:
        return None
    return value if isinstance(value, Decimal) else Decimal(str(value))


def _read(session, business_id: str, meter: str, period: str) -> Decimal:
    row = session.execute(
        text("SELECT value FROM usage_meters WHERE business_id = :business_id "
             "AND meter = :meter AND period = :period"),
        {"business_id": business_id, "meter": meter, "period": period},
    ).fetchone()
    return _dec(row[0]) if row is not None else Decimal("0")


def _add(session, business_id: str, meter: str, period: str, amount: Decimal) -> None:
    """One atomic upsert on UNIQUE (business_id, meter, period)."""
    if amount <= 0:
        return
    session.execute(
        text("""
            INSERT INTO usage_meters (business_id, meter, period, value, updated_at)
            VALUES (:business_id, :meter, :period, :amount, CURRENT_TIMESTAMP)
            ON CONFLICT (business_id, meter, period)
            DO UPDATE SET value = usage_meters.value + excluded.value,
                          updated_at = CURRENT_TIMESTAMP
        """),
        {"business_id": business_id, "meter": meter, "period": period,
         "amount": amount},
    )


def _spend_cap(business) -> Decimal:
    cap = _dec(getattr(business, "monthly_spend_cap_gbp", None))
    return cap if cap is not None else DEFAULT_SPEND_CAP_GBP


def _state(used, allowance, metered, spend, cap) -> str:
    if used < allowance:
        return STATE_OK
    if metered and spend < cap:
        return STATE_OK
    return STATE_CAP if metered else STATE_ALLOWANCE


def usage(session, business, pool: str = VOICE_POOL) -> dict:
    return _usage_for(session, business, period_for(now()), pool)


def _usage_for(session, business, period: str, pool: str = VOICE_POOL) -> dict:
    bid = str(business.id)
    by_source = {}
    used = overage = all_overage = Decimal("0")
    for source, (inside_meter, over_meter) in _SOURCES.items():
        over = _read(session, bid, over_meter, period)
        all_overage += over          # the spend cap is one cap over every pool (BM-2)
        if _SOURCE_POOL[source] != pool:
            continue
        inside = _read(session, bid, inside_meter, period)
        used += inside
        overage += over
        by_source[source] = inside + over
    allowance = allowance_minutes(getattr(business, "plan_tier", None), pool)
    metered = bool(getattr(business, "metered_usage_enabled", False))
    spend = (all_overage * OVERAGE_RATE_GBP).quantize(_TWO_DP, rounding=ROUND_HALF_UP)
    cap = _spend_cap(business)
    return {
        "period": period,
        "allowance_minutes": allowance,
        "used_minutes": used,
        "remaining_minutes": max(allowance - used, Decimal("0")),
        "overage_minutes": overage,
        "overage_spend_gbp": spend,
        "metered_usage_enabled": metered,
        "spend_cap_gbp": cap,
        "overage_rate_gbp": OVERAGE_RATE_GBP,
        "state": _state(used, allowance, metered, spend, cap),
        "by_source": by_source,
        "pool": pool,
        "warn": allowance > 0 and used >= allowance * WARN_AT_SHARE,
    }


def seconds_allowed(u: dict) -> int:
    """How long a NEW board-meeting voice session may run (BM-2): the minutes
    left inside the allowance, plus, with extra minutes on, what the rest of
    the spend cap buys; never more than an hour, never less than nothing."""
    if u["state"] != STATE_OK:
        return 0
    minutes = u["remaining_minutes"]
    if u["metered_usage_enabled"]:
        left = max(u["spend_cap_gbp"] - u["overage_spend_gbp"], Decimal("0"))
        minutes += left / u["overage_rate_gbp"]
    return int(min(Decimal(BOARD_SESSION_MAX_SECONDS), minutes * 60))


def seconds_left_in_call(limit_seconds: int, started_at: datetime,
                         at: Optional[datetime] = None) -> int:
    """Seconds a call may still run. The limit counts from the moment the
    call STARTED, so call setup is inside the 20 minutes, not added to it
    (Codex BH-012 review 1)."""
    current = at or datetime.now(ZoneInfo("UTC"))
    if started_at.tzinfo is None:
        started_at = started_at.replace(tzinfo=ZoneInfo("UTC"))
    elapsed = (current - started_at).total_seconds()
    return max(0, int(limit_seconds - elapsed))


def _lock(session, business_id: str, period: str) -> None:
    """Serialise allowance allocation per business and month. Without it, two
    calls ending together each read the same 'remaining' and both spend it
    (Codex BH-012 review 1: 122 included + 6 overage instead of 120 + 8).
    A transaction advisory lock is released at commit. SQLite, used by the
    tests, has no concurrent writers to lock against."""
    dialect = getattr(getattr(session, "bind", None), "dialect", None)
    if getattr(dialect, "name", "") != "postgresql":
        return
    session.execute(
        text("SELECT pg_advisory_xact_lock(hashtextextended(:key, 0))"),
        {"key": f"metering:{business_id}:{period}"},
    )


def _claim(session, business_id: str, meter: str, period: str) -> bool:
    """Atomically take a once-only marker. True if THIS caller took it."""
    row = session.execute(
        text("""
            INSERT INTO usage_meters (business_id, meter, period, value, updated_at)
            VALUES (:business_id, :meter, :period, 1, CURRENT_TIMESTAMP)
            ON CONFLICT (business_id, meter, period) DO NOTHING
            RETURNING meter
        """),
        {"business_id": business_id, "meter": meter, "period": period},
    ).fetchone()
    return row is not None


def _release(session, business_id: str, meter: str, period: str) -> None:
    session.execute(
        text("DELETE FROM usage_meters WHERE business_id = :business_id "
             "AND meter = :meter AND period = :period"),
        {"business_id": business_id, "meter": meter, "period": period},
    )


def _notices_apply(business) -> bool:
    """A plan with no minutes and no extra minutes switched on has nothing to
    be warned about (the same rule as the in-app banner)."""
    return (allowance_minutes(getattr(business, "plan_tier", None)) > 0
            or bool(getattr(business, "metered_usage_enabled", False)))


def notify_owner(business, state: str, current_usage: dict) -> bool:
    """Send the notice (email + WhatsApp when on). Returns False if nothing
    was delivered, so it stays pending and is tried again. Called only by
    the delivery worker, never inside a call or the incoming-call request."""
    try:
        from services.metering_notify import send_usage_notice
        return send_usage_notice(business, state, current_usage)
    except Exception as exc:
        logger.error("[Metering] owner notice failed for %s (%s): %s",
                     getattr(business, "id", "?"), state, exc)
        return False


def _queue_notice(session, business, state: str, period: str, pool: str = VOICE_POOL) -> None:
    """Record that the owner must be told — a durable pending marker, cheap
    and local. Nothing is sent here: the scheduler's worker delivers it, so a
    crash cannot lose it and the call path is never held up by email.
    The board pool's own allowance is told on the meeting screen, not by
    email; a spend cap reached is one cap, told as before (BM-2)."""
    if pool != VOICE_POOL and state != STATE_CAP:
        return
    if not _notices_apply(business):
        return
    bid = str(business.id)
    if _read(session, bid, f"{_NOTIFIED_PREFIX}{state}", period) > 0:
        return
    _claim(session, bid, f"{_PENDING_PREFIX}{state}", period)


def deliver_pending_notices(session, lookup=None) -> int:
    """The worker: send this month's pending notices. A notice is marked
    sent only when a channel ACKNOWLEDGES it; otherwise it stays pending
    for the next run. Returns how many were delivered."""
    lookup = lookup or load_business
    period = period_for(now())
    rows = session.execute(
        text("SELECT business_id, meter FROM usage_meters "
             "WHERE period = :period AND meter LIKE :prefix"),
        {"period": period, "prefix": f"{_PENDING_PREFIX}%"},
    ).fetchall()
    delivered = 0
    for business_id, meter in rows:
        bid = str(business_id)
        state = meter[len(_PENDING_PREFIX):]
        business = lookup(session, bid)
        if business is None:
            continue
        if _read(session, bid, f"{_NOTIFIED_PREFIX}{state}", period) > 0:
            _release(session, bid, meter, period)
            session.commit()
            continue
        current = usage(session, business)
        if state == STATE_CAP and current["state"] != STATE_CAP:
            # One spend cap over every pool (BM-2, Codex review 1 finding 2):
            # a cap reached through board-meeting voice is still true while
            # the receptionist pool has minutes left inside its allowance.
            current = usage(session, business, BOARD_POOL)
        if current["state"] != state:
            # No longer true — e.g. the cap was raised or extra minutes were
            # switched on before delivery (Codex BH-012 review 3). Dropped
            # without marking the month notified, so a later limit is told.
            _release(session, bid, meter, period)
            session.commit()
            continue
        if notify_owner(business, state, current) is False:
            continue  # stays pending; the next run tries again
        _claim(session, bid, f"{_NOTIFIED_PREFIX}{state}", period)
        _release(session, bid, meter, period)
        session.commit()
        delivered += 1
    return delivered


def display(u: dict) -> dict:
    """The figures as the app and Aria show them: minutes to one decimal
    place, money to the penny. One formatter, so the two cannot disagree."""
    return {
        "period": u["period"],
        "allowance_minutes": f"{u['allowance_minutes']:.0f}",
        "used_minutes": f"{u['used_minutes']:.1f}",
        "remaining_minutes": f"{u['remaining_minutes']:.1f}",
        "overage_minutes": f"{u['overage_minutes']:.1f}",
        "overage_spend_gbp": f"{u['overage_spend_gbp']:.2f}",
        "overage_rate_gbp": f"{u['overage_rate_gbp']:.2f}",
        "metered_usage_enabled": u["metered_usage_enabled"],
        "spend_cap_gbp": f"{u['spend_cap_gbp']:.2f}",
        "state": u["state"],
        "by_source": {k: f"{v:.1f}" for k, v in (u.get("by_source") or {}).items()},
    }


def admit_call(session, business, pool: str = VOICE_POOL) -> Tuple[bool, Optional[str]]:
    """May a NEW call be answered? A call already in progress is never cut
    off for running past the allowance — only by the 20-minute cap. A refusal
    queues a notice (e.g. a cap lowered below what is already spent), but
    nothing is sent here, and a failure recording that notice NEVER turns the
    refusal into an answer (Codex BH-012 review 2)."""
    state = usage(session, business, pool)["state"]
    if state == STATE_OK:
        return True, None
    try:
        _queue_notice(session, business, state, period_for(now()), pool)
        session.commit()
    except Exception as exc:
        logger.error("[Metering] could not queue notice for %s: %s",
                     getattr(business, "id", "?"), exc)
        try:
            session.rollback()
        except Exception:
            pass
    return False, state


def record_call(session, business, duration_seconds: Optional[int],
                call_id: Optional[str] = None, at: Optional[datetime] = None,
                source: str = "receptionist") -> dict:
    """Accrue a finished call from its actual duration, in the month it
    happened. Inside the allowance it counts there; past it, with metering
    on, the rest goes to overage; with metering off it still counts as used
    (the call was allowed to finish). With a `call_id` it is counted ONCE,
    however often it is recorded — so a failed accrual can be retried
    (reconcile_unmetered_calls). Commits. Queues a notice only for the
    CURRENT month: a past month's limit says nothing about today's calls."""
    period = period_for(at or now())
    bid = str(business.id)
    _lock(session, bid, period)
    if call_id and not _claim(session, bid, f"{_ACCRUED_PREFIX}{call_id}", period):
        current = _usage_for(session, business, period)
        session.commit()  # end the transaction: release the advisory lock
        return current

    _allocate(session, business, period, minutes_from_seconds(duration_seconds), source)
    after = _usage_for(session, business, period, _SOURCE_POOL[source])
    if after["state"] != STATE_OK and period == period_for(now()):
        _queue_notice(session, business, after["state"], period, _SOURCE_POOL[source])
    session.commit()
    return after


def _allocate(session, business, period: str, minutes: Decimal, source: str) -> None:
    """Inside the allowance it counts there; past it, with metering on, the
    rest goes to overage; with metering off it still counts as used. The
    allowance is the shared pool (Mike's V1), judged on every source."""
    bid = str(business.id)
    inside_meter, over_meter = _SOURCES[source]
    pool = _SOURCE_POOL[source]
    before = _usage_for(session, business, period, pool)
    remaining = max(before["allowance_minutes"] - before["used_minutes"], Decimal("0"))
    if before["metered_usage_enabled"]:
        inside = min(minutes, remaining)
        _add(session, bid, inside_meter, period, inside)
        _add(session, bid, over_meter, period, minutes - inside)
    else:
        _add(session, bid, inside_meter, period, minutes)


def accrue_session(session, business, session_key: str, seconds,
                   period: Optional[str] = None, source: str = "aria_voice") -> dict:
    """Bill a voice session up to `seconds` in total, in `period` (the month
    it started). Tops up: only minutes beyond those already billed for this
    session are added, so a recovered heartbeat followed by the real total,
    the real total followed by a late heartbeat, or a repeat, all end at
    exactly the session's total. Locked per business and month. Commits."""
    period = period or period_for(now())
    bid = str(business.id)
    _lock(session, bid, period)
    marker = f"{_VOICE_ACCRUED_PREFIX}{session_key}"
    minutes = minutes_from_seconds(seconds)
    extra = minutes - _read(session, bid, marker, period)
    if extra > 0:
        _allocate(session, business, period, extra, source)
        _add(session, bid, marker, period, extra)
    after = _usage_for(session, business, period, _SOURCE_POOL[source])
    if extra > 0 and after["state"] != STATE_OK and period == period_for(now()):
        _queue_notice(session, business, after["state"], period, _SOURCE_POOL[source])
    session.commit()
    return after


def reconcile_unmetered_calls(session) -> int:
    """Meter finished receptionist calls that never reached the meter (the
    accrual at call end failed, or the process stopped). The calls table is
    the durable record; each call is counted once by its id. This month and
    last only, missing markers found in SQL, at most RECONCILE_BATCH per run
    (Codex BH-012 review 2: no full-history fetch every 15 minutes)."""
    current = now()
    first_of_month = current.astimezone(LONDON).replace(day=1, hour=0, minute=0,
                                                        second=0, microsecond=0)
    since = (first_of_month - timedelta(days=1)).replace(day=1)
    periods = {period_for(current), period_for(since)}
    rows = session.execute(
        text("""
            SELECT c.id, c.business_id, c.ended_at, c.started_at, c.duration_seconds
              FROM calls c
             WHERE c.source = 'receptionist'
               AND c.duration_seconds > 0
               AND COALESCE(c.ended_at, c.started_at) >= :since
               AND NOT EXISTS (
                     SELECT 1 FROM usage_meters m
                      WHERE m.business_id = c.business_id
                        AND m.meter = 'accrued:' || CAST(c.id AS TEXT))
             ORDER BY COALESCE(c.ended_at, c.started_at)
             LIMIT :batch
        """),
        {"since": since.astimezone(ZoneInfo("UTC")), "batch": RECONCILE_BATCH},
    ).fetchall()
    metered = 0
    for call_id, business_id, ended_at, started_at, seconds in rows:
        moment = _parse_moment(ended_at or started_at)
        if moment is None or period_for(moment) not in periods:
            continue
        business = load_business(session, str(business_id))
        if business is None:
            continue
        record_call(session, business, int(seconds), call_id=str(call_id), at=moment)
        metered += 1
    return metered


async def call_watchdog(seconds: float, closers) -> None:
    """End a call when its time is up, whatever it is doing — including
    still setting up (Codex BH-012 review 2). `closers` close the call's
    sockets; closing them ends every loop that reads them."""
    import asyncio
    await asyncio.sleep(max(0.0, seconds))
    logger.warning("[Metering] call reached its time limit; closing it")
    for close in closers:
        try:
            await close()
        except Exception:
            pass


def _parse_moment(value) -> Optional[datetime]:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=ZoneInfo("UTC"))
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=ZoneInfo("UTC"))


def voice_session_heartbeat(session, business, session_id: str, seconds,
                            period: Optional[str] = None) -> None:
    """Record how long a live voice session has run (replacing, not adding).
    `period` pins the session to the month it started in. Commits."""
    moment = now()
    session.execute(
        text("""
            INSERT INTO usage_meters (business_id, meter, period, value, updated_at)
            VALUES (:business_id, :meter, :period, :value, :now)
            ON CONFLICT (business_id, meter, period)
            DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at
        """),
        {"business_id": str(business.id), "meter": f"{_VOICE_OPEN_PREFIX}{session_id}",
         "period": period or period_for(moment), "value": minutes_from_seconds(seconds),
         "now": moment},
    )
    session.commit()


def live_board_session(session, business_id: str, fresh_seconds: int = 180) -> bool:
    """Is a board-meeting voice session running for this business? A fresh
    heartbeat says so. One at a time (Codex BM-2 review 1, finding 1): two
    sessions admitted together would each be given the same minutes. Call
    with `lock_board_admission` held, so two admissions cannot both see none."""
    cutoff = now() - timedelta(seconds=fresh_seconds)
    rows = session.execute(
        text("SELECT updated_at FROM usage_meters WHERE business_id = :b AND meter LIKE :p"),
        {"b": str(business_id), "p": f"{_VOICE_OPEN_PREFIX}{BOARD_SESSION_PREFIX}%"},
    ).fetchall()
    for (updated_at,) in rows:
        beat = _parse_moment(updated_at)
        if beat is not None and beat >= cutoff:
            return True
    return False


def lock_board_admission(session, business_id: str) -> None:
    """Serialise board-meeting voice admissions per business until the first
    heartbeat is committed (PostgreSQL; SQLite has one writer)."""
    dialect = getattr(getattr(session, "bind", None), "dialect", None)
    if getattr(dialect, "name", "") != "postgresql":
        return
    session.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:key, 0))"),
                    {"key": f"board-voice-admission:{business_id}"})


def voice_session_closed(session, business, session_id: str) -> None:
    """The session's accrual succeeded: its heartbeat is no longer needed."""
    session.execute(
        text("DELETE FROM usage_meters WHERE business_id = :business_id AND meter = :meter"),
        {"business_id": str(business.id), "meter": f"{_VOICE_OPEN_PREFIX}{session_id}"},
    )
    session.commit()


def reconcile_open_voice_sessions(session, lookup=None, stale_after_seconds: int = 300,
                                  at: Optional[datetime] = None, alive=()) -> int:
    """Bill every voice session whose heartbeat stopped without a closing
    accrual (the process died, or the database failed at the end), from its
    last beat, once (`voice-<id>` is the accrual's idempotency key). Sessions
    still running here (`alive`) or beating recently are left alone."""
    lookup = lookup or load_business
    moment = at or now()
    rows = session.execute(
        text("SELECT business_id, meter, period, value, updated_at FROM usage_meters "
             "WHERE meter LIKE :prefix"),
        {"prefix": f"{_VOICE_OPEN_PREFIX}%"},
    ).fetchall()
    billed = 0
    for business_id, meter, period, value, updated_at in rows:
        sid = meter[len(_VOICE_OPEN_PREFIX):]
        beat = _parse_moment(updated_at)
        if sid in alive or beat is None or (moment - beat).total_seconds() < stale_after_seconds:
            continue
        business = lookup(session, str(business_id))
        if business is None:
            continue
        # The heartbeat's own period is the session's start month.
        accrue_session(session, business, sid, int(Decimal(str(value)) * 60), period=period,
                       source="board_meeting" if sid.startswith(BOARD_SESSION_PREFIX) else "aria_voice")
        session.execute(
            text("DELETE FROM usage_meters WHERE business_id = :business_id "
                 "AND meter = :meter AND period = :period"),
            {"business_id": str(business_id), "meter": meter, "period": period})
        session.commit()
        billed += 1
    return billed


# OUT-6: monthly accepted and held counts both live in usage_meters. Events
# identify operations and their frozen period; they are not a second allowance.
OUTREACH_SENT = 'outreach_emails_sent'
OUTREACH_HELD = 'outreach_emails_reserved'


def lock_outreach_usage(session, business, *, moment, mailbox_id=None):
    """Called after the shared business/settings lock, before contact locks."""
    bid, period = str(business.id), period_for(moment)
    _lock(session, bid, period)
    for meter in (OUTREACH_SENT, OUTREACH_HELD):
        session.execute(text(
            'INSERT INTO usage_meters (business_id,meter,period,value,updated_at) '
            'VALUES (:b,:m,:p,0,CURRENT_TIMESTAMP) ON CONFLICT (business_id,meter,period) DO NOTHING'),
            {'b': bid, 'm': meter, 'p': period})
        suffix = ' FOR UPDATE' if session.get_bind().dialect.name == 'postgresql' else ''
        session.execute(text('SELECT value FROM usage_meters WHERE business_id=:b AND meter=:m AND period=:p' + suffix),
                        {'b': bid, 'm': meter, 'p': period}).fetchone()

    if mailbox_id is not None:
        from services.outreach_send import rows, insert
        for scope, ident in (('business', bid), ('mailbox', str(mailbox_id))):
            params = {'s': scope, 'i': ident, 'd': moment.astimezone(LONDON).date().isoformat()}
            found = rows(session, 'outreach_daily_usage', bid,
                         'AND scope_type=:s AND scope_id=:i AND local_date=:d', params, True)
            if not found:
                insert(session, 'outreach_daily_usage', bid, scope_type=scope, scope_id=ident,
                       local_date=params['d'], reserved=0, accepted=0, unknown=0)


def _outreach_delta(session, bid, meter, period, amount):
    session.execute(text('UPDATE usage_meters SET value=value+:n,updated_at=CURRENT_TIMESTAMP '
                         'WHERE business_id=:b AND meter=:m AND period=:p'),
                    {'b': bid, 'm': meter, 'p': period, 'n': amount})


def month_bounds(day):
    """A UK calendar month as (first day, first day of the next month, Monday–
    Friday count): the window and size of a brand's monthly allowance (OUT-18)."""
    first = day.replace(day=1)
    following = (first.replace(day=28) + timedelta(days=4)).replace(day=1)
    weekdays = sum(1 for n in range((following - first).days) if (first + timedelta(days=n)).weekday() < 5)
    return first, following, weekdays


def mailbox_daily_cap(box, health=None, boost=20) -> int:
    """A campaign mailbox's warm-up limit for a day: the one the send path
    enforces below, as a number (0 when it may not send at all) so research can
    size itself to it (OUT-19 D). Health freshness is the send path's check.

    OUT-19 G: an inbox at stage 20 with a boost (30, 40 or 50, granted by the
    owner once it qualifies) may send that many cold emails. The inbox's own
    limit follows the boost when left at 20; a provider's recorded limit
    always binds."""
    from services.outreach_send import loads
    health = loads(box['health_evidence']) or {} if health is None else health
    if not box['enabled'] or box['pause_reason'] or box['health_status'] != 'pass':
        return 0
    if not (health.get('domain_control') is True and health.get('from_aligned') is True and
            all(health.get(k) == 'pass' for k in ('spf', 'dkim', 'dmarc'))):
        return 0
    days = box['sending_days'] or 0
    stage = 5 if days < 5 else 10
    if box['warmup_stage'] == 20:
        # OUT-29 A1: reached by itself (health_reviewed_at records when; no owner review needed).
        if not (days >= 10 and box['health_reviewed_at']):
            return 0
        stage = 20
    if box['warmup_stage'] > stage:
        return 0
    base = min(stage, box['warmup_stage'])
    if base == 20 and boost in (30, 40, 50):
        base = boost
    from services.outreach_boost import follow, provider_limit
    limits = [base, follow(box['daily_cap'], base)]
    if provider_limit(health) is not None:
        limits.append(provider_limit(health))
    return max(0, min(limits))


def mailbox_ceiling(box, cap, health=None) -> int:
    """Everything the inbox may send today, replies included: the safety
    ceiling (cap + 20, at most 70), and never above a provider's recorded
    limit, which binds the inbox's whole sending (OUT-19 G, Codex review 1)."""
    from services.outreach_send import loads
    from services.outreach_boost import provider_limit
    health = loads(box['health_evidence']) or {} if health is None else health
    ceiling = reply_ceiling(cap)
    provider = provider_limit(health)
    return min(ceiling, provider) if provider is not None else ceiling


REPLY_HEADROOM, REPLY_CEILING_MAX = 20, 70     # OUT-19 decision 2


def reply_ceiling(cap: int) -> int:
    """An inbox's safety ceiling for a day, replies included: its warm-up
    limit plus 20, never above 70 (OUT-19 decision 2). 0 when it may not send."""
    return min(REPLY_CEILING_MAX, cap + REPLY_HEADROOM) if cap > 0 else 0


def reply_headroom(session, bid: str, mailbox_id: str, moment) -> dict:
    """How many more emails this inbox may send today, replies included, and
    whether replies are close to its ceiling (OUT-19 E: the owner is then
    offered a boost, a second inbox, or replying themselves)."""
    from services.outreach_send import rows
    from services import outreach_boost
    boxes = rows(session, 'outreach_mailboxes', bid, 'AND mailbox_id=:m', {'m': str(mailbox_id)})
    cap = mailbox_daily_cap(boxes[0], boost=outreach_boost.level(session, bid, mailbox_id)) if len(boxes) == 1 else 0
    ceiling = mailbox_ceiling(boxes[0], cap) if len(boxes) == 1 else 0
    usage = rows(session, 'outreach_daily_usage', bid, 'AND scope_type=:s AND scope_id=:i AND local_date=:d',
                 {'s': 'mailbox', 'i': str(mailbox_id), 'd': moment.astimezone(LONDON).date().isoformat()})
    used = sum(usage[0][k] or 0 for k in ('reserved', 'accepted', 'unknown')) if usage else 0
    left = max(0, ceiling - used)
    # Remaining allowance is not the same as able to send: the send path also
    # needs today's passing health check (Codex OUT-19 E review 1).
    checked = _parse_moment(boxes[0]['health_checked_at']) if len(boxes) == 1 else None
    blocked = None
    if cap == 0:
        blocked = "This inbox isn't passing its checks, so it can't send"
    elif checked is None or checked > moment or checked.astimezone(LONDON).date() != moment.astimezone(LONDON).date():
        # As the send path: a check dated in the future, or not today, doesn't count.
        blocked = "Today's inbox check hasn't run yet; sending starts once it passes"
    return {'cap': cap, 'ceiling': ceiling, 'used': int(used), 'left': left, 'blocked': blocked,
            'near_ceiling': blocked is None and ceiling > 0 and left <= REPLY_NEAR}


def _parse_moment(value):
    from services.outreach_send import _parse
    return _parse(value)


REPLY_NEAR = 5     # replies left today at which the owner is shown the choices


def reserve_outreach_usage(session, business, *, operation_key, mailbox_id, prospect_id, message_id, moment):
    """Reserve once; caller owns transaction, rollback and action claim."""
    from services.outreach_send import rows, one, require, insert, loads, _parse
    bid = str(business.id)
    lock_outreach_usage(session, business, moment=moment)
    period = period_for(moment)
    require(not rows(session, 'outreach_usage_events', bid, 'AND operation_key=:k', {'k': operation_key}),
            'This email has already been sent or is being sent')
    settings = one(session, 'outreach_settings', bid, lock=True)
    mailboxes = rows(session, 'outreach_mailboxes', bid, 'AND mailbox_id=:m', {'m': mailbox_id}, True)
    require(len(mailboxes) == 1, "This inbox isn't set up for outreach")
    box = mailboxes[0]
    name = _inbox_name(session, bid, mailbox_id)
    local = moment.astimezone(LONDON)
    health = loads(box['health_evidence']) or {}
    # OUT-29 A6: each refusal says what is wrong and with which inbox.
    require(box['enabled'] and not box['pause_reason'],
            f"{name} is paused: {box['pause_reason'] or 'switched off in outreach settings'}")
    checked = _parse(box['health_checked_at'])
    require(checked and checked <= moment and checked.astimezone(LONDON).date() == local.date(),
            f"Today's inbox check for {name} hasn't run yet: it runs from 7am on weekdays")
    failing = [label for key, label in (('spf', 'SPF'), ('dkim', 'DKIM'), ('dmarc', 'DMARC'))
               if health.get(key) != 'pass']
    failing += [label for key, label in (('domain_control', 'domain'), ('from_aligned', 'From address'))
                if health.get(key) is not True]
    require(box['health_status'] == 'pass' and not failing,
            f"{name} failed today's inbox check: {', '.join(failing) or 'see outreach settings'}")
    days = box['sending_days'] or 0
    stage = 5 if days < 5 else 10
    inconsistent = f"{name}'s warm-up record doesn't add up; it can't send until support checks it"
    if box['warmup_stage'] == 20:
        require(days >= 10 and box['health_reviewed_at'], inconsistent)
        stage = 20
    require(box['warmup_stage'] <= stage, inconsistent)
    # One number for the send path and research (OUT-19 D), with the boost (G).
    from services import outreach_boost
    boost = outreach_boost.level(session, bid, mailbox_id) if box['warmup_stage'] == 20 else 20
    cap = mailbox_daily_cap(box, health, boost=boost)
    require(cap > 0, f"{name} has no sending allowance today")
    message = one(session, 'outreach_messages', bid, message_id)
    campaign = one(session, 'outreach_campaigns', bid, message['campaign_id'])
    start = local.replace(hour=0, minute=0, second=0, microsecond=0)
    # OUT-19 decision 2: answering someone who wrote back is conversation, not
    # cold outreach. A reply skips every cold limit below (campaign, brand,
    # month, the inbox's warm-up limit) and counts only against the inbox's
    # safety ceiling; cold emails are counted without replies.
    reply = message['kind'] == 'bespoke'
    cold = "AND (m.kind IS NULL OR m.kind <> 'bespoke') "   # anything not known to be a reply is cold
    if not reply:
        # OUT-19 F: a paid brand sends cold email only once paid for (replies never wait).
        from services import outreach_billing
        require(outreach_billing.brand_live(session, bid, campaign['brand_id'], moment),
                'This brand is waiting for payment')
        _cold_limits(session, bid, campaign, settings, mailbox_id, cap, local, cold, boost=boost,
                     brand_boost=outreach_boost.brand_level(session, bid, campaign['brand_id']),
                     inbox=(name, box, health))
    for scope, scope_id, limit in (('business', bid, None), ('mailbox', mailbox_id, mailbox_ceiling(box, cap, health))):
        usage = rows(session, 'outreach_daily_usage', bid, 'AND scope_type=:s AND scope_id=:i AND local_date=:d',
                     {'s': scope, 'i': scope_id, 'd': local.date().isoformat()}, True)
        if not usage:
            ident = insert(session, 'outreach_daily_usage', bid, scope_type=scope, scope_id=scope_id,
                           local_date=local.date().isoformat(), reserved=0, accepted=0, unknown=0)
            usage = [one(session, 'outreach_daily_usage', bid, ident)]
        u = usage[0]
        if limit is not None:
            require(sum(u[k] or 0 for k in ('reserved', 'accepted', 'unknown')) < limit,
                    f"{name} has reached today's safety ceiling ({limit} emails including replies). "
                    "It goes again tomorrow.")
        session.execute(text('UPDATE outreach_daily_usage SET reserved=reserved+1 WHERE business_id=:b AND id=:id'), {'b': bid, 'id': u['id']})
    month_start = start.replace(day=1)
    month_end = (month_start.replace(day=28) + timedelta(days=4)).replace(day=1)
    insert(session, 'outreach_usage_events', bid, operation_key=operation_key, kind=OUTREACH_SENT,
           quantity=1, state='reserved', period_start=month_start.astimezone(ZoneInfo('UTC')),
           period_end=month_end.astimezone(ZoneInfo('UTC')), mailbox_id=mailbox_id,
           local_send_date=local.date().isoformat(), message_id=message_id)
    _outreach_delta(session, bid, OUTREACH_HELD, period, 1)


def _inbox_name(session, bid, mailbox_id) -> str:
    """The inbox's address, for messages the owner reads."""
    address = session.execute(text("SELECT email_address FROM email_accounts WHERE business_id = :b AND id = :m"),
                              {'b': str(bid), 'm': str(mailbox_id)}).scalar()
    return str(address) if address else 'This inbox'


_LIVE_EVENT = "u.state IN ('reserved','committed','unknown') "
_JOIN_MESSAGE = ("FROM outreach_usage_events u JOIN outreach_messages m "
                 "ON m.business_id=u.business_id AND m.id=u.message_id ")
_JOIN_CAMPAIGN = "JOIN outreach_campaigns c ON c.business_id=m.business_id AND c.id=m.campaign_id "
COLD = "AND (m.kind IS NULL OR m.kind <> 'bespoke') "   # anything not known to be a reply is cold


def brand_limits(settings, brand_boost, day) -> tuple:
    """A brand's daily limit of new emails and its month's allowance (that
    limit times the UK month's weekdays), as admission reads them (OUT-18)."""
    from services.outreach_boost import follow
    daily_limit = follow(min(20, settings['business_daily_cap']), brand_boost)
    return daily_limit, daily_limit * month_bounds(day)[2]


def cold_counts(session, bid, *, brand_id=None, campaign_id=None, mailbox_id=None, local, cold=COLD) -> dict:
    """This UK day's and month's held and sent COLD emails (reserved, committed
    or unknown), for a campaign, a brand and an inbox: the one place admission
    and the owner's limits screen both read them (OUT-30 A2)."""
    day = local.date().isoformat()
    first, following, _ = month_bounds(local.date())
    one = lambda sql, **p: session.execute(text(sql), {'b': bid, **p}).scalar()   # noqa: E731
    out = {}
    if brand_id is not None:
        out['brand_day'] = one("SELECT count(*) " + _JOIN_MESSAGE + _JOIN_CAMPAIGN +
                               "WHERE u.business_id=:b AND c.brand_id=:br AND u.local_send_date=:d AND " + _LIVE_EVENT + cold,
                               br=str(brand_id), d=day)
        out['brand_month'] = one("SELECT count(*) " + _JOIN_MESSAGE + _JOIN_CAMPAIGN +
                                 "WHERE u.business_id=:b AND c.brand_id=:br AND u.local_send_date>=:first "
                                 "AND u.local_send_date<:following AND " + _LIVE_EVENT + cold,
                                 br=str(brand_id), first=first.isoformat(), following=following.isoformat())
    if campaign_id is not None:
        out['campaign'] = one("SELECT count(*) " + _JOIN_MESSAGE +
                              "WHERE u.business_id=:b AND m.campaign_id=:c AND u.local_send_date=:d AND " + _LIVE_EVENT + cold,
                              c=campaign_id, d=day)
    if mailbox_id is not None:
        out['inbox'] = one("SELECT count(*) " + _JOIN_MESSAGE +
                           "WHERE u.business_id=:b AND u.mailbox_id=:mb AND u.local_send_date=:d AND " + _LIVE_EVENT + cold,
                           mb=str(mailbox_id), d=day)
    return {k: int(v or 0) for k, v in out.items()}


def _cold_limits(session, bid, campaign, settings, mailbox_id, cap, local, cold, boost=20, brand_boost=20,
                 inbox=None):
    """The limits on cold emails (initial and follow-ups), each counted from
    this UK day's held and sent cold emails, under the business lock. With a
    boost (OUT-19 G), a campaign or brand limit left at 20 follows it; one the
    owner set lower still binds."""
    from services.outreach_send import require
    from services.outreach_boost import follow
    used = cold_counts(session, bid, brand_id=campaign['brand_id'], campaign_id=campaign['id'],
                       mailbox_id=mailbox_id, local=local, cold=cold)
    campaign_limit = follow(campaign['daily_cap'], boost)
    require(used['campaign'] < campaign_limit,
            f"This campaign has sent today's {campaign_limit} (this campaign's limit). It goes again tomorrow.")
    # OUT-18 (Mike, Option A): the daily limit of new emails is PER BRAND —
    # 20, or the owner's lower business_daily_cap — counted like the campaign
    # cap from this UK day's held and sent emails, under the business lock.
    # The brand's limit follows the highest boost among its sending inboxes:
    # one policy with research (outreach_boost.brand_level).
    daily_limit, month_limit = brand_limits(settings, brand_boost, local.date())
    require(used['brand_day'] < daily_limit,
            f"This brand has sent today's {daily_limit} (the brand's daily limit). It goes again tomorrow.")
    # The monthly allowance is per brand too (Mike, 25 Oct 2026): the daily
    # limit times this UK month's weekdays, so no brand runs out mid-campaign.
    # The business-wide sent/held meters are still kept for reporting.
    require(used['brand_month'] < month_limit,
            f"Monthly outreach allowance for this brand used up ({month_limit} this month). "
            "It goes again next month.")
    # The inbox's warm-up limit is for cold emails; replies have the ceiling.
    name, label = 'This inbox', 'warm-up limit'
    if inbox is not None:
        from services.outreach_warmup import limit_and_reason
        name, (_, reason) = inbox[0], limit_and_reason(inbox[1], inbox[2], boost)
        label = {'your limit': 'your limit for this inbox', 'provider': "the email provider's limit"}.get(
            reason, 'warm-up limit')
    require(used['inbox'] < cap, f"{name} has sent today's {cap} ({label}). It goes again tomorrow.")


def settle_outreach_usage(session, business, *, operation_key, outcome, evidence):
    """Idempotently settle in the reservation's original UK period. No commit.

    Unknown remains held. Authoritative reconciliation may later resolve an
    unknown once, but terminal events never change state or charge twice.
    """
    from services.outreach_send import rows, require, lock_business, _parse
    bid = str(business.id)
    lock_business(session, bid)
    events = rows(session, 'outreach_usage_events', bid, 'AND operation_key=:k AND kind=:kind',
                  {'k': operation_key, 'kind': OUTREACH_SENT})
    require(len(events) == 1)
    event = events[0]
    lock_outreach_usage(session, business, moment=_parse(event['period_start']))
    if event['state'] in ('committed', 'released'):
        return False
    target = {'accepted': 'committed', 'definitely_not_accepted': 'released', 'unknown': 'unknown'}[outcome]
    if event['state'] == target:
        return False
    period = period_for(_parse(event['period_start']))
    old_column = 'reserved' if event['state'] == 'reserved' else 'unknown'
    for scope, ident in (('business', bid), ('mailbox', str(event['mailbox_id']))):
        usage = rows(session, 'outreach_daily_usage', bid, 'AND scope_type=:s AND scope_id=:i AND local_date=:d',
                     {'s': scope, 'i': ident, 'd': event['local_send_date']}, True)
        require(len(usage) == 1 and usage[0][old_column] >= 1)
        u = usage[0]
        extra = ',accepted=accepted+1' if target == 'committed' else ',unknown=unknown+1' if target == 'unknown' else ''
        session.execute(text(f'UPDATE outreach_daily_usage SET {old_column}={old_column}-1{extra} WHERE business_id=:b AND id=:id'), {'b': bid, 'id': u['id']})
        if scope == 'mailbox' and target == 'committed' and u['accepted'] == 0:
            session.execute(text('UPDATE outreach_mailboxes SET warmup_stage=CASE WHEN warmup_stage=5 AND sending_days+1>=5 THEN 10 ELSE warmup_stage END,sending_days=sending_days+1 WHERE business_id=:b AND mailbox_id=:m'), {'b': bid, 'm': ident})
    if target != 'unknown':
        _outreach_delta(session, bid, OUTREACH_HELD, period, -1)
    if target == 'committed':
        _outreach_delta(session, bid, OUTREACH_SENT, period, 1)
    session.execute(text('UPDATE outreach_usage_events SET state=:s,updated_at=CURRENT_TIMESTAMP WHERE business_id=:b AND id=:id'), {'s': target, 'b': bid, 'id': event['id']})
    return True
