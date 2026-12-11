"""OUT-15 setup wizard routes. The actor and tenant come from authentication,
never from the body; every write is owner-only in services.outreach_setup.
The public privacy page is the only unauthenticated route, and it shows an
approved notice and nothing else."""
from datetime import datetime
from typing import Literal, Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field
from sqlmodel import Session

import auth
from auth import get_user_business_context
from db import get_session
from services import outreach_allowance as allowance
from services import outreach_billing as billing
from services import outreach_boost as boosting
from services import outreach_launch as launching
from services import outreach_autopilot as autopilot
from services import outreach_hunter as hunter
from services import outreach_research as research
from services import outreach_setup as setup
from rate_limiting import limiter
from services.aria_actions import ActionRefused

router = APIRouter(prefix="/v1/outreach/setup", tags=["Outreach setup"])
public_router = APIRouter(tags=["Public"])


class Body(BaseModel):
    model_config = {"extra": "forbid"}


class BrandProfile(Body):
    """OUT-20: what Aria drafts from."""
    offer: Optional[str] = Field(default=None, max_length=4000)
    audience: Optional[str] = Field(default=None, max_length=4000)
    proof: Optional[str] = Field(default=None, max_length=4000)
    tone: Optional[str] = Field(default=None, max_length=4000)
    ask: Optional[str] = Field(default=None, max_length=4000)
    website: Optional[str] = Field(default=None, max_length=1000)


class Brand(Body):
    name: str = Field(min_length=1, max_length=120)
    sender_identity: str = Field(min_length=1, max_length=200)
    default_mailbox_id: Optional[UUID] = None
    profile: Optional[BrandProfile] = None


class BrandEdit(Body):
    name: Optional[str] = Field(default=None, min_length=1, max_length=120)
    sender_identity: Optional[str] = Field(default=None, min_length=1, max_length=200)
    profile: Optional[BrandProfile] = None


class EmailDraft(Body):
    subject: str = Field(max_length=200)
    body: str = Field(max_length=20000)


class Redraft(Body):
    notes: str = Field(min_length=1, max_length=4000)
    current: list[EmailDraft] = Field(min_length=3, max_length=3)


class Mailbox(Body):
    mailbox_id: UUID
    # Omitted on a recheck, so the owner's chosen limit is kept (review 4).
    daily_cap: Optional[int] = Field(default=None, ge=1, le=20, strict=True)


class Audience(Body):
    brand_id: UUID
    description: str = Field(min_length=1, max_length=2000)
    segments: list[str] = Field(default_factory=list, max_length=20)
    regions: list[str] = Field(default_factory=list, max_length=20)
    # OUT-23 Part B (R3.8): where this audience's contacts may come from.
    sources: list[Literal["public_websites", "hunter.io"]] = Field(default_factory=list, max_length=2)


class AudienceApproval(Body):
    purpose: Optional[str] = Field(default=None, max_length=4000)
    necessity: Optional[str] = Field(default=None, max_length=4000)
    balancing_test: Optional[str] = Field(default=None, max_length=4000)
    safeguards: Optional[str] = Field(default=None, max_length=4000)
    review_due_at: Optional[datetime] = None


class Notice(Body):
    text: str = Field(min_length=1, max_length=20000)


class Campaign(Body):
    name: str = Field(min_length=1, max_length=120)
    brand_id: UUID
    mailbox_id: UUID
    compliance_id: UUID
    daily_cap: int = Field(default=20, ge=1, le=20, strict=True)   # OUT-29 A2


class Replace(Body):
    old_mailbox_id: UUID
    new_mailbox_id: UUID
    reason: str = Field(min_length=1, max_length=300)
    retire_old: bool = False


class Copy(Body):
    mailbox_id: UUID
    name: Optional[str] = Field(default=None, max_length=120)


def _run(fn, session, context, *args, **kwargs):
    business = auth._load_business(session, context["business_id"])
    try:
        return fn(session, business, context["user_id"], *args, **kwargs)
    except ActionRefused as exc:
        session.rollback()
        raise HTTPException(exc.status_code, exc.detail) from None
    except Exception:
        session.rollback()
        raise


def _body(body: Body) -> dict:
    return body.model_dump(mode="json", exclude_none=True)


@router.get("/status")
def get_status(context=Depends(get_user_business_context), session: Session = Depends(get_session)):
    return setup.status(session, auth._load_business(session, context["business_id"]))


@router.post("/begin")
def begin(context=Depends(get_user_business_context), session: Session = Depends(get_session)):
    return _run(setup.begin, session, context)


@router.post("/brands")
def brand(body: Brand, context=Depends(get_user_business_context), session: Session = Depends(get_session)):
    return _run(setup.save_brand, session, context, _body(body))


@router.patch("/brands/{brand_id}")
def edit_brand(brand_id: UUID, body: BrandEdit, context=Depends(get_user_business_context),
               session: Session = Depends(get_session)):
    return _run(setup.update_brand, session, context, str(brand_id), _body(body))


@router.post("/campaigns/{campaign_id}/redraft")
def redraft(campaign_id: UUID, body: Redraft, context=Depends(get_user_business_context),
            session: Session = Depends(get_session)):
    return _run(setup.redraft_emails, session, context, str(campaign_id), _body(body))


@router.post("/mailboxes")
def register(body: Mailbox, context=Depends(get_user_business_context), session: Session = Depends(get_session)):
    return _run(setup.register_mailbox, session, context, _body(body))


@router.post("/mailboxes/{mailbox_id}/check")
def check(mailbox_id: UUID, context=Depends(get_user_business_context), session: Session = Depends(get_session)):
    return _run(setup.check_mailbox_health, session, context, str(mailbox_id))


@router.post("/audience/draft")
def draft_audience(body: Audience, context=Depends(get_user_business_context),
                   session: Session = Depends(get_session)):
    return _run(setup.draft_audience, session, context, _body(body))


@router.post("/audience/{compliance_id}/approve")
def approve_audience(compliance_id: UUID, body: AudienceApproval, context=Depends(get_user_business_context),
                     session: Session = Depends(get_session)):
    return _run(setup.approve_audience, session, context, str(compliance_id), _body(body))


@router.post("/brands/{brand_id}/privacy/draft")
def draft_notice(brand_id: UUID, context=Depends(get_user_business_context), session: Session = Depends(get_session)):
    return _run(setup.draft_privacy_notice, session, context, str(brand_id))


@router.post("/brands/{brand_id}/privacy/approve")
def approve_notice(brand_id: UUID, body: Notice, context=Depends(get_user_business_context),
                   session: Session = Depends(get_session)):
    return _run(setup.approve_privacy_notice, session, context, str(brand_id), _body(body))


@router.post("/campaign")
def campaign(body: Campaign, context=Depends(get_user_business_context), session: Session = Depends(get_session)):
    return _run(setup.create_first_campaign, session, context, _body(body))


@router.post("/finish")
def finish(context=Depends(get_user_business_context), session: Session = Depends(get_session)):
    return _run(setup.finish, session, context)


@router.post("/mailboxes/replace")
def replace(body: Replace, context=Depends(get_user_business_context), session: Session = Depends(get_session)):
    return _run(setup.replace_mailbox, session, context, _body(body))


@router.post("/campaigns/{campaign_id}/copy")
def copy(campaign_id: UUID, body: Copy, context=Depends(get_user_business_context),
         session: Session = Depends(get_session)):
    return _run(setup.copy_campaign_to_mailbox, session, context, str(campaign_id), _body(body))


class ResearchConfig(Body):
    brand_id: UUID                     # OUT-18: research is set per brand
    enabled: Optional[bool] = None
    monthly_cap_pence: Optional[int] = Field(default=None, ge=2000, le=100000, strict=True)


class Lessons(Body):
    brand_id: UUID
    lessons: list[str] = Field(default_factory=list, max_length=30)


@router.get("/research")
def research_status(context=Depends(get_user_business_context), session: Session = Depends(get_session)):
    return research.status(session, auth._load_business(session, context["business_id"]))


@router.post("/research")
def research_configure(body: ResearchConfig, context=Depends(get_user_business_context),
                       session: Session = Depends(get_session)):
    return _run(research.configure, session, context, _body(body))


def _hunter_key(raw: bytes) -> str:
    """The connect body, read by hand: FastAPI's own 422 would echo the
    submitted value, here a secret (Codex OUT-23B code review 1). Every
    refusal is a fixed sentence that repeats nothing."""
    import json
    refuse = HTTPException(422, 'Send the Hunter key as {"key": "..."}')
    if len(raw) > 2000:
        raise refuse
    try:
        body = json.loads(raw or b"null")
    except ValueError:
        raise refuse from None
    if not isinstance(body, dict) or set(body) != {"key"} or not isinstance(body["key"], str):
        raise refuse
    return body["key"]


class HunterBrand(Body):
    brand_id: UUID
    enabled: Optional[bool] = None
    cap_credits: Optional[float] = Field(default=None, gt=0, le=100000)
    clear_cap: Optional[bool] = None
    confirm_notice: Optional[bool] = None


@router.get("/hunter")
def hunter_status(context=Depends(get_user_business_context), session: Session = Depends(get_session)):
    """OUT-23 Part B: the connection, credits and per-brand settings. Never the key."""
    return hunter.status(session, auth._load_business(session, context["business_id"]))


@router.post("/hunter/connect")
@limiter.limit("5/minute")
async def hunter_connect(request: Request, context=Depends(get_user_business_context),
                         session: Session = Depends(get_session)):
    from starlette.concurrency import run_in_threadpool
    key = _hunter_key(await request.body())
    # The service blocks (a Hunter call, the database): never on the event loop.
    return await run_in_threadpool(_run, hunter.connect, session, context, key)


@router.post("/hunter/disconnect")
def hunter_disconnect(context=Depends(get_user_business_context), session: Session = Depends(get_session)):
    return _run(hunter.disconnect, session, context)


@router.post("/hunter/brand")
def hunter_brand(body: HunterBrand, context=Depends(get_user_business_context), session: Session = Depends(get_session)):
    data = _body(body)
    brand_id = data.pop("brand_id")
    if data.pop("clear_cap", False):
        data["cap_credits"] = None
    return _run(hunter.configure_brand, session, context, brand_id, data)


@router.post("/research/lessons")
def research_lessons(body: Lessons, context=Depends(get_user_business_context), session: Session = Depends(get_session)):
    return _run(research.save_lessons, session, context, body.lessons, brand_id=str(body.brand_id))


class LaunchBrand(Body):
    brand_id: UUID


@router.get("/launch")
def launch_checklist(context=Depends(get_user_business_context), session: Session = Depends(get_session)):
    """OUT-20: each brand's launch checklist (read only)."""
    return launching.checklist(session, auth._load_business(session, context["business_id"]))


@router.post("/launch")
def launch_brand(body: LaunchBrand, context=Depends(get_user_business_context), session: Session = Depends(get_session)):
    """OUT-20: switch research on for a fully approved brand (owner only)."""
    return _run(launching.launch, session, context, _body(body))


@router.post("/launch/pause")
def pause_brand(body: LaunchBrand, context=Depends(get_user_business_context), session: Session = Depends(get_session)):
    """OUT-20: switch the brand's research off (owner only)."""
    return _run(launching.pause, session, context, _body(body))


class Budget(Body):
    monthly_pence: int = Field(ge=0, le=10_000_000, strict=True)


@router.get("/budget")
def budget_status(context=Depends(get_user_business_context), session: Session = Depends(get_session)):
    """OUT-19 C: the owner's monthly budget for paid brands and top-ups, and Aria's suggestion."""
    business = auth._load_business(session, context["business_id"])
    auth.assert_feature_access(business, "outreach")
    return allowance.budget_status(session, business)


@router.put("/budget")
def budget_set(body: Budget, context=Depends(get_user_business_context), session: Session = Depends(get_session)):
    business = auth._load_business(session, context["business_id"])
    auth.assert_feature_access(business, "outreach")
    return _run(allowance.set_budget, session, context, _body(body))


class TopUp(Body):
    brand_id: UUID
    amount_pence: int = Field(strict=True)


def _return_url(request: Request) -> str:
    from app.billing.config import get_stripe_config
    base = (get_stripe_config().get("app_base_url") or str(request.base_url)).rstrip("/")
    return f"{base}/app/outreach/settings"     # the research panel (and its billing) lives there


@router.get("/billing")
def billing_status(context=Depends(get_user_business_context), session: Session = Depends(get_session)):
    """OUT-19 F: each brand's billing, and the top-up sizes."""
    business = auth._load_business(session, context["business_id"])
    auth.assert_feature_access(business, "outreach")
    return billing.status(session, business)


@router.post("/brands/{brand_id}/billing")
def billing_add(brand_id: UUID, context=Depends(get_user_business_context), session: Session = Depends(get_session)):
    business = auth._load_business(session, context["business_id"])
    auth.assert_feature_access(business, "outreach")
    return _run(billing.add_paid_brand, session, context, str(brand_id))


@router.delete("/brands/{brand_id}/billing")
def billing_remove(brand_id: UUID, context=Depends(get_user_business_context), session: Session = Depends(get_session)):
    business = auth._load_business(session, context["business_id"])
    auth.assert_feature_access(business, "outreach")
    return _run(billing.remove_paid_brand, session, context, str(brand_id))


@router.post("/topups")
@limiter.limit("10/minute")
def topup(request: Request, body: TopUp, context=Depends(get_user_business_context),
          session: Session = Depends(get_session)):
    business = auth._load_business(session, context["business_id"])
    auth.assert_feature_access(business, "outreach")
    return _run(billing.start_topup, session, context, str(body.brand_id), body.amount_pence,
                return_url=_return_url(request))



@router.get("/inboxes/{mailbox_id}/boost")
def boost_status(mailbox_id: UUID, context=Depends(get_user_business_context), session: Session = Depends(get_session)):
    """OUT-19 G: the inbox's level, whether it may step up now, the measures
    not yet met and the evidence behind them."""
    business = auth._load_business(session, context["business_id"])
    auth.assert_feature_access(business, "outreach")
    return boosting.eligibility(session, str(business.id), str(mailbox_id), setup.now())


@router.post("/inboxes/{mailbox_id}/boost")
@limiter.limit("10/minute")
def boost_inbox(request: Request, mailbox_id: UUID, context=Depends(get_user_business_context),
                session: Session = Depends(get_session)):
    """OUT-19 G: the owner steps a qualifying inbox up one level."""
    business = auth._load_business(session, context["business_id"])
    auth.assert_feature_access(business, "outreach")
    return _run(boosting.boost, session, context, str(mailbox_id))

class Grant(Body):
    version: int = Field(ge=1, strict=True)
    sequence_version: int = Field(ge=1, strict=True)


@router.get("/autopilot")
def autopilot_status(context=Depends(get_user_business_context), session: Session = Depends(get_session)):
    return autopilot.status(session, auth._load_business(session, context["business_id"]))


@router.post("/autopilot/{campaign_id}")
def autopilot_grant(campaign_id: UUID, body: Grant, context=Depends(get_user_business_context),
                    session: Session = Depends(get_session)):
    return _run(autopilot.grant, session, context, str(campaign_id), _body(body))


@router.delete("/autopilot/{campaign_id}")
def autopilot_revoke(campaign_id: UUID, context=Depends(get_user_business_context),
                     session: Session = Depends(get_session)):
    return _run(autopilot.revoke, session, context, str(campaign_id))


# ------------------------------------------------ OUT-29: one switch, warm-up, today ---

@router.get("/autosend")
def autosend_status(context=Depends(get_user_business_context), session: Session = Depends(get_session)):
    """OUT-29 A3: the business-wide automatic-sending switch, and whether Aria
    should ask the owner about it now."""
    business = auth._load_business(session, context["business_id"])
    auth.assert_feature_access(business, "outreach")
    return autopilot.status_business(session, business)


@router.post("/autosend")
@limiter.limit("10/minute")
def autosend_on(request: Request, context=Depends(get_user_business_context), session: Session = Depends(get_session)):
    return _run(autopilot.grant_business, session, context)


@router.delete("/autosend")
def autosend_off(context=Depends(get_user_business_context), session: Session = Depends(get_session)):
    return _run(autopilot.revoke_business, session, context)


@router.post("/autosend/not-now")
def autosend_not_now(context=Depends(get_user_business_context), session: Session = Depends(get_session)):
    return _run(autopilot.dismiss_offer, session, context)


@router.get("/inboxes/{mailbox_id}/warmup")
def warmup_status(mailbox_id: UUID, context=Depends(get_user_business_context), session: Session = Depends(get_session)):
    """OUT-29 A1: the inbox's limit today, what sets it, and its next step."""
    from services import outreach_warmup
    business = auth._load_business(session, context["business_id"])
    auth.assert_feature_access(business, "outreach")
    try:
        return outreach_warmup.status(session, str(business.id), str(mailbox_id), setup.now())
    except ActionRefused as exc:
        session.rollback()
        raise HTTPException(exc.status_code, exc.detail) from None


@router.get("/today")
def outreach_today(context=Depends(get_user_business_context), session: Session = Depends(get_session)):
    """OUT-29 B2: the day's summary for the home page."""
    from services import outreach_dashboard
    business = auth._load_business(session, context["business_id"])
    auth.assert_feature_access(business, "outreach")
    return outreach_dashboard.today(session, business)


@router.get("/today/coming-up/{enrolment_id}")
def outreach_coming_up_detail(enrolment_id: str, context=Depends(get_user_business_context), session: Session = Depends(get_session)):
    """OUT-30 A4/D3: names on tap, for one row of Coming up (same access as /today)."""
    from services import outreach_dashboard
    business = auth._load_business(session, context["business_id"])
    auth.assert_feature_access(business, "outreach")
    try:
        return outreach_dashboard.coming_up_detail(session, business, enrolment_id, setup.now())
    except ActionRefused as exc:
        session.rollback()
        raise HTTPException(exc.status_code, exc.detail) from None


@public_router.get("/p/outreach-privacy/{brand_id}", response_class=HTMLResponse)
@limiter.limit("60/minute")   # public and unauthenticated (Codex OUT-15 review 1)
def public_notice(request: Request, brand_id: str, session: Session = Depends(get_session)):
    body = setup.public_privacy_notice(session, brand_id)
    if not body:
        raise HTTPException(404, "Not found")
    return HTMLResponse(setup.render_public_notice(body), headers={"Cache-Control": "public, max-age=300"})
