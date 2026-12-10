"""OUT-29 B2 — the day's summary (AMBER): what went, the limits, what waits."""
# ruff: noqa: F811 - pytest fixtures imported from the OUT-6 harness are parameters by design
from sqlalchemy import text

from test_outreach_send import A, BOX, NOW, OWNER, database, h, real_aria_actions  # noqa: F401
from test_out29_autosend import earned, recipients, sent_on_box


def test_today_counts_sends_limits_and_whats_waiting(h):
    from services import outreach_dashboard, outreach_research
    recipients(h, 3)
    sent_on_box(h, 2)
    due = [p for (p,) in h.s.execute(text(
        "SELECT prospect_id FROM outreach_enrolments WHERE business_id = :b AND state = 'active'"), {"b": A})]
    outreach_research._prepare_cards(h.s, h.b, due)
    out = outreach_dashboard.today(h.s, h.b, NOW)
    box = next(i for i in out["inboxes"] if i["mailbox_id"] == BOX)
    assert box["sent_today"] == 2 and box["limit"] == 5 and box["binding"] == "warm-up"
    assert out["waiting_for_you"] == 3 and out["room_left_today"] == 0
    assert out["autosend"]["on"] is False and out["autosend"]["needed"] == 5
    earned(h)
    assert outreach_dashboard.today(h.s, h.b, NOW)["autosend"]["offer"] is True
