"""The Aria home's figures, computed once on the server — NS-B7 (Codex
review 1, findings 1, 2, 5, 6).

The home page used to add up the first 50 invoices in the browser, from the
gross amount, and count "action required" emails in the latest 200. So it
could say "none overdue" when one was, ignore part-payments, and miss older
emails. These figures are computed here, over ALL of the business's rows,
and Aria's invoice summary tool uses the same receivables function, so the
home and Aria can never disagree (North Star P2).
"""

from datetime import date, datetime, timedelta, timezone
from typing import Optional
from zoneinfo import ZoneInfo

from sqlalchemy import text

# Statuses that are not money owed, whatever the balance column says.
_NOT_OWED = ("paid", "draft", "void", "voided", "deleted", "cancelled")
EMAIL_ACTION_WINDOW_DAYS = 14

# What is still owed on an invoice — one authority per kind of row, matched
# to how each is written (Codex NS-B7 reviews 2 and 3):
# * Synced from accounts software (external_id set): the provider's own
#   balance, amount_due, is the ledger; failing that, amount less the
#   provider's amount_paid. A payment ticked in the app (paid_amount) does not
#   override it — the next sync is the truth (a local "paid" status still
#   removes the row via the status filter until then).
# * Local (manual, CSV, from a quote): amount less what was recorded as paid
#   in the app. Here amount_due is only ever the full amount at creation (and
#   a CSV update can leave it stale), so it is not used.
# Never below zero: the outer query counts only balances above zero.
_LOCAL_PAID = """CASE WHEN COALESCE(amount_paid, 0) > COALESCE(paid_amount, 0)
                      THEN COALESCE(amount_paid, 0) ELSE COALESCE(paid_amount, 0) END"""
_BALANCE = f"""
    CASE
      WHEN external_id IS NOT NULL THEN COALESCE(amount_due, amount - COALESCE(amount_paid, 0))
      ELSE amount - {_LOCAL_PAID}
    END
"""


def invoice_owed(conn, business_id: str, invoice_id: str) -> bool:
    """The receivables rule for ONE invoice: still owed (a balance above zero,
    not archived, not a settled/never-issued status). Used again immediately
    before a chase is sent (Codex AUTO-1 review 1, finding 4)."""
    not_owed = ", ".join(f"'{s}'" for s in _NOT_OWED)
    row = conn.execute(text(f"""
        SELECT {_BALANCE} FROM invoices
        WHERE id = :invoice_id AND business_id = :business_id
          AND (archived IS NULL OR archived = false)
          AND LOWER(status) NOT IN ({not_owed})
    """), {"invoice_id": str(invoice_id), "business_id": str(business_id)}).fetchone()
    return row is not None and row[0] is not None and float(row[0]) > 0


def uk_today(now: Optional[datetime] = None) -> date:
    """The UK calendar day — the one invoices are dated in. Used by the home
    AND Aria's invoice summary, so "overdue" means the same in both."""
    now = now or datetime.now(timezone.utc)
    return now.astimezone(ZoneInfo("Europe/London")).date()


def receivables(conn, business_id: str, today: date) -> dict:
    """Outstanding and overdue balances over every invoice of this business."""
    not_owed = ", ".join(f"'{s}'" for s in _NOT_OWED)
    row = conn.execute(text(f"""
        SELECT
          COALESCE(SUM(CASE WHEN bal > 0 THEN bal ELSE 0 END), 0),
          COALESCE(SUM(CASE WHEN bal > 0 THEN 1 ELSE 0 END), 0),
          COALESCE(SUM(CASE WHEN bal > 0 AND due_date < :today THEN bal ELSE 0 END), 0),
          COALESCE(SUM(CASE WHEN bal > 0 AND due_date < :today THEN 1 ELSE 0 END), 0)
        FROM (
          SELECT {_BALANCE} AS bal, due_date
          FROM invoices
          WHERE business_id = :business_id
            AND (archived IS NULL OR archived = false)
            AND LOWER(status) NOT IN ({not_owed})
        ) owed
    """), {"business_id": str(business_id), "today": today}).fetchone()
    return {
        "outstanding_total": round(float(row[0] or 0), 2),
        "outstanding_count": int(row[1] or 0),
        "overdue_total": round(float(row[2] or 0), 2),
        "overdue_count": int(row[3] or 0),
    }


def _iso(value) -> Optional[str]:
    if value is None:
        return None
    if isinstance(value, str):
        value = datetime.fromisoformat(value)
    if value.tzinfo is None:  # these sync columns are stored without a zone, in UTC
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc).isoformat()


def emails_needing_action(conn, business_id: str, since: datetime) -> int:
    """ARIA-1a: the important mail received since `since`, by the one rule
    (services.inbox_sorting). It counted ai_category = 'Action Required',
    which nothing writes, so the dashboard always said 0."""
    from services.inbox_sorting import IMPORTANT_SQL
    return int(conn.execute(text(f"""
        SELECT COUNT(*) FROM email_messages
        WHERE business_id = :business_id AND {IMPORTANT_SQL}
          AND received_at >= :since
    """), {"business_id": str(business_id), "since": since}).scalar() or 0)


def outreach_last_7_days(conn, business, now: Optional[datetime] = None) -> dict:
    """OUT-30 A3: the home's outreach figure is the one shared count (outreach
    dashboard `counts`), the same as the Outreach screens and Aria's tool."""
    from services import outreach_dashboard
    return outreach_dashboard.counts(conn, business, "week", now or datetime.now(timezone.utc))


def summary(conn, business_id: str, now: Optional[datetime] = None) -> dict:
    now = now or datetime.now(timezone.utc)
    today = uk_today(now)
    bid = str(business_id)
    since = now - timedelta(days=EMAIL_ACTION_WINDOW_DAYS)
    action_required = emails_needing_action(conn, bid, since)
    email_synced = conn.execute(text("""
        SELECT MAX(s.last_synced_at) FROM email_sync_states s
        JOIN email_accounts a ON a.id = s.email_account_id
        WHERE a.business_id = :business_id
    """), {"business_id": bid}).scalar()
    xero_synced = conn.execute(text(
        "SELECT MAX(last_sync_at) FROM xero_connections WHERE business_id = :business_id"),
        {"business_id": bid}).scalar()
    other_synced = conn.execute(text(
        "SELECT MAX(last_sync_at) FROM accounting_connections WHERE business_id = :business_id"),
        {"business_id": bid}).scalar()
    accounting = [v for v in (_iso(xero_synced), _iso(other_synced)) if v]
    return {
        "as_of": now.astimezone(timezone.utc).isoformat(),
        "invoices": receivables(conn, bid, today),
        "emails": {"action_required": int(action_required or 0),
                   "window_days": EMAIL_ACTION_WINDOW_DAYS},
        "synced": {
            "email": _iso(email_synced),
            "accounting": max(accounting) if accounting else None,
        },
        "automated": recent_automated(conn, bid, now),
        "outreach": _outreach_or_none(conn, bid, now),
        "replies": open_chase_replies(conn, bid),
    }


def _outreach_or_none(conn, bid: str, now: datetime):
    from types import SimpleNamespace
    try:
        return outreach_last_7_days(conn, SimpleNamespace(id=bid), now)
    except Exception:   # a business with no outreach tables to read must never break the home
        try:
            conn.rollback()
        except Exception:
            pass
        return None


def open_chase_replies(conn, business_id: str) -> list:
    """Replies to chases awaiting the owner (AUTO-2): chasing those customers
    is paused until they choose Resume or Stop."""
    from types import SimpleNamespace
    from services import chase_replies
    return chase_replies.open_replies(conn, SimpleNamespace(id=str(business_id)))


def recent_automated(conn, business_id: str, now: Optional[datetime] = None,
                     days: int = 7) -> list:
    """What Aria did on her own lately (AUTO-1), for the home: automatic
    chases actually sent, newest first. Cards waiting are under Needs you."""
    import json
    now = now or datetime.now(timezone.utc)
    rows = conn.execute(text("""
        SELECT payload, executed_at FROM aria_actions
        WHERE business_id = :business_id AND action_type IN ('send_invoice_chase', 'send_outreach')
          AND status = 'done' AND approved_by IS NULL AND executed_at >= :since
        ORDER BY executed_at DESC
    """), {"business_id": str(business_id), "since": now - timedelta(days=days)}).fetchall()
    out = []
    for payload, executed_at in rows:
        p = payload if isinstance(payload, dict) else json.loads(payload or "{}")
        if p.get("automation") == "outreach_autopilot":
            # OUT-11: an outreach email Aria sent under the owner's permission.
            out.append({"kind": "outreach_autopilot", "to": p.get("to"), "subject": p.get("subject"),
                        "campaign_id": p.get("campaign_id"), "invoice_count": 0,
                        "sent_at": _iso(executed_at)})
            continue
        if p.get("automation") != "invoice_chasing":
            continue
        listed = p.get("invoices") or []   # AUTO-3: one email may cover several
        numbers = ", ".join(str(i.get("invoice_number")) for i in listed) if listed \
            else p.get("invoice_number")
        out.append({"kind": "invoice_chasing", "invoice_number": numbers,
                    "invoice_count": len(listed) or 1,
                    "customer_name": p.get("customer_name"), "stage": p.get("chase_stage"),
                    "sent_at": _iso(executed_at)})
    return out
