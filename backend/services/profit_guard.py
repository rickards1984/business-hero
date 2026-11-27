"""PROFIT-1 — never spend more running Business Hero than comes in.

Mike, 27 Oct 2026: "a net profit for all transactions ... with the alarm and
'kill switch' ensuring we don't lose money". See docs/PROFIT-1-TICKET.md.

This month's running costs are compared with monthly recurring income:
  * costs  = every AI call in the ledger (outreach through ai_router, the rest
             through the OpenAI SDK hook below) + voice minutes in pounds +
             fixed hosting costs (PLATFORM_FIXED_COSTS_PENCE);
  * income = the plan price of every active, paying subscription (recurring,
             not payments so far this month, so a customer billed on the 28th
             never makes the 2nd look like a loss) + top-ups paid this month.
             Before launch PROFIT_TRIAL_BUDGET_PENCE stands in; with neither,
             only the absolute AI_MONTHLY_KILL_PENCE applies.
At PROFIT_ALARM_PERCENT (40) Mike is alerted once a month (email + admin
banner); at PROFIT_KILL_PERCENT (80) non-essential AI pauses. Live calls,
reply sorting, unsubscribes and the owner's own chat are essential and never
stop.
"""
import contextlib
import logging
import os
import re
from contextvars import ContextVar
from datetime import datetime, timezone
from typing import Optional

from sqlalchemy import event, text

from services.metering import (ARIA_VOICE_METER, ARIA_VOICE_OVERAGE_METER, BOARD_VOICE_METER, BOARD_VOICE_OVERAGE_METER,
                               OVERAGE_METER, RECEPTIONIST_METER,
                               period_for)

logger = logging.getLogger(__name__)

PLAN_PRICE_PENCE = {"starter": 6900, "pro": 12900, "business": 26900}
ESSENTIAL = frozenset({"classify", "receptionist", "unsubscribe", "chat", "voice", "answer"})
PLATFORM = "platform"                          # ledger rows no business owns (platform_meters, migration 039)
VOICE_METERS = (RECEPTIONIST_METER, OVERAGE_METER, ARIA_VOICE_METER, ARIA_VOICE_OVERAGE_METER,
                BOARD_VOICE_METER, BOARD_VOICE_OVERAGE_METER)          # BM-2
TTS_PENCE_PER_1K_CHARS = 1.2                   # tts-1, $15 per million characters
# AI-1a (Codex review 2, finding 4): each speech model at its own rate. tts-1-hd
# is $30 per million characters; gpt-4o-mini-tts is billed by tokens (about
# 1.5c a minute) and is recorded at the tts-1-hd rate, on the high side. A
# speech model not listed is recorded at the highest rate, never the lowest.
TTS_PENCE_PER_1K_CHARS_BY_MODEL = {"tts-1": 1.2, "tts-1-hd": 2.4, "gpt-4o-mini-tts": 2.4}
# A call that sets no output limit is estimated at its model's own maximum
# output (Codex PROFIT-1 review 2); a model not listed, at the largest of these.
MODEL_MAX_OUTPUT_TOKENS = {"gpt-4o": 16384, "gpt-4o-mini": 16384, "gpt-4.1": 32768, "gpt-4.1-mini": 32768,
                           "gpt-5": 128000, "gpt-5-mini": 128000, "gpt-5.4": 128000, "tts-1": 0}
DEFAULT_MAX_OUTPUT_TOKENS = 128000
# VOICE-MIG: OpenAI $0.0045/min (27 Nov 2026); included in the existing
# conservative live-call allowance below, not added again to the ledger.
TRANSCRIBE_PENCE_PER_MINUTE = {"gpt-transcribe": .0045 * 100 / 1.27, "whisper-1": .006 * 100 / 1.27}
VOICE_DEFAULT_PENCE = 16                       # $0.20 a minute with Twilio folded in (PRICING-MODEL §2)
TOPUP_METER = "outreach_topup_pence"           # OUT-19 F: paid top-ups
ALERTED_METER = "profit_alerted"               # once per month per threshold
# A model the price table doesn't know is charged at this (pence per million
# tokens in, out): above every text model Business Hero uses, so never free.
UNPRICED_PENCE = (1600, 6400)



def now() -> datetime:
    """The clock (one per module, so a test can pin it)."""
    return datetime.now(timezone.utc)

def _int_env(name: str, default: Optional[int] = None) -> Optional[int]:
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    try:
        return max(0, int(raw))
    except ValueError:
        logger.error("%s is not a whole number; using %s", name, default)
        return default


def alarm_percent() -> int:
    return _int_env("PROFIT_ALARM_PERCENT", 40)


def kill_percent() -> int:
    return _int_env("PROFIT_KILL_PERCENT", 80)


def _sum(session, sql: str, params: dict) -> float:
    return float(session.execute(text(sql), params).scalar() or 0)


def income_detail(session, period: str, *, cash: bool = True) -> dict:
    """PROFIT-2 (Mike, 31 Oct 2026): each active, paying business's REAL
    monthly charge (its last full monthly Stripe invoice, net of VAT), or its
    plan price marked estimated until one is recorded; plus top-ups paid.
    Cash received is reported but never drives the alarm."""
    from services import stripe_income
    real = stripe_income.recurring_all(session, period)
    out = {"recurring_real_pence": 0, "recurring_estimated_pence": 0, "estimated_businesses": 0}
    for bid, plan, flags in session.execute(text(
            "SELECT id, plan_tier, feature_flags FROM businesses WHERE subscription_status = 'active' AND is_active = :t"),
            {"t": True}):
        if _complimentary(flags):
            continue                       # free by Mike's choice: no income (OUT-19 F)
        if str(bid) in real:
            out["recurring_real_pence"] += real[str(bid)]
        else:
            out["recurring_estimated_pence"] += PLAN_PRICE_PENCE.get((plan or "").lower(), 0)
            out["estimated_businesses"] += 1
    out["topups_pence"] = int(_sum(session, "SELECT coalesce(sum(value), 0) FROM usage_meters WHERE period = :p "
                                            "AND meter LIKE :m ESCAPE '\\'",
                                   {"p": period, "m": TOPUP_METER.replace("_", "\\_") + ":%"}))
    if cash:                              # display only: the guard's own path skips it
        # Received this month: paid invoices plus top-ups (top-ups are paid on
        # Checkout pages, not invoices, so nothing is counted twice).
        out["cash_received_pence"] = stripe_income.cash_pence(session, period) + out["topups_pence"]
    out["total_pence"] = out["recurring_real_pence"] + out["recurring_estimated_pence"] + out["topups_pence"]
    return out


def income(session, period: str) -> tuple:
    """(pence, basis) for the month."""
    total = income_detail(session, period, cash=False)["total_pence"]
    # Before launch the trial budget is a FLOOR, not only a stand-in for zero:
    # Mike's own (or a trial business's) subscription must not replace a
    # larger pre-launch budget (seen 28 Oct 2026: one Pro subscription, £129,
    # displaced a £200 trial budget and raised the alarm on fixed costs alone).
    trial = _int_env("PROFIT_TRIAL_BUDGET_PENCE") or 0
    if trial > total:
        return trial, "trial budget"
    if total:
        return total, "subscriptions"
    return 0, "none"


def _complimentary(flags) -> bool:
    if isinstance(flags, str):
        try:
            import json as _json
            flags = _json.loads(flags or "{}")
        except ValueError:
            return False
    return isinstance(flags, dict) and flags.get("complimentary") is True


def _voice_minutes(session, period: str, business_id=None) -> float:
    """Included AND overage minutes: overage is metered separately (Codex PROFIT-1 review 1)."""
    names = ", ".join(f":v{i}" for i in range(len(VOICE_METERS)))
    params = {"p": period, **{f"v{i}": m for i, m in enumerate(VOICE_METERS)}}
    where = ""
    if business_id is not None:
        where, params["b"] = " AND business_id = :b", str(business_id)
    return _sum(session, f"SELECT coalesce(sum(value), 0) FROM usage_meters WHERE period = :p AND meter IN ({names}){where}",
                params)


def costs(session, period: str) -> dict:
    from services import ai_costs
    ai = ai_costs.platform_total(session, period)    # every business's AI and the platform's own
    voice_minutes = _voice_minutes(session, period)
    voice = voice_minutes * _int_env("VOICE_COST_PENCE_PER_MINUTE", VOICE_DEFAULT_PENCE)
    from services import running_costs
    fixed, _source = running_costs.fixed_total(session, period)     # PROFIT-2: the itemised list, else Railway
    out = {"ai_pence": int(round(ai)), "voice_pence": int(round(voice)), "fixed_pence": int(fixed)}
    out["total_pence"] = out["ai_pence"] + out["voice_pence"] + out["fixed_pence"]
    return out


def _fixed_source(session, period: str) -> str:
    from services import running_costs
    return running_costs.fixed_total(session, period)[1]


def _percent(spent: int, earned: int) -> Optional[int]:
    return None if earned <= 0 else int(100 * spent // earned)


def status(session, *, moment: Optional[datetime] = None) -> dict:
    moment = moment or now()
    period = period_for(moment)
    earned, basis = income(session, period)
    spent = costs(session, period)
    pct = _percent(spent["total_pence"], earned)
    out = {"period": period, "income_pence": earned, "income_basis": basis, "costs": spent, "percent": pct,
           "alarm_percent": alarm_percent(), "kill_percent": kill_percent(),
           "alarm": pct is not None and pct >= alarm_percent(), "kill": pct is not None and pct >= kill_percent(),
           "losing": _losing(session, period),
           "alerts": {"email": bool(os.environ.get("PROFIT_ALERT_FROM_ACCOUNT") and os.environ.get("PROFIT_ALERT_TO"))},
           "income_detail": income_detail(session, period), "history": history(session, period),
           "fixed_costs_source": _fixed_source(session, period),
           "note": ""}
    if basis == "none":
        out["note"] = ("No income yet and no trial budget set: only the absolute AI limit (AI_MONTHLY_KILL_PENCE) "
                       "protects spend. Set PROFIT_TRIAL_BUDGET_PENCE before launch.")
    elif basis == "trial budget":
        out["note"] = ("Before launch: the trial budget stands in for income while it is higher than what "
                       "subscriptions bring in. Remove PROFIT_TRIAL_BUDGET_PENCE at launch.")
    if not out["alerts"]["email"]:
        out["note"] = (out["note"] + " Email alerts aren't set up (PROFIT_ALERT_FROM_ACCOUNT, PROFIT_ALERT_TO).").strip()
    return out


def _months(period: str, count: int) -> list:
    year, month = map(int, period.split("-"))
    out = []
    for _ in range(count):
        out.append(f"{year:04d}-{month:02d}")
        year, month = (year, month - 1) if month > 1 else (year - 1, 12)
    return list(reversed(out))


def history(session, period: str, months: int = 6) -> list:
    """The last six months: what was RECEIVED each month (paid invoices and
    top-ups, from that month's own records), running costs and margin. Never
    today's businesses or estimates applied to the past, so a past month
    doesn't change when a business leaves (Codex review 1)."""
    from services import stripe_income
    rows = []
    for month in _months(period, months):
        earned = stripe_income.cash_pence(session, month) + int(_sum(
            session, "SELECT coalesce(sum(value), 0) FROM usage_meters WHERE period = :p AND meter LIKE :m ESCAPE '\\'",
            {"p": month, "m": TOPUP_METER.replace("_", "\\_") + ":%"}))
        spent = costs(session, month)["total_pence"]
        rows.append({"period": month, "income_pence": earned, "costs_pence": spent, "margin_pence": earned - spent})
    return rows


def _losing(session, period: str) -> list:
    from services import stripe_income
    rate = _int_env("VOICE_COST_PENCE_PER_MINUTE", VOICE_DEFAULT_PENCE)
    real = stripe_income.recurring_all(session, period)
    rows = []
    for bid, name, plan, sub, active, flags in session.execute(text(
            "SELECT id, name, plan_tier, subscription_status, is_active, feature_flags FROM businesses")):
        paying = sub == "active" and bool(active) and not _complimentary(flags)
        price = (real.get(str(bid), PLAN_PRICE_PENCE.get((plan or "").lower(), 0))) if paying else 0
        ai = _sum(session, "SELECT coalesce(sum(value), 0) FROM usage_meters WHERE business_id = :b AND period = :p "
                           "AND meter = 'ai_pence'", {"b": str(bid), "p": period})
        voice = _voice_minutes(session, period, bid) * rate
        cost = int(round(ai + voice))
        if cost > price:
            rows.append({"business_id": str(bid), "name": name, "pays_pence": price, "costs_pence": cost,
                         "paying": paying})
    return rows


def allowed(session, *, purpose: Optional[str], moment: Optional[datetime] = None) -> bool:
    """False for non-essential AI once this month's costs reach the kill
    threshold of income. Essential work is never stopped here. (The absolute
    AI_MONTHLY_KILL_PENCE is ai_costs.allowed's; use that, or permits().)"""
    if purpose in ESSENTIAL:
        return True
    period = period_for(moment or now())
    earned, _ = income(session, period)
    if earned <= 0:
        return True
    pct = _percent(costs(session, period)["total_pence"], earned)
    return pct is None or pct < kill_percent()


# ---------------------------------------------------------------- alerts ---

def send_alert(subject: str, body: str) -> None:
    """Email Mike from the mailbox he named. Never raises."""
    account_id, to = os.environ.get("PROFIT_ALERT_FROM_ACCOUNT"), os.environ.get("PROFIT_ALERT_TO")
    if not (account_id and to):
        logger.error("Profit guard: %s (email alerts not set up)", subject)
        return
    try:
        from sqlmodel import Session
        from services.backend_main import backend_main    # HK-1: not `from main import`
        send_email_oauth = backend_main().send_email_oauth
        from models import EmailAccount
        with Session(_engine()) as s:
            account = s.get(EmailAccount, account_id)
            if account is None:
                raise LookupError("PROFIT_ALERT_FROM_ACCOUNT is not a connected mailbox")
            send_email_oauth(s, account, to, subject, body)
    except Exception:
        logger.exception("Profit guard: could not email the alert %r", subject)


def _fire(session) -> None:
    for subject, body in session.info.pop("profit_alerts", []):
        send_alert(subject, body)


def _drop(session, *_args) -> None:
    session.info.pop("profit_alerts", None)


def check_after_record(session, moment: datetime) -> None:
    """Called by ai_costs.record in the recording transaction: a threshold
    crossed for the first time this month is marked in that transaction and
    alerted after it commits (dropped if it rolls back)."""
    from services import ai_costs
    period = period_for(moment)
    earned, basis = income(session, period)
    if earned <= 0:
        return
    spent = costs(session, period)
    pct = _percent(spent["total_pence"], earned)
    if pct is None:
        return
    for name, threshold in (("alarm", alarm_percent()), ("kill", kill_percent())):
        if pct < threshold:
            continue
        meter = f"{ALERTED_METER}:{name}"
        if not ai_costs.has_platform_table(session):
            logger.error("Profit guard: %s%% of income reached but migration 039 isn't applied, so no alert can be "
                         "marked or sent", threshold)
            continue
        if ai_costs.platform_value(session, meter, period):
            continue
        ai_costs.platform_add(session, meter, period, 1, moment)
        what = ("non-essential AI is now paused" if name == "kill"
                else "Business Hero's running costs are getting close to its income")
        subject = f"Business Hero: costs have reached {threshold}% of this month's income — {what}"
        body = (f"This month ({period}) costs are £{spent['total_pence'] / 100:.2f} against income of "
                f"£{earned / 100:.2f} ({basis}): {pct}%.\n\nAI £{spent['ai_pence'] / 100:.2f} · voice "
                f"£{spent['voice_pence'] / 100:.2f} · fixed £{spent['fixed_pence'] / 100:.2f}.\n\n"
                "See the admin panel for which businesses cost more than they pay.")
        if not session.info.get("profit_hooks"):
            event.listen(session, "after_commit", _fire)
            event.listen(session, "after_rollback", _drop)
            event.listen(session, "after_soft_rollback", _drop)
            session.info["profit_hooks"] = True
        session.info.setdefault("profit_alerts", []).append((subject, body))


# ------------------------------------------------- every AI call recorded ---

_attribution: ContextVar = ContextVar("profit_attribution", default=None)


@contextlib.contextmanager
def attributed(business_id, purpose: str):
    """AI calls inside the block are recorded for this business and purpose."""
    token = _attribution.set((str(business_id) if business_id else PLATFORM, purpose))
    try:
        yield
    finally:
        _attribution.reset(token)


def permits(purpose: str) -> bool:
    """ai_costs.allowed (the absolute limit AND the profit guard), in its own
    short session, for code without one. A failure holds non-essential AI
    (fail closed)."""
    try:
        from sqlmodel import Session
        from services import ai_costs
        with Session(_engine()) as s:
            ok = ai_costs.allowed(s, purpose=purpose)
            s.rollback()
            return ok
    except Exception:
        logger.exception("Profit guard unavailable: %s held (fail closed)", purpose)
        return purpose in ESSENTIAL


_accounted: ContextVar = ContextVar("profit_accounted", default=False)


@contextlib.contextmanager
def accounted():
    """SDK calls inside the block are recorded by their caller (ai_router), so
    the hook never records them too (Codex PROFIT-1 review 1)."""
    token = _accounted.set(True)
    try:
        yield
    finally:
        _accounted.reset(token)


def periodic_check(moment: Optional[datetime] = None) -> bool:
    """From the scheduler: voice minutes or fixed costs can cross a threshold
    with no AI call to notice it. Never raises; True when the check ran."""
    try:
        from sqlmodel import Session
        from services import ai_costs
        with Session(_engine()) as s:
            # The ledger's own lock, so this check and a cost being recorded
            # never both claim a threshold and send it twice (Codex PROFIT-1 review 2).
            ai_costs._serialise(s)
            check_after_record(s, moment or now())
            s.commit()
        return True
    except Exception:
        logger.exception("Profit guard periodic check failed")
        return False


def _engine():
    from db import engine
    return engine


def _tokens(usage) -> tuple:
    def first(*names):
        for n in names:
            v = getattr(usage, n, None)
            if isinstance(v, int):
                return v
        return None
    return first("prompt_tokens", "input_tokens"), first("completion_tokens", "output_tokens")


def _request_estimate(kwargs) -> tuple:
    """(input, output) tokens a request could use at most, from what was sent:
    every character a token, the full output limit."""
    import json as _json
    billable = {k: kwargs.get(k) for k in ("messages", "input", "instructions", "tools", "functions",
                                           "response_format", "text") if kwargs.get(k) is not None}
    try:
        chars = len(_json.dumps(billable, default=str))
    except Exception:
        chars = len(str(billable))
    out = kwargs.get("max_completion_tokens") or kwargs.get("max_tokens") or kwargs.get("max_output_tokens")
    if not out:
        model = re.sub(r"-\d{4}-\d{2}-\d{2}$", "", str(kwargs.get("model") or ""))
        out = MODEL_MAX_OUTPUT_TOKENS.get(model, DEFAULT_MAX_OUTPUT_TOKENS)
    return chars, int(out)


def _record_call(model: str, tokens_in, tokens_out, kwargs, *, purpose_default="unattributed") -> None:
    from services import ai_costs
    if ai_costs._collecting.get() is not None or _accounted.get():
        return   # recorded by its caller (ai_router / research): never twice
    from sqlmodel import Session
    business_id, purpose = _attribution.get() or (PLATFORM, purpose_default)
    estimated = tokens_in is None or tokens_out is None
    if estimated:
        # No reported usage: the request's own maximum, never free (review 1).
        tokens_in, tokens_out = _request_estimate(kwargs)
    pence, priced = None, False
    for name in (model, re.sub(r"-\d{4}-\d{2}-\d{2}$", "", model)):
        try:
            pence = ai_costs.cost("openai", name, tokens_in, tokens_out)
            model, priced = name, True
            break
        except ai_costs.Unpriced:
            continue
    if not priced:
        pence = (tokens_in * UNPRICED_PENCE[0] + tokens_out * UNPRICED_PENCE[1]) / 1_000_000
        estimated = True
    with Session(_engine()) as s:
        ai_costs.record(s, None if business_id == PLATFORM else business_id, purpose=purpose, provider="openai",
                        model=model, input_tokens=tokens_in, output_tokens=tokens_out, pence=pence, estimated=estimated)
        s.commit()


def record_direct(model: str, tokens_in: int, tokens_out: int, *, estimated: bool, purpose: str, business_id) -> None:
    """For AI calls made without the SDK (direct HTTP): never raises."""
    def go():
        with attributed(business_id, purpose):
            _record_call(model, None if estimated else int(tokens_in), None if estimated else int(tokens_out),
                         {"messages": "x" * int(tokens_in), "max_completion_tokens": int(tokens_out)})
    _safely(go)


def _record_response(result, kwargs) -> None:
    model = str(getattr(result, "model", None) or kwargs.get("model") or "unknown")
    tokens_in, tokens_out = _tokens(getattr(result, "usage", None))
    _record_call(model, tokens_in, tokens_out, kwargs)


def _record_failure(kwargs) -> None:
    """A call that raised may still have been billed (a timeout after the
    provider started): recorded at its request's maximum, as estimated."""
    _record_call(str(kwargs.get("model") or "unknown"), None, None, kwargs)


def _refused_unbilled(exc: BaseException) -> bool:
    """A 400 is the provider refusing the request as written, before any
    work: nothing is billed, so nothing is estimated (Codex BM-5 review 1,
    finding 4: a known refusal retried at once was charged twice)."""
    return getattr(exc, "status_code", None) == 400


def _safely(fn, *args) -> None:
    try:
        fn(*args)
    except Exception:
        logger.exception("Could not record an AI call's cost")


class Paused(RuntimeError):
    """A non-essential AI call refused at the kill switch, before it reaches the
    provider. Callers that already fall back on an AI failure (email drafts,
    the inbox briefing) fall back on this too."""


def _refuse_if_paused() -> None:
    """Gate at the SDK itself: a call attributed to a non-essential purpose is
    refused once the kill switch is on (Codex PROFIT-1 review 1). Calls the
    router records (accounted) have their own checks; unattributed calls are
    not refused here."""
    attribution = _attribution.get()
    if attribution is None or _accounted.get():
        return
    purpose = attribution[1]
    if purpose not in ESSENTIAL and not permits(purpose):
        raise Paused(f"{purpose} paused: this month's costs have reached the kill threshold of income")


def wrap_create(fn, recorder=None):
    """The SDK's create, recording each call's cost; recording never breaks the
    call. Works whether the SDK's create returns a value or an awaitable (the
    async client's create is not itself a coroutine function: review 1)."""
    import functools
    import inspect
    if getattr(fn, "_profit_wrapped", False):
        return fn   # already recording: never twice
    recorder = recorder or _record_response

    @functools.wraps(fn)
    def wrapped(*args, **kwargs):
        _refuse_if_paused()
        try:
            result = fn(*args, **kwargs)
        except BaseException as exc:
            if not _refused_unbilled(exc):
                _safely(_record_failure, kwargs)
            raise
        if inspect.isawaitable(result):
            async def finish():
                try:
                    value = await result
                except BaseException as exc:
                    if not _refused_unbilled(exc):
                        _safely(_record_failure, kwargs)
                    raise
                _safely(recorder, value, kwargs)
                return value
            return finish()
        _safely(recorder, result, kwargs)
        return result
    wrapped._profit_wrapped = True
    return wrapped


def _record_speech(result, kwargs) -> None:
    """Text-to-speech, charged per character of the text (voice: essential)."""
    from services import ai_costs
    if ai_costs._collecting.get() is not None or _accounted.get():
        return
    from sqlmodel import Session
    business_id, _ = _attribution.get() or (PLATFORM, "voice")
    rate = TTS_PENCE_PER_1K_CHARS_BY_MODEL.get(str(kwargs.get("model") or ""),
                                               max(TTS_PENCE_PER_1K_CHARS_BY_MODEL.values()))
    pence = len(str(kwargs.get("input") or "")) * rate / 1000
    with Session(_engine()) as s:
        ai_costs.record(s, None if business_id == PLATFORM else business_id, purpose="voice", provider="openai",
                        model=str(kwargs.get("model") or "tts"), pence=pence, estimated=True)
        s.commit()


def install_openai_hook() -> None:
    """Wrap the OpenAI SDK's text-call entry points once, at startup."""
    try:
        from openai.resources.chat import completions
        from openai.resources import responses
    except ImportError:
        return
    targets = [(completions.Completions, "create", None), (completions.AsyncCompletions, "create", None),
               (responses.Responses, "create", None), (responses.AsyncResponses, "create", None)]
    try:
        from openai.resources.audio import speech
        targets += [(speech.Speech, "create", _record_speech), (speech.AsyncSpeech, "create", _record_speech)]
    except ImportError:
        pass
    for owner, attr, recorder in targets:
        current = getattr(owner, attr, None)
        if current is not None and not getattr(current, "_profit_wrapped", False):
            setattr(owner, attr, wrap_create(current, recorder))



def record_realtime_speech(*, model, input_tokens, output_tokens, pence, estimated, business_id=None) -> None:
    """Record each WebSocket speech attempt, including failed/cancelled ones.

    Uses the existing voice ledger purpose, so it appears beside old TTS costs.
    Called off the event loop. Recording errors are logged, as for SDK calls.
    """
    from services import ai_costs
    from sqlmodel import Session
    def go():
        bid = business_id
        if bid is None:
            bid, _ = _attribution.get() or (PLATFORM, "voice")
        with Session(_engine()) as session:
            ai_costs.record(session, None if bid == PLATFORM else bid, purpose="voice", provider="openai",
                            model=model, input_tokens=input_tokens, output_tokens=output_tokens,
                            pence=pence, estimated=estimated)
            session.commit()
    _safely(go)
