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


# ------------------------------------------------ Codex code review 1 ---

def test_an_older_campaign_permission_shows_and_switching_off_ends_it(h):
    """Finding 3: settings never say "Off" while a campaign still sends by itself."""
    from services import outreach_autopilot as autopilot
    from test_outreach_autopilot import versions
    from test_outreach_send import CAMPAIGN
    earned(h)
    autopilot.grant(h.s, h.b, OWNER, CAMPAIGN, versions(h))
    st = autopilot.status_business(h.s, h.b)
    assert st["on"] is False and st["campaign_grants"] == 1 and st["offer"] is False
    autopilot.revoke_business(h.s, h.b, OWNER)
    assert autopilot.status_business(h.s, h.b)["campaign_grants"] == 0


def test_no_cards_when_replies_used_the_inboxs_ceiling(h):
    """Finding 4: the provider's limit (5) is used up by replies: no cold card can send."""
    import json
    from services import outreach_research
    from test_outreach_send import add
    h.s.execute(text("UPDATE outreach_mailboxes SET health_evidence = :e WHERE mailbox_id = :m"),
                {"e": json.dumps({"domain_control": True, "spf": "pass", "dkim": "pass", "dmarc": "pass",
                                  "from_aligned": True, "provider_daily_cap": 5}), "m": BOX})
    add(h.s, "daily_usage", scope_type="mailbox", scope_id=BOX, local_date="2026-10-23", accepted=5, reserved=0, unknown=0)
    h.s.commit()
    recipients(h, 2)
    assert outreach_research._prepare_cards(h.s, h.b, [p for (p,) in h.s.execute(text(
        "SELECT prospect_id FROM outreach_enrolments WHERE business_id = :b AND state = 'active'"), {"b": A})]) == []


def test_left_today_counts_the_brand_limit(h):
    """Finding 5: the brand allows 1 more, the inbox 5: one can go."""
    from services import outreach_dashboard
    h.s.execute(text("UPDATE outreach_settings SET business_daily_cap = 1"))
    h.s.commit()
    assert outreach_dashboard.today(h.s, h.b, NOW)["room_left_today"] == 1


def test_aria_sees_todays_sending(h, monkeypatch):
    """Finding 7 (AGENTS.md North Star rule 3): the same numbers in her tool."""
    from services import outreach_dashboard
    monkeypatch.setattr(outreach_dashboard, "_session_and_business", lambda business_id: (h.s, h.b))
    monkeypatch.setattr(outreach_dashboard, "now", lambda: NOW)
    sent_on_box(h, 2)
    out = outreach_dashboard.aria(A, {"period": "week"})
    expected = outreach_dashboard.today(h.s, h.b, NOW)
    assert out["sending_today"]["inboxes"] == expected["inboxes"]
    assert out["sending_today"]["sent_today"] == 2


def test_left_today_finds_the_real_capacity_across_inboxes_and_brands():
    """Code review 2, finding 11: X->A, Y->A, X->B with five each is 10, not 5."""
    from services.outreach_research import left_today
    campaigns = {"1": {"id": "1", "mailbox_id": "X", "brand_id": "A", "status": "ready"},
                 "2": {"id": "2", "mailbox_id": "Y", "brand_id": "A", "status": "ready"},
                 "3": {"id": "3", "mailbox_id": "X", "brand_id": "B", "status": "ready"},
                 "4": {"id": "4", "mailbox_id": "X", "brand_id": "B", "status": "draft"}}
    room = {"box": {"X": 5, "Y": 5}, "brand": {"A": 5, "B": 5}, "campaign": {"1": 5, "2": 5, "3": 5, "4": 5}}
    assert left_today(room, campaigns) == 10
    room["brand"]["A"] = 1
    assert left_today(room, campaigns) == 6
    room["box"]["X"] = -2
    assert left_today(room, campaigns) == 1


def test_the_warm_up_log_says_when_and_why(h):
    """Code review 2, finding 7: Aria can explain yesterday's step."""
    from services import outreach_dashboard
    from test_out29_warmup import daily_pass, history, inbox
    from datetime import timedelta
    inbox(h, sending_days=10, warmup_stage=10)
    history(h, 30, days=14)
    daily_pass(h, NOW - timedelta(days=1))
    box = next(i for i in outreach_dashboard.today(h.s, h.b, NOW)["inboxes"] if i["mailbox_id"] == BOX)
    assert box["stepped_today"] == [] and len(box["steps"]) == 1
    step = box["steps"][0]
    assert step["to"] == 20 and step["from"] == 10 and step["at"].startswith("2026-10-22") and "cold emails" in step["why"]
