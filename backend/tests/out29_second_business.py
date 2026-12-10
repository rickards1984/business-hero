"""A second, fully sendable business for OUT-29's isolation tests (Codex
review 3): its own owner, brand, approved audience, inbox, prospect with
evidence, ready campaign with an approved step and a due enrolment. Copied
from business A's seeded rows, so the only difference is the business."""
import json
import uuid
from types import SimpleNamespace

from sqlalchemy import text

from test_outreach_send import A, B, BOX, BRAND, CAMPAIGN, ENROLMENT, FOREIGN, LIA, PROSPECT, STEP, insert, uid

B_OWNER = uid("b-owner")
B_ADDRESS = "b-person@example.invalid"


def _copy(h, table, ident, **changes):
    row = dict(h.s.execute(text(f"SELECT * FROM {table} WHERE id = :i"), {"i": ident}).mappings().one())
    row.update(business_id=B, **changes)
    insert(h.s, table, **row)
    return row["id"]


def seed_b(h, *, switch_by=None):
    """Business B, sendable. `switch_by`: who B's automatic-sending switch
    names as its grantor (None: no switch)."""
    insert(h.s, "businesses", id=B, plan_tier="business", feature_flags="{}", subscription_status="active",
           is_active=True)
    insert(h.s, "business_members", business_id=B, user_id=B_OWNER, role="owner", is_active=True)
    settings = {"outreach_autosend": {"on": True, "granted_by": switch_by, "granted_at": "2026-10-20T09:00:00+00:00"}} \
        if switch_by else {}
    insert(h.s, "business_settings", business_id=B, settings=json.dumps(settings))
    h.s.execute(text("DELETE FROM outreach_campaigns WHERE business_id = :b"), {"b": B})
    h.s.execute(text("DELETE FROM outreach_enrolments WHERE business_id = :b"), {"b": B})
    h.s.execute(text("DELETE FROM outreach_sequence_steps WHERE business_id = :b"), {"b": B})
    brand = _copy(h, "outreach_brands", BRAND, id=uid("b-brand"), default_mailbox_id=FOREIGN)
    for table in ("outreach_settings", "outreach_mailboxes"):
        source = h.s.execute(text(f"SELECT id FROM {table} WHERE business_id = :a"
                                  + (" AND mailbox_id = :m" if table == "outreach_mailboxes" else "")),
                             {"a": A, "m": BOX}).scalar()
        _copy(h, table, source, id=str(uuid.uuid4()), **({"mailbox_id": FOREIGN} if table == "outreach_mailboxes" else {}))
    lia = _copy(h, "outreach_compliance", LIA, id=uid("b-lia"), brand_id=brand, reviewer=B_OWNER)
    key = h.m.suppression_digest(B, "email", B_ADDRESS)
    prospect = _copy(h, "outreach_prospects", PROSPECT, id=uid("b-prospect"), email=B_ADDRESS, email_key=key, lia_id=lia)
    evidence = h.s.execute(text("SELECT id FROM outreach_evidence WHERE prospect_id = :p"), {"p": PROSPECT}).scalar()
    _copy(h, "outreach_evidence", evidence, id=uid("b-evidence"), prospect_id=prospect,
          verification_subject_email_key=key)
    campaign = _copy(h, "outreach_campaigns", CAMPAIGN, id=uid("b-campaign"), brand_id=brand, mailbox_id=FOREIGN)
    _copy(h, "outreach_sequence_steps", STEP, id=uid("b-step"), campaign_id=campaign, approved_by=B_OWNER)
    _copy(h, "outreach_enrolments", ENROLMENT, id=uid("b-enrolment"), campaign_id=campaign, prospect_id=prospect)
    h.s.commit()
    business = SimpleNamespace(id=B, name="Other", timezone="Europe/London", plan_tier="business", feature_flags={},
                               subscription_status="active", is_active=True, trial_ends_at=None)
    return SimpleNamespace(business=business, campaign=campaign, prospect=prospect, brand=brand)
