"""OUT-10 — Aria-led prospect research (docs/OUT-10-TICKET.md).

The pattern is Mike's local Byron system: plain, predictable code around ONE
creative step. Aria builds a tight brief per business (approved audience,
today's area from a rotation wheel, an exclusion list, lessons from the
business's own results); the model searches the web; then every candidate is
VERIFIED BY CODE before anything is stored:

  * the email appears on the page the model cited (Business Hero fetches it);
  * the domain has a mail server; it is not free webmail;
  * nobody already held, contacted or opted out (email and company domain);
  * an active company at Companies House of a corporate type. PECR lets a
    business email corporate subscribers with an opt-out; sole traders and
    ordinary partnerships are individuals and need consent, so they are kept
    for review and never made eligible (decision A).

Mike's quota: 20 new contacts a business a weekday, at least 10 named
decision-makers — decision-makers first, gatekeepers only fill, never more
than 10. Spend is capped per month (default £20). Nothing here sends.
"""

import ipaddress
import logging
import os
import re
import socket
from datetime import datetime, timedelta, timezone
from typing import Callable, Optional
from urllib.parse import urlparse
from zoneinfo import ZoneInfo

from sqlalchemy import text

from services import outreach_erasure, outreach_send as send
from services import outreach_setup as setup
from services.chase_replies import _address, _parse
from services import ai_costs, ai_router
from services.metering import period_for

logger = logging.getLogger(__name__)
LONDON = ZoneInfo("Europe/London")
KEY = "outreach_research"
# OUT-23: up to 40 a day per brand into the bank; at least half named
# decision-makers, gatekeepers at most half.
DAILY_TARGET, MIN_DECISION_MAKERS, MAX_GATEKEEPERS = 40, 20, 20
MAX_ATTEMPTS = 3
DEFAULT_CAP_PENCE = 2000                 # decision C: £20 a month, editable
MIN_CAP_PENCE, MAX_CAP_PENCE = 2000, 100000   # OUT-18 (Mike): per brand, never below £20
# Every search attempt reserves a realistic amount before it is sent and is
# settled to its real cost after (Mike's option B, 25 Oct 2026). Reserving the
# THEORETICAL maximum of an agentic search (each search can trigger another
# pass over a million-token context) would leave a brand's £20 budget unusable;
# instead an overrun is recorded, the brand stops naturally once its budget is
# used, and only a cost beyond the theoretical maximum (a bug or a price
# change) pauses it. A search that fails keeps its reservation.


def research_model() -> str:
    return ai_router.models("research").get("openai", "gpt-6.1-sol")


def max_search_pence(model: Optional[str] = None) -> int:
    """The theoretical maximum of one search on OpenAI's research model."""
    return ai_router.max_search_pence("openai", model or research_model())


def search_reserve_pence() -> int:
    return ai_router.search_reserve_pence()


def impossible_search_pence() -> int:
    """More than any search could cost; with no provider configured, the
    primary research model's theoretical maximum."""
    return ai_router.impossible_pence() or max_search_pence()


OPT_OUT_UNAVAILABLE = ("Research can't start: opt-out checks aren't configured on Business Hero yet, so no contact "
                       "could be checked. Nothing was searched or charged; support has been told")


def opt_out_checks_ready() -> bool:
    """The opt-out (suppression) key every candidate is checked with (OUT-6)."""
    return len(os.environ.get("OUTREACH_SUPPRESSION_SECRET", "")) >= 32


SEARCH_RESERVE_PENCE = search_reserve_pence()   # the default, for readers and tests
METER = "outreach_research_pence"
PILOT_ENROLMENTS = 5                     # decision E: OUT-8's pilot limit for now


def pilot_enrolments() -> int:
    """Decision E: 5 active contacts per campaign for the first week of the
    restart, then raised to match capacity. OUTREACH_PILOT_ENROLMENTS sets it
    without a deploy; 0 lifts it (the inbox's capacity then decides). Before
    lifting it, index `prepare`'s scan of open cards (OUT-8 ticket, note 2)."""
    raw = os.environ.get("OUTREACH_PILOT_ENROLMENTS", "").strip()
    try:
        value = int(raw) if raw else PILOT_ENROLMENTS
    except ValueError:
        value = PILOT_ENROLMENTS
    return value if value >= 0 else PILOT_ENROLMENTS
EXCLUSION_CAP = 400                      # steers the model; code checks guarantee
NOTICE_WITHIN = timedelta(days=28)       # UK GDPR Article 14: within a month; 28 days fits every month (OUT-13 core)
RETENTION = timedelta(days=365)
EVIDENCE_LIFE = timedelta(days=90)
ROLE_LOCALS = {"info", "hello", "contact", "enquiries", "enquiry", "admin", "office", "reception", "sales",
               "team", "mail", "studio", "bookings", "booking", "support", "accounts", "general", "gym"}
SENIOR = ("director", "owner", "founder", "co-founder", "managing", "md", "ceo", "chief", "manager", "head",
          "partner", "principal", "proprietor", "chair", "president", "lead")
# Corporate bodies only. A limited partnership is not one (Codex OUT-10 review 1).
CORPORATE_TYPES = {"ltd", "plc", "llp", "private-unlimited", "private-limited-guarant-nsc",
                   "private-limited-guarant-nsc-limited-exemption", "private-limited-shares-section-30-exemption",
                   "old-public-company", "royal-charter", "industrial-and-provident-society",
                   "registered-society-non-jurisdictional", "charitable-incorporated-organisation",
                   "scottish-charitable-incorporated-organisation", "uk-establishment"}


def now() -> datetime:
    return send.now()


# ----------------------------------------------------------- settings doc ---

def _doc(session, bid: str) -> dict:
    return setup._settings_doc(session, bid)


def _config(doc: dict) -> dict:
    cfg = dict(doc.get(KEY) or {})
    cfg.setdefault("enabled", False)
    cfg.setdefault("monthly_cap_pence", DEFAULT_CAP_PENCE)
    cfg.setdefault("rotation", {})
    cfg.setdefault("lessons", [])
    return cfg


def _save_config(session, bid: str, cfg: dict) -> None:
    doc = _doc(session, bid)
    doc[KEY] = cfg
    setup._save_settings_doc(session, bid, doc)


def _brand_config(cfg: dict, brand_id) -> dict:
    """One brand's research settings (OUT-18). A business-level setting from
    before OUT-18 is the starting value, never below the £20 minimum."""
    b = dict((cfg.get("brands") or {}).get(str(brand_id)) or {})
    b.setdefault("enabled", bool(cfg.get("enabled", False)))
    b.setdefault("monthly_cap_pence", max(MIN_CAP_PENCE, int(cfg.get("monthly_cap_pence") or DEFAULT_CAP_PENCE)))
    b.setdefault("lessons", list(cfg.get("lessons") or []))
    return b


def _put_brand(cfg: dict, brand_id, values: dict) -> None:
    cfg.setdefault("brands", {})[str(brand_id)] = values


def _brands(session, bid: str) -> list:
    return send.rows(session, "outreach_brands", bid, "ORDER BY created_at, id")


def configure(session, business, user, data: dict) -> dict:
    """Owner-only: one brand's research switch and monthly budget."""
    setup._authority(session, business, user, growth=bool(data.get("enabled", True)))
    bid = str(business.id)
    send.require(data.get("brand_id"), "Choose the brand this research is for", 422)
    brand = send.one(session, "outreach_brands", bid, data["brand_id"])
    _lock(session, bid)   # read-modify-write of the shared config, serialised with research's own saves
    cfg = _config(_doc(session, bid))
    b = _brand_config(cfg, brand["id"])
    if "enabled" in data:
        b["enabled"] = bool(data["enabled"])
        if b["enabled"]:
            b.pop("paused_reason", None)
    if "monthly_cap_pence" in data:
        cap = int(data["monthly_cap_pence"])
        send.require(MIN_CAP_PENCE <= cap <= MAX_CAP_PENCE,
                     "A brand's monthly research budget is £20–£1,000", 422)
        b["monthly_cap_pence"] = cap
    _put_brand(cfg, brand["id"], b)
    _save_config(session, bid, cfg)
    session.commit()
    return {"brand_id": str(brand["id"]), "enabled": b["enabled"], "monthly_cap_pence": b["monthly_cap_pence"]}


def save_lessons(session, business, user, notes: list, *, brand_id) -> dict:
    """Owner-only: Aria's notes for one brand, edited by the owner."""
    setup._authority(session, business, user, growth=False)
    bid = str(business.id)
    brand = send.one(session, "outreach_brands", bid, brand_id)
    cleaned = [str(n).strip()[:300] for n in (notes or []) if str(n).strip()][:30]
    _lock(session, bid)
    cfg = _config(_doc(session, bid))
    b = _brand_config(cfg, brand["id"])
    b["lessons"] = cleaned
    _put_brand(cfg, brand["id"], b)
    _save_config(session, bid, cfg)
    session.commit()
    return {"brand_id": str(brand["id"]), "lessons": cleaned}


def status(session, business) -> dict:
    from services import outreach_allowance, outreach_bank
    bid = str(business.id)
    cfg = _config(_doc(session, bid))
    moment = now()
    brands = []
    for brand in _brands(session, bid):
        b = _brand_config(cfg, brand["id"])
        brands.append({"brand_id": str(brand["id"]), "name": brand["name"], "enabled": b["enabled"],
                       "monthly_cap_pence": b["monthly_cap_pence"], "spent_pence": _spent(session, bid, moment, brand["id"]),
                       "paused_reason": b.get("paused_reason"), "lessons": b["lessons"],
                       # OUT-19 B: how much of the hidden allowance is used, never the figure
                       "allowance_used_percent": outreach_allowance.used_percent(session, bid, brand["id"], moment),
                       "lessons_from_results": lessons(session, business, brand["id"])[:10],
                       "bank": outreach_bank.audiences(session, business, brand["id"], moment)})   # OUT-23 B6
    session.rollback()
    return {"brands": brands, "enabled": any(b["enabled"] for b in brands),
            "daily_target_per_brand": DAILY_TARGET, "min_cap_pence": MIN_CAP_PENCE,
            "last_run": cfg.get("last_run"), "summary": cfg.get("summary")}


# ------------------------------------------------------------ the learning ---

def performance(session, business, brand_id=None) -> list:
    """The business's own outcomes by sector, area and contact type, from
    existing tables only — the "training table". With a brand, only the
    contacts found for that brand's audiences (OUT-18)."""
    bid = str(business.id)
    mine = None
    if brand_id:
        mine = {str(r[0]) for r in session.execute(text(
            "SELECT p.id FROM outreach_prospects p JOIN outreach_compliance c ON c.business_id = p.business_id "
            "AND c.id = p.lia_id WHERE p.business_id = :b AND c.brand_id = :br"), {"b": bid, "br": str(brand_id)})}
    facts = {}
    for pid, kind, value in session.execute(text(
            "SELECT prospect_id, fact_type, fact_value FROM outreach_evidence WHERE business_id = :b "
            "AND fact_type IN ('segment', 'region', 'contact_type')"), {"b": bid}):
        facts.setdefault(str(pid), {})[kind] = value
    sent = {str(r[0]) for r in session.execute(text(
        "SELECT DISTINCT prospect_id FROM outreach_messages WHERE business_id = :b AND direction = 'outbound' "
        "AND state IN ('accepted', 'unknown')"), {"b": bid})}
    replies = {}
    for pid, category in session.execute(text(
            "SELECT prospect_id, category FROM outreach_replies WHERE business_id = :b"), {"b": bid}):
        replies.setdefault(str(pid), []).append(category or "")
    rows = {}
    for pid in sent:
        if mine is not None and pid not in mine:
            continue
        f = facts.get(pid, {})
        key = (f.get("segment") or "unknown", f.get("region") or "unknown", f.get("contact_type") or "unknown")
        row = rows.setdefault(key, {"segment": key[0], "region": key[1], "contact_type": key[2],
                                    "sent": 0, "replied": 0, "positive": 0, "bounced": 0})
        row["sent"] += 1
        cats = replies.get(pid, [])
        row["replied"] += 1 if any(c not in ("bounce", "out_of_office") for c in cats) else 0
        row["positive"] += 1 if any(c in ("interested", "question", "referral") for c in cats) else 0
        row["bounced"] += 1 if "bounce" in cats else 0
    session.rollback()
    return sorted(rows.values(), key=lambda r: (-r["positive"], -r["replied"], -r["sent"]))


def lessons(session, business, brand_id=None) -> list:
    out = []
    for r in performance(session, business, brand_id):
        where = f"{r['segment']} in {r['region']} ({r['contact_type'].replace('_', ' ')})"
        if r["positive"]:
            out.append(f"Do more of: {where} — {r['positive']} of {r['sent']} replied with interest.")
        elif r["sent"] >= 5 and not r["replied"]:
            out.append(f"Avoid: {where} — {r['sent']} contacted, no replies.")
        elif r["bounced"] >= 2:
            out.append(f"Check addresses for: {where} — {r['bounced']} bounced.")
    notes = _brand_config(_config(_doc(session, str(business.id))), brand_id)["lessons"] if brand_id else []
    session.rollback()
    return out[:10] + [f"Owner note: {n}" for n in notes]


# ---------------------------------------------------------------- the plan ---

def _audience(session, bid: str, compliance_id, moment: Optional[datetime] = None) -> tuple:
    """The approved audience, only while its approval is CURRENT."""
    moment = moment or now()
    lia = send.one(session, "outreach_compliance", bid, compliance_id)
    send.require(lia["decision"] == "approved" and lia["reviewer"] and _parse(lia["reviewed_at"])
                 and _parse(lia["reviewed_at"]) <= moment
                 and _parse(lia["review_due_at"]) and moment < _parse(lia["review_due_at"]),
                 "This audience's approval is missing or out of date", 409)
    rules = (_doc(session, bid).get(setup.AUDIENCE_KEY) or {}).get(str(lia["id"])) or {}
    return lia, rules


def _still_allowed(session, bid: str, compliance_id, moment: datetime) -> Optional[str]:
    """Why research may not run or store right now, or None. Read FRESH
    (Codex OUT-10 review 1): an active business with current outreach
    access, setup finished, outreach not paused, research on, and a current
    audience approval."""
    from fastapi import HTTPException
    from auth import assert_feature_access
    business = setup.load_business_row(session, bid)
    if business is None:
        return "Business unavailable"
    business.feature_flags = send.loads(business.feature_flags) or {}
    business.trial_ends_at = _parse(business.trial_ends_at)
    try:
        assert_feature_access(business, "outreach")
    except HTTPException:
        return "Outreach isn't available on this account"
    doc = _doc(session, bid)
    if not (doc.get(setup.SETUP_KEY) or {}).get("finished_at"):
        return "Outreach setup isn't finished"
    settings = send.rows(session, "outreach_settings", bid)
    if not settings or settings[0]["pause_all"]:
        return "Outreach is paused"
    try:
        lia, _ = _audience(session, bid, compliance_id, moment)
    except send.ActionRefused as exc:
        return exc.detail
    if not _brand_config(_config(doc), lia["brand_id"])["enabled"]:
        return "Research is switched off for this brand"
    return None


def _wheel(rules: dict) -> list:
    regions = [r for r in (rules.get("regions") or []) if r] or ["the UK"]
    return regions + [f"areas neighbouring {r}" for r in regions if r != "the UK"]


def _held(session, bid: str) -> tuple:
    rows = session.execute(text("SELECT company, domain, email FROM outreach_prospects WHERE business_id = :b"),
                           {"b": bid}).fetchall()
    domains, companies = set(), set()
    for company, domain, email in rows:
        d = (domain or (_address(email).split("@")[-1] if email else "")).lower()
        if d and d not in setup.FREE_WEBMAIL:
            domains.add(d)
        if company:
            companies.add(str(company).strip())
    return domains, companies


def plan(session, business, compliance_id, *, moment: Optional[datetime] = None, attempt: int = 1,
         wanted: Optional[int] = None, leads: bool = False) -> dict:
    """`wanted`: how many new contacts the brand's inbox has room for today
    (OUT-19 D). The brief asks for some spare, since verification turns some
    away; only `wanted` are kept."""
    bid = str(business.id)
    target = DAILY_TARGET if wanted is None else max(1, min(DAILY_TARGET, wanted * 2, wanted + 5))
    named = max(1, min(MIN_DECISION_MAKERS, (target + 1) // 2))
    lia, rules = _audience(session, bid, compliance_id, moment)
    brand = send.one(session, "outreach_brands", bid, lia["brand_id"])
    cfg = _config(_doc(session, bid))
    wheel = _wheel(rules)
    base = wheel[int(cfg["rotation"].get(str(lia["id"]), 0)) % len(wheel)]
    area = base if attempt == 1 else (f"{base} and the surrounding region" if attempt == 2 else "anywhere in the UK")
    domains, companies = _held(session, bid)
    learned = lessons(session, business, lia["brand_id"])
    excluded = sorted(domains)[:EXCLUSION_CAP]
    brief = f"""RESEARCH — find up to {target} NEW business contacts for {brand['name']} ({getattr(business, 'name', 'this business')}).

Who: {rules.get('description', '')}
Sectors: {', '.join(rules.get('segments') or []) or 'as described'}
Area for this search: {area}

QUALITY BAR (mandatory):
- Real organisations only. The contact email MUST be shown on the organisation's own website; give the exact
  page URL where it appears. NEVER guess, construct or invent an email address.
- Prefer NAMED decision-makers: owner, director, founder, managing director, practice/operations manager,
  head of department. At least {named} should be named decision-makers.
- A role address (info@, hello@, reception@) is acceptable only when the organisation is highly relevant and no
  named decision-maker is findable; mark it contact_type "gatekeeper".
- Limited companies, LLPs and PLCs only (give the Companies House number when you can find it). Skip sole
  traders and partnerships.
- Prefer smaller, independent organisations over national chains.

{LEADS_BRIEF if leads else ""}ALREADY HELD OR CONTACTED — do NOT return these domains:
{chr(10).join(excluded) if excluded else '(none yet)'}

WHAT HAS WORKED FOR THIS BRAND:
{chr(10).join(learned) if learned else '(no results yet)'}

Return ONLY a JSON object: {{"candidates": [{{"company", "company_number", "contact_name", "role",
"contact_email", "contact_type" ("decision_maker" or "gatekeeper"), "source_url", "website", "region", "segment",
"fit_reason" (one sentence)}}]}}"""
    session.rollback()
    return {"area": area, "attempt": attempt, "exclusions": excluded, "lessons": learned, "brief": brief,
            "target": target, "min_decision_makers": named}


# ---------------------------------------------------------------- spending ---

LEADS_BRIEF = """COMPANY LEADS (a contact database is connected):
- ALSO return fitting limited companies where no named decision-maker's email is published. For each, give
  "company", "company_number", "website" (the company's own site) and "source_url" (its contact, about or legal
  page), and leave "contact_email" empty. The named decision-maker is found and verified separately.
- The same quality bar applies to the company. Never guess an email address.

"""


def meter_for(brand_id) -> str:
    """Each brand's own monthly research meter (OUT-18)."""
    return f"{METER}:{brand_id}"


def _spent(session, bid: str, moment: datetime, brand_id) -> int:
    """This month's spend for one brand. Spend on the business-wide meter
    from before OUT-18 counts against every brand (fail closed)."""
    value = session.execute(text("SELECT coalesce(sum(value), 0) FROM usage_meters WHERE business_id = :b "
                                 "AND meter IN (:m, :legacy) AND period = :p"),
                            {"b": bid, "m": meter_for(brand_id), "legacy": METER, "p": period_for(moment)}).scalar()
    return int(float(value or 0))


def _spend(session, bid: str, moment: datetime, pence: int, brand_id) -> None:
    """Add (or, to settle a reservation, subtract) one brand's spend this month."""
    _add_meter(session, bid, meter_for(brand_id), moment, pence)


def _add_meter(session, bid: str, meter: str, moment: datetime, pence: int) -> None:
    if pence == 0:
        return
    params = {"b": bid, "m": meter, "p": period_for(moment), "v": int(pence), "at": moment}
    updated = session.execute(text("UPDATE usage_meters SET value = value + :v, updated_at = :at "
                                   "WHERE business_id = :b AND meter = :m AND period = :p"), params)
    if not updated.rowcount:
        session.execute(text("INSERT INTO usage_meters (business_id, meter, period, value, updated_at) "
                             "VALUES (:b, :m, :p, :v, :at)"), params)


# ------------------------------------------------------------ verification ---

def _contact_type(email: str, name: str, role: str) -> str:
    local = email.split("@")[0].lower()
    if local in ROLE_LOCALS or not name.strip():
        return "gatekeeper"
    words = re.findall(r"[a-z\-]+", role.lower())
    return "decision_maker" if any(w in SENIOR for w in words) else "gatekeeper"


def _name_tokens(value: str) -> set:
    # Companies House officers read "TAYLOR, Sam James"; people read "Sam Taylor".
    return {t for t in re.findall(r"[a-z]+", value.lower()) if len(t) > 1}


def _officer_match(name: str, officers: list) -> bool:
    """A role is verified only when the contact's SURNAME is the officer's
    surname and their first name is among the officer's forenames (Companies
    House writes "SURNAME, Forenames"). Codex OUT-10 reviews 1 and 2."""
    def whole(value: str) -> str:   # a surname compared as a whole, hyphens kept
        return " ".join(re.sub(r"[^a-z\- ]", " ", value.lower()).split())
    words = whole(name).split()
    if len(words) < 2:
        return False
    first, last = words[0], words[-1]
    for officer in officers or []:
        surname_part, _, forename_part = str(officer).partition(",")
        if not forename_part:   # no comma: treat the last word as the surname
            parts = surname_part.split()
            surname_part, forename_part = (parts[-1] if parts else ""), " ".join(parts[:-1])
        if whole(surname_part) == last and first in whole(forename_part).split():
            return True
    return False


EMAIL_RE = re.compile(r"(?<![A-Za-z0-9._%+'-])([A-Za-z0-9._%+'-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+)(?![A-Za-z0-9-])")


# Every character legal in an address's local part (RFC 5322 atext, plus '.').
ATEXT = set("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789!#$%&'*+-/=?^_`{|}~.")
# A quote or backslash before the address means a quoted local part
# ("x@y"@z): the address is part of a different mailbox (review 3).
ATEXT |= {'"', "\\"}


def _address_on(page: str, email: str) -> bool:
    """The COMPLETE address appears: the character before it cannot belong to
    a longer local part, and the domain does not continue after it (Codex
    OUT-10 reviews 1 and 2)."""
    text_, wanted = (page or "").lower(), email.lower()
    start = text_.find(wanted)
    while start != -1:
        end = start + len(wanted)
        before = text_[start - 1] if start else ""
        after = text_[end:end + 2]
        continues = bool(after) and (after[0].isalnum() or after[0] == "-"
                                     or (after[0] == "." and len(after) > 1 and (after[1].isalnum() or after[1] == "-")))
        if before not in ATEXT and not continues:
            return True
        start = text_.find(wanted, start + 1)
    return False


def _host(url: str) -> str:
    try:
        parts = urlparse(url)
        parts.port          # a bad port ("host:abc") raises here, not later in a fetch
        return parts.hostname or ""
    except ValueError:      # e.g. an unclosed "[" or a bad port from the model
        return ""


def _owns(host: str, domain: str) -> bool:
    host = (host or "").lower().rstrip(".")
    return host == domain or host.endswith("." + domain)


def _page(fetch: Callable, url: str) -> tuple:
    """(text, final url) from a fetcher returning text or {"url", "text"}."""
    got = fetch(url) if url else None
    if isinstance(got, dict):
        return got.get("text") or "", got.get("url") or url
    return got or "", url


def _legal_name(value: str) -> str:
    out = re.sub(r"[^a-z0-9 ]", " ", str(value or "").lower().replace("&", " and "))
    out = re.sub(r"\b(limited|ltd|plc|llp|the|company|co)\b", " ", out)
    return " ".join(out.split())


def _text(c: dict, field: str) -> str:
    """A candidate's field as text: the model's JSON may hold anything (OUT-21)."""
    value = c.get(field)
    return value.strip() if isinstance(value, str) else str(value) if isinstance(value, int) else ""


def _verify(session, bid: str, c: dict, held: dict, fetch: Callable, mx: Callable, companies: Callable) -> dict:
    """One candidate -> {"ok": bool, "review": bool, "reason", ...facts}. Never trusts the model."""
    email = _address(_text(c, "contact_email"))
    company = _text(c, "company")[:200]
    if "@" not in email or not company:
        return {"ok": False, "reason": "no usable company or email"}
    domain = email.split("@")[-1]
    if domain in setup.FREE_WEBMAIL:
        return {"ok": False, "reason": "a business email address is needed, not free webmail"}
    key = send.suppression_digest(bid, "email", email)
    if key in held["keys"] or email in held["seen"]:
        return {"ok": False, "reason": "already held"}
    if domain in held["domains"]:
        return {"ok": False, "reason": "company already held or contacted"}
    if _suppressed(session, bid, key, domain):
        return {"ok": False, "reason": "opted out"}
    source = _text(c, "source_url")
    if not _owns(_host(source), domain):
        return {"ok": False, "reason": "the source isn't the company's own website"}
    page, final = _page(fetch, source)
    if not _owns(_host(final), domain):
        return {"ok": False, "reason": "the source isn't the company's own website (redirected away)"}
    if not _address_on(page, email):
        return {"ok": False, "reason": "email not on the cited page"}
    if not mx(domain):
        return {"ok": False, "reason": f"no mail server for {domain}"}
    name, role = _text(c, "contact_name")[:120], _text(c, "role")[:120]
    base = {"email": email, "email_key": key, "domain": domain, "company": company, "name": name, "role": role,
            "contact_type": _contact_type(email, name, role), "source_url": source}
    return _corporate(c, base, page, final, fetch, companies)


def _corporate(c: dict, base: dict, page: str, final: str, fetch: Callable, companies: Callable) -> dict:
    """The corporate checks, shared by web candidates and Hunter leads (OUT-23
    R2.9): an active registered company of a corporate type whose name
    matches, whose own website (the page given, else its home page)
    discloses its registration in visible text, and whose domain fits its
    name or a disclosed trading name. -> ok, review, or a rejection."""
    domain, company, name = base["domain"], base["company"], base.get("name") or ""
    review = {"ok": False, "review": True, **base,
              "reason": "kept for review: couldn't confirm a registered company that matches this website "
                        "(sole traders and partnerships need consent under PECR)"}
    number = _text(c, "company_number").upper()
    record = companies(number) if re.fullmatch(r"[A-Z0-9]{8}", number) else None
    if not record or _legal_name(record.get("name")) != _legal_name(company):
        record = companies(company)   # never trust a model-supplied number for a different name
    if record and str(record.get("status") or "").lower() != "active":
        return {"ok": False, "reason": f"company is not active ({record.get('status') or 'no status'})"}
    if not record or str(record.get("type", "")).lower() not in CORPORATE_TYPES \
            or _legal_name(record.get("name")) != _legal_name(company):
        return review
    # The company's own website must carry a proper legal disclosure binding
    # the REGISTERED NAME to the REGISTERED NUMBER in a registration statement
    # ("registered in England…, company number…"), in its VISIBLE text; and
    # must not describe a sole trader or partnership. Anything less is review
    # (Codex OUT-10 reviews 2 and 3).
    registered_number = str(record.get("number") or "").upper()
    registered_name = _legal_name(record.get("name"))
    def discloses(raw):
        if not re.fullmatch(r"[A-Z0-9]{8}", registered_number) or not registered_name:
            return False
        text_ = _visible_text(raw)
        flat = text_.lower()
        if SOLE_TRADER.search(flat):
            return False
        for m in TRADING_AS.finditer(flat):
            # "Studio 1 Ltd trading as Fitness Club" is the company's own
            # brand; any other "trading as" is someone else trading.
            if not re.search(re.escape(registered_name), _legal_name(flat[max(0, m.start() - 80): m.start()])):
                return False
        short = registered_number.lstrip("0")
        for m in re.finditer(r"(?<![A-Za-z0-9])(" + re.escape(registered_number)
                             + (("|" + re.escape(short)) if short and short.isdigit() else "") + r")(?![A-Za-z0-9])", text_,
                             flags=re.I):
            window = flat[max(0, m.start() - 250): m.end() + 100]
            # Only a credit LEADING UP TO the number makes it a third party's;
            # a designer credit after the company's own disclosure doesn't.
            if CREDIT.search(flat[max(0, m.start() - 150): m.end()]):
                continue
            if REGISTRATION.search(window) and re.search(r"(?<![a-z0-9])" + re.escape(registered_name)
                                                         + r"(?![a-z0-9])", _legal_name(window)):
                return True
        return False
    if not discloses(page):
        home, home_final = _page(fetch, f"https://{urlparse(final).hostname}/")
        if not (_owns(urlparse(home_final).hostname or "", domain) and discloses(home)):
            return review
    def trading_names(raw):
        return [m.group(2).strip() for m in re.finditer(
            r"(trading as|t/a)\s+([A-Za-z0-9][A-Za-z0-9 &'\-]{1,60}?)(?=[.,;:]|\s+(registered|company)\b|$)",
            _visible_text(raw), flags=re.I)]
    trading = trading_names(page)
    if not _domain_fits(domain, record.get("name") or company, trading):
        # The trading name may be disclosed on the home page instead.
        home, home_final = _page(fetch, f"https://{urlparse(final).hostname}/")
        if _owns(urlparse(home_final).hostname or "", domain):
            trading += trading_names(home)
        if not _domain_fits(domain, record.get("name") or company, trading):
            return review
    return {"ok": True, **base, "number": registered_number,
            "role_verified": _officer_match(name, record.get("officers") or []) if name else False,
            "company_type": record.get("type"), "officers": list(record.get("officers") or [])}


# The business describing ITSELF as unincorporated — not ordinary wording such
# as "in partnership with local schools" (Codex OUT-10 review 5).
SOLE_TRADER = re.compile(r"\bsole trader\b|\bself[- ]employed\b"
                         r"|\b(we are|we're|is|are)\s+(a|an)\s+(\w+\s+)?partnership\b"
                         r"|\b(general|ordinary|limited)\s+partnership\b")
TRADING_AS = re.compile(r"\btrading as\b|\bt/a\b")
# A third party's credit (the web designer, host or platform) is about THEM,
# never the site's operator (Codex OUT-10 review 4).
CREDIT = re.compile(r"\b(designed|built|developed|created|hosted|made|maintained|managed|powered|produced)"
                    r"(\s+(and|&)\s+\w+)?\s+by\b|\bsite\s+by\b|\bweb\s*(site\s+)?design(ed)?\s*(by\b|:)"
                    r"|\bdesign(ed)?\s+by\b|\bwebsite\s+by\b|\bhosting\s*(by\b|:)")
GENERIC = {"ltd", "limited", "plc", "llp", "the", "company", "co", "group", "uk", "and", "of", "services"}


def _significant(name: str) -> list:
    return [t for t in re.findall(r"[a-z0-9]+", str(name or "").lower()) if t not in GENERIC]


def _domain_fits(domain: str, company: str, trading_names: list) -> bool:
    """Mike's sanity check (24 Oct 2026): the email's domain must fit the
    company's name or a trading name it discloses, e.g. studio1.example for
    Studio 1 Ltd. A personal domain that fits neither goes to review."""
    labels = [l for l in domain.lower().split(".") if l not in ("www", "mail")]
    label = re.sub(r"[^a-z0-9]", "", labels[0] if labels else "")
    if not label:
        return False
    for name in [company, *trading_names]:
        words = _significant(name)
        if not words:
            continue
        joined = "".join(words)
        if joined and joined in label:
            return True
        if len(words) >= 2 and "".join(words[:2]) in label:
            return True
        if any(len(w) >= 5 and w in label for w in words):
            return True
        initials = "".join(w[0] for w in words)
        if len(words) >= 2 and label.startswith(initials) and len(initials) >= 2:
            return True
    return False
REGISTRATION = re.compile(r"registered in (england|wales|scotland|northern ireland)|company (registration )?(number|no\b)"
                          r"|registration (number|no\b)|registered (number|no\b)|registered office|companies house")


def _visible_text(raw: str) -> str:
    """What a visitor reads: scripts, styles and markup (attributes such as
    image file names) removed, entities decoded."""
    import html as _html
    out = re.sub(r"(?is)<(script|style|noscript)[^>]*>.*?</\1>", " ", raw or "")
    out = re.sub(r"(?s)<[^>]+>", " ", out)
    return " ".join(_html.unescape(out).split())


def _suppressed(session, bid: str, key: str, domain: str) -> bool:
    return bool(send.rows(session, "outreach_suppressions", bid,
                          "AND ((key_type = 'email' AND key_digest = :e) OR (key_type = 'domain' AND key_digest = :d))",
                          {"e": key, "d": send.suppression_digest(bid, "domain", domain)}))


def _today_counts(session, bid: str, moment: datetime, brand_id) -> dict:
    """Contacts research kept this UK day for one brand (eligible or held for
    review: both are personal data collected), by type —
    shared by every audience of that brand (OUT-18: 20 a day per brand), read
    from the database (Codex OUT-10 review 1)."""
    local = moment.astimezone(LONDON)
    start = local.replace(hour=0, minute=0, second=0, microsecond=0).astimezone(LONDON).isoformat()
    counts = {"decision_maker": 0, "gatekeeper": 0}
    for (kind,) in session.execute(text(
            "SELECT e.fact_value FROM outreach_prospects p JOIN outreach_evidence e "
            "ON e.business_id = p.business_id AND e.prospect_id = p.id AND e.fact_type = 'contact_type' "
            "JOIN outreach_compliance c ON c.business_id = p.business_id AND c.id = p.lia_id "
            "WHERE p.business_id = :b AND c.brand_id = :br AND p.eligibility IN ('eligible', 'review') "
            "AND p.captured_at >= :start"),
            {"b": bid, "br": str(brand_id), "start": _parse(start)}):
        if kind in counts:
            counts[kind] += 1
    return counts


def _bank_room(session, bid: str, brand_id, audience_hash, moment: datetime) -> dict:
    """OUT-23: today's research room for one audience: the bank's room, never
    above what is left of the brand's 40 today; and why there is none."""
    from services import outreach_bank
    b = outreach_bank.bank(session, bid, brand_id, audience_hash, moment)
    found = _today_counts(session, bid, moment, brand_id)
    today = max(0, DAILY_TARGET - found["decision_maker"] - found["gatekeeper"])
    why = None
    if b["daily_capacity"] <= 0:
        why = "No search: this audience has no ready campaign on a healthy inbox to email new contacts"
    elif b["room"] <= 0:
        why = f"No search today: the prospect bank is full ({b['drainable']} of about {b['target']})"
    elif today <= 0:
        why = "No search: today's 40 new contacts for this brand are already found"
    return {"room": min(b["room"], today) if not why else 0, "bank": b["room"], "why": why, "bank_detail": b}


def _unqualified(session, bid: str, homes: list, prospect_id: str) -> Optional[str]:
    """None if the stored contact qualifies for one of its audience's ready
    campaigns; otherwise the reason (outreach_manage.qualified's own)."""
    from services import outreach_manage
    if not homes:
        return "no ready campaign for this audience"
    p = send.one(session, "outreach_prospects", bid, prospect_id, True)
    reason = "not eligible"
    for c in homes:
        try:
            outreach_manage.qualified(session, bid, c, p)
            return None
        except send.ActionRefused as exc:
            reason = str(exc.detail)
    return reason


def _unstore(session, bid: str, prospect_id: str) -> None:
    """Undo _store in the same transaction (nothing was committed)."""
    session.execute(text("DELETE FROM outreach_evidence WHERE business_id = :b AND prospect_id = :p"),
                    {"b": bid, "p": prospect_id})
    session.execute(text("DELETE FROM outreach_prospects WHERE business_id = :b AND id = :p"), {"b": bid, "p": prospect_id})


RECENTLY_ERASED = "erased in the past 90 days"   # OUT-13 core: Mike, 10 Nov 2026

SEARCH_KEY = "outreach_research_search"     # one paid search per business at a time
SEARCH_CLAIM = timedelta(minutes=15)


def _claim_search(session, bid: str, mine: Optional[str] = None) -> Optional[str]:
    """Under the business lock: another run's search in progress means this
    one waits, so two runs never pay for the same places (Codex OUT-19 D
    review 1). Taken, and renewed by its owner before each paid search and
    before storing, on the real clock (never a run's fixed moment), and lost
    only if its owner went quiet for 15 minutes (Codex OUT-19 D review 2)."""
    import uuid as _uuid
    moment = now()
    doc = _doc(session, bid)
    held = doc.get(SEARCH_KEY) or {}
    until = _parse(held.get("until"))
    if mine is not None:
        if held.get("token") != mine:
            return None              # lost: another run took it (and may have finished); never taken back
    elif until and moment < until and held.get("token"):
        return None
    token = mine or _uuid.uuid4().hex
    doc[SEARCH_KEY] = {"token": token, "until": (moment + SEARCH_CLAIM).isoformat()}
    setup._save_settings_doc(session, bid, doc)
    return token


def _release_search(session, bid: str, token: Optional[str]) -> None:
    """Under the business lock, in the caller's transaction."""
    if not token:
        return
    doc = _doc(session, bid)
    if (doc.get(SEARCH_KEY) or {}).get("token") == token:
        doc.pop(SEARCH_KEY, None)
        setup._save_settings_doc(session, bid, doc)


def _lock(session, bid: str) -> None:
    """The shared business lock (OUT-6's order) for the store step."""
    if not send.pg(session):
        session.execute(text("UPDATE business_settings SET business_id = business_id WHERE business_id = :b"), {"b": bid})
    send.lock_business(session, bid)


def _store(session, bid: str, lia_id: str, c: dict, v: dict, moment: datetime, *, review: bool = False) -> str:
    """OUT-23 Part B: `v["acquisition"]` is "web" (default) or "hunter". Every
    contact gets ONE acquisition row, never changed afterwards (R3.7): where
    the address was found published. A Hunter contact's verification carries
    Hunter's own date, never `moment` (R2.2, R3.6)."""
    acquisition = v.get("acquisition") or "web"
    published = v["source_url"]                            # the page publishing the address
    company_page = v.get("company_url") or published       # where the company facts were read
    verified_at = v.get("verified_at") or moment
    ident = send.insert(
        session, "outreach_prospects", bid, company=v["company"], name=v["name"] or None, role=v["role"] or None,
        domain=v["domain"], number=v.get("number"), email=v["email"], email_key=v["email_key"],
        subscriber_type="unknown" if review else "corporate", eligibility="review" if review else "eligible",
        lawful_basis=None if review else "legitimate_interests", lia_id=lia_id, stage="new" if review else "ready",
        confidence=None if review else (85 if v.get("role_verified") else 65),
        why_now=str(c.get("fit_reason") or "")[:500] or None, evidence_checked_at=moment, captured_at=moment,
        notice_due_at=moment + NOTICE_WITHIN, retention_due_at=moment + RETENTION)
    common = dict(prospect_id=ident, source_type="web", operation="research", fetched_at=moment,
                  expires_at=moment + EVIDENCE_LIFE, flags=[], adapter_version="out10-v1")
    found = dict(common, source_type=acquisition, adapter_version="out23b-v1" if acquisition == "hunter" else "out10-v1")
    send.insert(session, "outreach_evidence", bid,
                **{**found, "operation": "verify", "expires_at": (moment if review else verified_at) + EVIDENCE_LIFE},
                source_url=published, fact_type="email_verification", fact_value=v["email"],
                verification_status=None if review else "valid",
                verification_subject_email_key=None if review else v["email_key"],
                verified_at=None if review else verified_at)
    send.insert(session, "outreach_evidence", bid, **found, source_url=published,
                fact_type="acquisition", fact_value=acquisition)
    facts = {"contact_type": v["contact_type"], "segment": str(c.get("segment") or "")[:80] or "unknown",
             "region": str(c.get("region") or "")[:80] or "unknown", "source": acquisition}
    if not review:
        facts.update(role_verified="true" if v.get("role_verified") else "false",
                     companies_house=f"{v.get('number')}|{v.get('company_type')}|active")
    for kind, value in facts.items():
        send.insert(session, "outreach_evidence", bid, **common, source_url=company_page,
                    fact_type=kind, fact_value=value)
    return ident


# -------------------------------------------------------------- enrolment ---

# --------------------------------------------------------- Hunter (OUT-23 B) ---

def latest_approved(session, bid: str, brand_id, audience_hash) -> Optional[str]:
    """R4.2: the authoritative version of an audience: its approved row with
    the highest version."""
    row = session.execute(text(
        "SELECT id FROM outreach_compliance WHERE business_id = :b AND brand_id = :br AND audience_hash = :h "
        "AND decision = 'approved' ORDER BY version DESC LIMIT 1"),
        {"b": bid, "br": str(brand_id), "h": str(audience_hash)}).first()
    return str(row[0]) if row else None


def _hunter_refused(session, bid: str, compliance_id, generation: Optional[int]) -> Optional[str]:
    """Why Hunter may not be used for this audience right now, or None.
    Fresh time throughout (design review 4's note). Never rolls back, so it
    may run under the locks."""
    from services import outreach_hunter
    moment = now()
    try:
        lia, _ = _audience(session, bid, compliance_id, moment)
    except send.ActionRefused as exc:
        return exc.detail
    if latest_approved(session, bid, lia["brand_id"], lia["audience_hash"]) != str(lia["id"]):
        return "A newer approval of this audience is in force"
    if outreach_hunter.SOURCE_TAG not in (send.loads(lia["sources"]) or []):
        return "This audience's approval doesn't include Hunter.io as a source"
    if not outreach_hunter.brand_config(session, bid, lia["brand_id"])["enabled"]:
        return "Hunter is switched off for this brand"
    if not outreach_hunter.notice_current(session, bid, lia["brand_id"]):
        return outreach_hunter.NOTICE_CHANGED
    r = outreach_hunter._row(session, bid)
    if not r or r["status"] != "connected" or (generation is not None and int(r["generation"]) != generation):
        return "Hunter isn't connected"
    return None


def _lead_domain(c: dict) -> str:
    for field in ("website", "source_url"):
        host = _host(_text(c, field)).lower().rstrip(".")
        if host.startswith("www."):
            host = host[4:]
        if host and "." in host:
            return host
    email = _address(_text(c, "contact_email"))
    return email.split("@")[-1] if "@" in email else ""


def _is_lead(c: dict) -> bool:
    """A company Aria found without a usable named contact: no email, or a
    role address (Hunter may find the decision-maker)."""
    email = _address(_text(c, "contact_email"))
    return "@" not in email or _text(c, "contact_type") == "gatekeeper"


def _bounded(fn: Callable, budget) -> Callable:
    """R3.5: nothing that reaches the network starts without time left; the
    real page fetch also gets the deadline itself."""
    def run(*args, **kwargs):
        if not budget.ok():
            return None
        if fn is fetch_page:
            return fn(*args, deadline=budget.end, clock=budget.clock, **kwargs)
        if fn is companies_house:
            return fn(*args, end=budget.end, clock=budget.clock, **kwargs)
        if fn is has_mail_server:
            return fn(*args, lifetime=min(5.0, budget.left()), **kwargs)
        return fn(*args, **kwargs)
    return run


def _enrich(session, business, lia, leads: list, held: dict, out: dict, *, compliance_id, claim, pending: Callable,
            pending_gatekeepers: Callable, fetch: Callable, mx: Callable, companies: Callable, transport: Callable,
            sleep: Callable, conn, budget) -> list:
    """OUT-23 Part B: for each lead, the free checks (R2.3) and the corporate
    checks (R2.9) before any credit, then Hunter. -> [(c, v)] ready to store,
    v marked acquisition "hunter"."""
    from services import outreach_hunter
    bid, brand_id = str(business.id), str(lia["brand_id"])
    # One budget, one set of tried domains and one search allowance for the
    # WHOLE run, across its attempts (Codex code review 1).
    if budget.searches is None:
        budget.searches = 2 * max(1, _bank_room(session, bid, brand_id, lia["audience_hash"], now())["room"])
        session.rollback()
    fetch, mx, companies = _bounded(fetch, budget), _bounded(mx, budget), _bounded(companies, budget)
    found, tried = [], budget.tried

    def reject(c, reason):
        out["rejected"].append({"company": _text(c, "company")[:200], "reason": reason})

    def gate(locked_session):
        # Under the business lock, before every billable call (R2.4).
        if _claim_search(locked_session, bid, claim) != claim:
            return "Another search for this business took over"
        why = _still_allowed(locked_session, bid, compliance_id, now()) \
            or _hunter_refused(locked_session, bid, compliance_id, conn.generation)
        if why:
            return why
        if _bank_room(locked_session, bid, brand_id, lia["audience_hash"], now())["room"] - pending() - len(found) <= 0:
            return "today's places are found"
        return None

    def allowed(email, kind):
        if kind == "gatekeeper":
            today = _today_counts(session, bid, now(), brand_id)["gatekeeper"]
            session.rollback()
            if today + pending_gatekeepers() + sum(1 for _, v in found if v["contact_type"] == "gatekeeper") \
                    >= MAX_GATEKEEPERS:
                return False
        key = send.suppression_digest(bid, "email", email)
        domain = email.split("@")[-1]
        ok = not (key in held["keys"] or email in held["seen"] or _suppressed(session, bid, key, domain)
                  or outreach_erasure.recently_erased(session, bid, email, domain, now()))
        session.rollback()
        return ok

    def fetch_text(uri):
        page, final = _page(fetch, uri)
        return (page, final) if page else None

    for c in leads:
        if not budget.ok():
            break
        company = _text(c, "company")[:200]
        domain = _lead_domain(c)
        if not company or not domain or domain in tried:
            continue
        tried.add(domain)
        if domain in setup.FREE_WEBMAIL:
            reject(c, "a business website is needed, not free webmail")
            continue
        if domain in held["domains"]:
            reject(c, "company already held or contacted")
            continue
        domain_held = bool(send.rows(session, "outreach_suppressions", bid, "AND key_type = 'domain' AND key_digest = :d",
                                     {"d": send.suppression_digest(bid, "domain", domain)})) \
            or outreach_erasure.recently_erased(session, bid, None, domain, now())
        session.rollback()
        if domain_held:
            reject(c, "opted out or erased recently")
            continue
        if not mx(domain):
            reject(c, f"no mail server for {domain}")
            continue
        cited = _text(c, "source_url")
        page_url = cited if _owns(_host(cited), domain) else f"https://{domain}/"
        page, final = _page(fetch, page_url)
        if not page or not _owns(_host(final), domain):
            reject(c, "the company's own website couldn't be checked")
            continue
        base = {"email": "", "email_key": "", "domain": domain, "company": company, "name": "", "role": "",
                "contact_type": "decision_maker", "source_url": final}
        corp = _corporate(c, base, page, final, fetch, companies)
        session.rollback()
        if not corp.get("ok"):
            reject(c, "not confirmed as a registered company, so Hunter wasn't used"
                   if corp.get("review") else corp.get("reason") or "not a registered company")
            continue
        person, err = outreach_hunter.find_person(
            session, bid, brand_id, conn, domain, gate=gate, transport=transport, budget=budget,
            fetch_text=fetch_text, address_on=_address_on, allowed=allowed, contact_type=_contact_type, sleep=sleep)
        if err:
            reject(c, err[0])
            if err[1]:
                out["hunter_stopped"] = err[0]
                break
            continue
        email = person["email"]
        held["seen"].add(email)
        held["domains"].add(domain)
        found.append((c, {**corp, "ok": True, "email": email, "email_key": send.suppression_digest(bid, "email", email),
                          "name": person["name"], "role": person["role"],
                          "contact_type": _contact_type(email, person["name"], person["role"]),
                          "source_url": person["source_url"], "company_url": final, "acquisition": "hunter",
                          "verified_at": datetime.combine(person["verified_on"], datetime.min.time(), tzinfo=timezone.utc),
                          "role_verified": _officer_match(person["name"], corp.get("officers") or []) if person["name"] else False,
                          "generation": conn.generation}))
    return found


# ------------------------------------------------------------------ the run ---

def _pause_impossible(session, bid: str, brand_id: str, cost, impossible: int, out: dict) -> None:
    """More than any search could cost — a bug or a price change — on either
    settlement path: the full cost is kept and the brand pauses until the owner
    looks. Runs under the settlement's business lock and commits."""
    cfg = _config(_doc(session, bid))
    paused = _brand_config(cfg, brand_id)
    paused["enabled"] = False
    paused["paused_reason"] = f"A search cost {cost}p, more than any search should ({impossible}p)"
    _put_brand(cfg, brand_id, paused)
    _save_config(session, bid, cfg)
    session.commit()
    out["stopped"] = ("Research paused for this brand: a search cost more than any search should. "
                      "Check the prices and the budget, then switch it back on")


def run(session, business, compliance_id, *, search: Optional[Callable] = None, fetch: Optional[Callable] = None,
        mx: Optional[Callable] = None, companies: Optional[Callable] = None,
        moment: Optional[datetime] = None, hunter: Optional[Callable] = None, sleep: Optional[Callable] = None) -> dict:
    """See _run. Whatever fails, a search claim this run holds is given back
    (Codex OUT-19 D review 2)."""
    holder = {"claim": None}
    try:
        return _run(session, business, compliance_id, holder, search=search, fetch=fetch, mx=mx,
                    companies=companies, moment=moment, hunter=hunter, sleep=sleep)
    except BaseException:
        session.rollback()
        if holder["claim"]:
            try:
                _lock(session, str(business.id))
                _release_search(session, str(business.id), holder["claim"])
                session.commit()
            except Exception:
                session.rollback()
        raise


def _run(session, business, compliance_id, holder: dict, *, search: Optional[Callable] = None,
         fetch: Optional[Callable] = None, mx: Optional[Callable] = None, companies: Optional[Callable] = None,
         moment: Optional[datetime] = None, hunter: Optional[Callable] = None, sleep: Optional[Callable] = None) -> dict:
    """One research run for one approved audience. Commits its own work.

    Authority is re-read fresh before any spend and again, under the shared
    business lock, before anything is stored. Spend is reserved before each
    search. The day's quota is shared across audiences."""
    moment = moment or now()
    bid = str(business.id)
    out = {"accepted": [], "decision_makers": 0, "gatekeepers": 0, "rejected": [], "attempts": 0,
           "spend_pence": 0, "stopped": None, "enrolled": [], "cards": []}
    if companies is None:
        if not os.environ.get("COMPANIES_HOUSE_API_KEY"):
            out["stopped"] = "Companies House key not configured: no contact can be confirmed as a company"
            return out
        companies = companies_house
    if not opt_out_checks_ready():
        # Every candidate is checked against the opt-out list, which needs this
        # key: without it, a paid search could only be thrown away (OUT-21).
        out["stopped"] = OPT_OUT_UNAVAILABLE
        return out
    search, fetch, mx = search or web_search, fetch or fetch_page, mx or has_mail_server
    why = _still_allowed(session, bid, compliance_id, moment)
    session.rollback()
    if why:
        out["stopped"] = why
        return out
    lia, rules = _audience(session, bid, compliance_id, moment)
    brand_id = str(lia["brand_id"])
    from services import outreach_billing
    if not outreach_billing.brand_live(session, bid, brand_id, moment):   # OUT-19 F
        session.rollback()
        out["stopped"] = "This brand is waiting for payment: research starts once it's paid for."
        return out
    session.rollback()
    # OUT-23 Part B: Hunter, when this audience may use it (R2.8, R3.8, R4.2).
    from services import outreach_hunter
    import time as _time
    transport, sleep = hunter or outreach_hunter._http, sleep or _time.sleep
    conn = None
    try:
        if _hunter_refused(session, bid, compliance_id, None) is None:
            conn = outreach_hunter.connection(session, bid)
            session.rollback()
            if conn is not None:
                outreach_hunter.refresh_account(session, bid, conn.generation, transport, conn.key)
                conn = outreach_hunter.connection(session, bid)
    except Exception as exc:          # e.g. migration 042 not yet run: web research carries on
        logger.error("Research for business %s: Hunter unavailable: %s", bid, type(exc).__name__)
        conn = None
    session.rollback()
    out["via_hunter"] = 0
    hunter_budget = outreach_hunter.Budget() if conn is not None else None
    found_new = False
    claim = None
    for attempt in range(1, MAX_ATTEMPTS + 1):
        # Reserve the search's maximum cost first, against the CURRENT budget
        # (re-read every time: lowering it mid-run takes effect at once). The
        # check and the reservation are one step under the business lock, so
        # two runs or an owner's change can never both pass on one balance
        # (Codex OUT-18 review 1).
        _lock(session, bid)
        why = _still_allowed(session, bid, compliance_id, moment)
        if why:
            session.rollback()
            out["stopped"] = why
            break
        # OUT-23: is there room in this audience's bank, and in today's 40?
        # Checked under the same lock as the spend reservation.
        room = _bank_room(session, bid, brand_id, lia["audience_hash"], moment)
        if room["room"] <= 0:
            session.rollback()
            if attempt == 1:
                out["stopped"] = room["why"]
            break
        claim = _claim_search(session, bid, claim)
        holder["claim"] = claim
        if claim is None:
            session.rollback()
            out["stopped"] = "Another search for this business is running; research carries on in a few minutes"
            break
        if not ai_costs.allowed(session, moment=moment, purpose="research"):
            session.rollback()
            out["stopped"] = "Research is paused: the platform's AI spending limit for the month is reached"
            break
        model = research_model()
        try:
            # Enough for every provider the search might fail over to (OUT-19 H);
            # with none configured, the primary model's maximum.
            reserve = ai_router.reserve_pence() if search is web_search else search_reserve_pence()
            impossible = impossible_search_pence()
        except ai_costs.Unpriced:
            session.rollback()
            out["stopped"] = f"Research is paused: no price is set for the research model {model}"
            break
        if not reserve:
            # No provider is configured: nothing can be called, so nothing is
            # reserved or spent (Codex OUT-19 H review 1).
            session.rollback()
            out["stopped"] = "Research is paused: no AI provider is available"
            break
        # OUT-19 B: the brand's AI allowance (a quarter of what it pays) is the
        # hard ceiling, across all its AI spend; the owner's budget below can
        # only lower it.
        from services import outreach_allowance
        if not outreach_allowance.may_research(session, bid, brand_id, moment, reserve):
            out["stopped"] = outreach_allowance.ALLOWANCE_USED
            session.rollback()
            break
        b = _brand_config(_config(_doc(session, bid)), brand_id)
        if not b["enabled"] or _spent(session, bid, moment, brand_id) + reserve > int(b["monthly_cap_pence"]):
            out["stopped"] = "This brand's research budget for the month is reached; research resumes next month"
            session.rollback()
            break
        _spend(session, bid, moment, reserve, brand_id)
        session.commit()
        brief = plan(session, business, compliance_id, moment=moment, attempt=attempt, wanted=room["room"],
                     leads=conn is not None)["brief"]
        out["attempts"] = attempt
        try:
            result = search(brief) or {}
        except Exception as exc:
            # Billable work may have happened: the reservation stays counted,
            # and nothing is retried. An outage never skips an area. Each
            # attempt that reached a provider is recorded at its maximum as an
            # ESTIMATED charge, so the platform limit sees it too (Codex
            # OUT-19 review 1); a search that failed in an unknown way records
            # the reserve; one that found no provider at all records nothing.
            _lock(session, bid)
            attempts = getattr(exc, "calls", None)
            if attempts:
                # Settle against the attempts actually made; release the rest.
                charged = sum(c["pence"] for c in attempts)
                for c in attempts:
                    usage = c.get("usage") or {}
                    ai_costs.record(session, bid, purpose="research", brand_id=brand_id, moment=moment,
                                    pence=c["pence"], estimated=bool(c.get("estimated")), provider=c["provider"],
                                    model=c["model"], input_tokens=int(usage.get("input_tokens") or 0),
                                    output_tokens=int(usage.get("output_tokens") or 0),
                                    tool_calls=int(usage.get("tool_calls") or 0))
            elif isinstance(exc, ai_router.AllProvidersFailed):
                charged = 0          # no provider was reached: nothing was billed
            else:
                charged = reserve    # an unknown failure: keep the whole reserve, as an estimate
                ai_costs.record(session, bid, purpose="research", brand_id=brand_id, moment=moment, pence=reserve,
                                estimated=True, provider="openai", model=model)
            _spend(session, bid, moment, charged - reserve, brand_id)
            out["spend_pence"] += charged
            if charged > impossible:
                _pause_impossible(session, bid, brand_id, charged, impossible, out)   # commits
                break
            session.commit()
            out["stopped"] = "Research was unavailable"
            break
        cost = max(0, int(result.get("cost_pence") or 0))
        # Settle under the business lock, held through any pause and the
        # commit: every meter write takes the business lock first, so the
        # lock order is the same everywhere (Codex OUT-18 review 2).
        _lock(session, bid)
        _spend(session, bid, moment, cost - reserve, brand_id)   # settle the reservation
        # Every attempt the search made (OUT-19 H: a failed-over search has
        # more than one), each against its own provider and model.
        attempts = result.get("calls") or [{"provider": result.get("provider") or "openai",
                                            "model": result.get("model") or model, "pence": cost,
                                            "estimated": bool(result.get("estimated")), "usage": result.get("usage") or {}}]
        for c in attempts:
            usage = c.get("usage") or {}
            ai_costs.record(session, bid, purpose="research", brand_id=brand_id, moment=moment, pence=c["pence"],
                            provider=str(c["provider"]), model=str(c["model"]), estimated=bool(c.get("estimated")),
                            input_tokens=int(usage.get("input_tokens") or 0),
                            output_tokens=int(usage.get("output_tokens") or 0),
                            tool_calls=int(usage.get("tool_calls") or 0))
        out["spend_pence"] += cost
        if cost > impossible:
            _pause_impossible(session, bid, brand_id, cost, impossible, out)   # commits
            break
        if cost > reserve:
            # Option B: an overrun is recorded (above) and the brand stops
            # naturally at its next reservation once its budget is used.
            logger.warning("Research search for business %s cost %sp, over its %sp reserve", bid, cost, reserve)
        session.commit()
        domains, _ = _held(session, bid)
        keys = {r[0] for r in session.execute(text(
            "SELECT email_key FROM outreach_prospects WHERE business_id = :b AND email_key IS NOT NULL"), {"b": bid})}
        held = {"domains": domains, "keys": keys, "seen": set()}
        session.rollback()
        verified, reviews, leads = [], [], []
        for c in [c for c in (result.get("candidates") or []) if isinstance(c, dict)]:
            if conn is not None and _is_lead(c):
                leads.append(c)          # Hunter may find the named decision-maker (OUT-23 B)
                if "@" not in _address(_text(c, "contact_email")):
                    continue             # no published address: Hunter only
            v = _verify(session, bid, c, held, fetch, mx, companies)   # no lock held: network
            if v.get("email") and outreach_erasure.recently_erased(session, bid, v.get("email"), v.get("domain"), moment):
                # OUT-13 core: erased in the past 90 days; not collected again yet.
                v = dict(v, ok=False, review=False, reason=RECENTLY_ERASED)
            session.rollback()
            held["seen"].add(v.get("email") or "")
            if v.get("review"):
                reviews.append((c, v))
            if not v["ok"]:
                out["rejected"].append({"company": str(c.get("company") or "")[:200], "reason": v["reason"]})
                continue
            verified.append((c, v))
        if conn is not None and leads:
            verified.extend(_enrich(
                session, business, lia, leads, held, out, compliance_id=compliance_id, claim=claim,
                pending=lambda: len(verified),
                pending_gatekeepers=lambda: sum(1 for _, v in verified if v["contact_type"] == "gatekeeper"),
                fetch=fetch, mx=mx, companies=companies, transport=transport, sleep=sleep, conn=conn,
                budget=hunter_budget))
        # Store under the business lock, re-checking everything that can change.
        _lock(session, bid)
        why = _still_allowed(session, bid, compliance_id, moment)
        if why:
            session.rollback()
            out["stopped"] = why
            break
        if _claim_search(session, bid, claim) != claim:
            session.rollback()
            out["stopped"] = "Another search for this business took over; research carries on in a few minutes"
            break
        counts = _today_counts(session, bid, moment, brand_id)
        # Re-read under the lock: another run may have filled the bank meanwhile.
        # Research only banks (OUT-23 B3): the drain alone enrols.
        left = _bank_room(session, bid, brand_id, lia["audience_hash"], moment)["bank"]
        homes = [c for c in send.rows(session, "outreach_campaigns", bid, "AND status IN ('ready', 'running') "
                                       "AND brand_id = :br AND target_hash = :h ORDER BY created_at, id",
                                       {"br": brand_id, "h": lia["audience_hash"]})]
        stored_domains, stored_keys = _held(session, bid)[0], {r[0] for r in session.execute(text(
            "SELECT email_key FROM outreach_prospects WHERE business_id = :b AND email_key IS NOT NULL"), {"b": bid})}
        # Decision-makers first; gatekeepers only fill, never more than 10.
        verified.sort(key=lambda cv: cv[1]["contact_type"] != "decision_maker")
        for c, v in verified:
            total = counts["decision_maker"] + counts["gatekeeper"]
            if v["email_key"] in stored_keys or v["domain"] in stored_domains:
                out["rejected"].append({"company": v["company"], "reason": "already held"})
                continue
            if _suppressed(session, bid, v["email_key"], v["domain"]):
                out["rejected"].append({"company": v["company"], "reason": "opted out"})
                continue
            if outreach_erasure.recently_erased(session, bid, v["email"], v["domain"], moment):
                # Again under the store lock: erasure may have run mid-search.
                out["rejected"].append({"company": v["company"], "reason": RECENTLY_ERASED})
                continue
            if v.get("acquisition") == "hunter":
                # Again under the store lock, on fresh time: Hunter may have been
                # disconnected, the notice changed or a newer approval made (R4.2).
                why_not = _hunter_refused(session, bid, compliance_id, v["generation"])
                if why_not:
                    out["rejected"].append({"company": v["company"], "reason": why_not})
                    continue
            if total >= DAILY_TARGET or left <= 0 or (
                    v["contact_type"] == "gatekeeper" and counts["gatekeeper"] >= MAX_GATEKEEPERS):
                out["rejected"].append({"company": v["company"], "reason": "today's quota is full"})
                continue
            ident = _store(session, bid, str(lia["id"]), c, v, moment)
            why_not = _unqualified(session, bid, homes, ident)
            if why_not:
                # Qualified for its audience before it is kept (OUT-23 B3):
                # a contact who could never be emailed is not collected.
                _unstore(session, bid, ident)
                out["rejected"].append({"company": v["company"], "reason": why_not})
                continue
            left -= 1
            stored_keys.add(v["email_key"])
            stored_domains.add(v["domain"])
            counts[v["contact_type"]] += 1
            out["accepted"].append(ident)
            out["decision_makers" if v["contact_type"] == "decision_maker" else "gatekeepers"] += 1
            if v.get("acquisition") == "hunter":
                out["via_hunter"] += 1
            found_new = True
        # Contacts kept only for the owner's review are personal data too: they
        # count toward the brand's daily limits and come after eligible ones.
        for c, v in reviews:
            if v["email_key"] in stored_keys or _suppressed(session, bid, v["email_key"], v["domain"]):
                continue
            if outreach_erasure.recently_erased(session, bid, v.get("email"), v.get("domain"), moment):
                continue
            kind = v["contact_type"] if v["contact_type"] in counts else "decision_maker"
            # Review-held contacts count in the day's 40 but never in the bank
            # (OUT-23 R4.6): they are not drained or emailed.
            if counts["decision_maker"] + counts["gatekeeper"] >= DAILY_TARGET or (
                    kind == "gatekeeper" and counts["gatekeeper"] >= MAX_GATEKEEPERS):
                out["rejected"].append({"company": v["company"], "reason": "today's quota is full"})
                continue
            _store(session, bid, str(lia["id"]), c, v, moment, review=True)
            stored_keys.add(v["email_key"])
            counts[kind] += 1
        session.commit()
    if out["enrolled"]:
        out["cards"] = _prepare_cards(session, business, out["enrolled"])
    note = summary(business, out)   # composed before the lock: nothing slow is done holding it
    _lock(session, bid)
    _release_search(session, bid, claim)
    cfg = _config(_doc(session, bid))
    if found_new and out["stopped"] != "Research was unavailable":
        # Advance the area only after a run that found something new (Byron;
        # Codex OUT-10 review 1).
        rotation = cfg["rotation"]
        rotation[str(lia["id"])] = int(rotation.get(str(lia["id"]), 0)) + 1
    cfg["summary"] = note
    cfg["last_summary_at"] = moment.isoformat()
    _save_config(session, bid, cfg)
    session.commit()
    return out


def _today_room(session, business, moment: datetime) -> tuple:
    """OUT-29 A4: how many more cold emails may go TODAY, per campaign inbox,
    per brand and per campaign, after what was sent or is held today and the
    send cards already waiting. An inbox's room is also bounded by what is
    left of its all-mail safety ceiling (replies included). An inbox that
    can't send today (paused, today's check not passed, a weekend) has no
    room. The same limits as the send path (metering.reserve_outreach_usage).
    Boost levels and settings are read once (Codex code review 1)."""
    from services import metering, outreach_boost
    from services.outreach_boost import follow, STEPS, BASE
    bid = str(business.id)
    local = moment.astimezone(LONDON)
    day = local.date().isoformat()
    settings = send.rows(session, "outreach_settings", bid)
    boosts = outreach_boost._boosts(session, bid)

    def level(mailbox_id) -> int:
        lvl = (boosts.get(str(mailbox_id)) or {}).get("level")
        return int(lvl) if lvl in STEPS else BASE
    cold = ("FROM outreach_usage_events u JOIN outreach_messages m ON m.business_id = u.business_id "
            "AND m.id = u.message_id JOIN outreach_campaigns c ON c.business_id = m.business_id AND c.id = m.campaign_id "
            "WHERE u.business_id = :b AND u.local_send_date = :d AND u.state IN ('reserved', 'committed', 'unknown') "
            "AND (m.kind IS NULL OR m.kind <> 'bespoke') ")
    used = {"box": {}, "brand": {}, "campaign": {}}
    for box, brand, campaign in session.execute(text("SELECT u.mailbox_id, c.brand_id, c.id " + cold), {"b": bid, "d": day}):
        for kind, key in (("box", box), ("brand", brand), ("campaign", campaign)):
            used[kind][str(key)] = used[kind].get(str(key), 0) + 1
    all_mail = {str(r[0]): int(r[1] or 0) for r in session.execute(text(
        "SELECT scope_id, coalesce(reserved, 0) + coalesce(accepted, 0) + coalesce(unknown, 0) FROM outreach_daily_usage "
        "WHERE business_id = :b AND scope_type = 'mailbox' AND local_date = :d"), {"b": bid, "d": day})}
    campaigns = {str(c["id"]): c for c in send.rows(session, "outreach_campaigns", bid)}
    waiting = {"box": {}, "brand": {}, "campaign": {}}
    for (raw,) in session.execute(text(
            "SELECT payload FROM aria_actions WHERE business_id = :bid AND action_type = 'send_outreach' " + send._OPEN),
            {"bid": bid, "at": send.now()}):
        c = campaigns.get(str((send.loads(raw) or {}).get("campaign_id")))
        if c is not None:
            for kind, key in (("box", c["mailbox_id"]), ("brand", c["brand_id"]), ("campaign", c["id"])):
                waiting[kind][str(key)] = waiting[kind].get(str(key), 0) + 1
    room = {"box": {}, "brand": {}, "campaign": {}}
    boxes = {str(b["mailbox_id"]): b for b in send.rows(session, "outreach_mailboxes", bid)}

    def send_level(mailbox_id) -> int:
        """As reserve_outreach_usage: the boost applies at warm-up stage 20 only."""
        b = boxes.get(str(mailbox_id))
        return level(mailbox_id) if b is not None and b["warmup_stage"] == 20 else BASE

    def sending(mailbox_id) -> bool:
        """As outreach_boost._sending (brand_level)."""
        b = boxes.get(str(mailbox_id))
        return b is not None and b["warmup_stage"] == BASE and bool(b["enabled"]) and not b["pause_reason"]
    for box in boxes.values():
        key = str(box["mailbox_id"])
        health = send.loads(box["health_evidence"]) or {}
        checked = _parse(box["health_checked_at"])
        today = checked is not None and checked <= moment and checked.astimezone(LONDON).date() == local.date()
        lvl = send_level(key)
        cap = metering.mailbox_daily_cap(box, health, boost=lvl) if today and local.weekday() < 5 else 0
        ceiling_left = metering.mailbox_ceiling(box, cap, health) - all_mail.get(key, 0) if cap else 0
        room["box"][key] = min(cap - used["box"].get(key, 0), ceiling_left) - waiting["box"].get(key, 0)
    business_cap = int(settings[0]["business_daily_cap"]) if settings else 20
    brand_levels = {}
    for c in campaigns.values():
        brand = str(c["brand_id"])
        if brand not in brand_levels:
            brand_levels[brand] = max([level(x["mailbox_id"]) for x in campaigns.values()
                                       if str(x["brand_id"]) == brand and sending(x["mailbox_id"])] + [BASE])
            limit = follow(min(20, business_cap), brand_levels[brand])
            room["brand"][brand] = limit - used["brand"].get(brand, 0) - waiting["brand"].get(brand, 0)
        cid = str(c["id"])
        room["campaign"][cid] = (follow(c["daily_cap"], send_level(c["mailbox_id"])) - used["campaign"].get(cid, 0)
                                 - waiting["campaign"].get(cid, 0))
    session.rollback()
    return room, campaigns


def left_today(room: dict, campaigns: dict) -> int:
    """How many more cold emails can actually go today across the sending
    campaigns: the maximum flow from inboxes through campaigns to brands, each
    bounded by its room (Codex code reviews 1 and 2: a sum overstates it, a
    greedy pass can understate it)."""
    edges = {}   # (from, to) -> capacity

    def add(u, v, cap):
        if cap > 0:
            edges[(u, v)] = edges.get((u, v), 0) + cap
            edges.setdefault((v, u), 0)
    for c in campaigns.values():
        if c["status"] not in ("ready", "running"):
            continue
        box, brand = "box:" + str(c["mailbox_id"]), "brand:" + str(c["brand_id"])
        add(box, brand, room["campaign"].get(str(c["id"]), 0))
    for key, cap in room["box"].items():
        if ("box:" + key) in {u for u, _ in edges}:
            add("source", "box:" + key, cap)
    for key, cap in room["brand"].items():
        if ("brand:" + key) in {v for _, v in edges}:
            add("brand:" + key, "sink", cap)
    total = 0
    while True:   # Edmonds–Karp: a handful of nodes, so a few passes
        parent, queue = {"source": None}, ["source"]
        while queue and "sink" not in parent:
            u = queue.pop(0)
            for (a, b), cap in edges.items():
                if a == u and cap > 0 and b not in parent:
                    parent[b] = u
                    queue.append(b)
        if "sink" not in parent:
            return total
        path, v = [], "sink"
        while parent[v] is not None:
            path.append((parent[v], v))
            v = parent[v]
        push = min(edges[e] for e in path)
        for a, b in path:
            edges[(a, b)] -= push
            edges[(b, a)] += push
        total += push


def _prepare_cards(session, business, prospect_ids: list, moment: Optional[datetime] = None) -> list:
    """Decision E: each newly enrolled contact's first email waits on the home
    page for the owner (or OUT-11's permission). Never sent here.
    OUT-29 A4: only as many cards as today has room for (inbox, brand,
    campaign), the longest-waiting email first; the rest wait, unchanged, for
    a later day. With automatic sending on, no cards at all."""
    from services import aria_actions, outreach_autopilot
    moment = moment or now()
    bid, cards = str(business.id), []
    open_for = send.open_card_enrolments(session, bid)
    session.rollback()
    due = []
    for pid in dict.fromkeys(str(p) for p in prospect_ids):
        for e in send.rows(session, "outreach_enrolments", bid, "AND prospect_id = :p AND state = 'active'", {"p": pid}):
            if str(e["id"]) not in open_for:
                due.append(e)
    session.rollback()
    due.sort(key=lambda e: (_parse(e["next_due_at"]) or moment, str(e["id"])))
    room, campaigns = _today_room(session, business, moment)
    for e in due:
        c = campaigns.get(str(e["campaign_id"]))
        if c is None:
            continue
        keys = (("box", str(c["mailbox_id"])), ("brand", str(c["brand_id"])), ("campaign", str(c["id"])))
        if any(room[kind].get(key, 0) <= 0 for kind, key in keys):
            continue
        # OUT-11 / OUT-29: a campaign Aria may send by herself gets no card —
        # a waiting card would block her (she never sends over one).
        held, _ = outreach_autopilot.valid_grant(session, business, str(e["campaign_id"]))
        session.rollback()
        if held:
            continue
        step = next((s for s in send.rows(session, "outreach_sequence_steps", bid,
                                          "AND campaign_id = :c AND sequence_version = :v",
                                          {"c": str(e["campaign_id"]), "v": e["sequence_version"]})
                     if int(s["ordinal"]) == int(e["next_step"])), None)
        session.rollback()
        if step is None:
            continue
        made = aria_actions.propose(session, business, None, "send_outreach",
                                    {"campaign_id": str(e["campaign_id"]), "enrolment_id": str(e["id"]),
                                     "step_id": str(step["id"])})
        if "proposal" in made:
            cards.append(made["proposal"]["id"])
            for kind, key in keys:
                room[kind][key] = room[kind].get(key, 0) - 1
    return cards


def prepare_due_cards(session, business, moment: Optional[datetime] = None) -> list:
    """Each morning: every active enrolment whose next email is due gets its
    card waiting for the owner — follow-ups as well as new contacts (Codex
    OUT-10 review 2). Never sends."""
    moment = moment or now()
    bid = str(business.id)
    due = [str(e["prospect_id"]) for e in send.rows(session, "outreach_enrolments", bid,
                                                    "AND state = 'active' AND takeover_at IS NULL")
           if _parse(e["next_due_at"]) and _parse(e["next_due_at"]) <= moment]
    session.rollback()
    return _prepare_cards(session, business, list(dict.fromkeys(due)), moment)


def summary(business, out: dict) -> str:
    """Aria's one-line report."""
    reasons = {}
    for r in out["rejected"]:
        # OUT-13 core: a reason can name a domain; what is kept never does.
        label = outreach_erasure.scrub(r["reason"].split(" — ")[0].split(" (")[0])
        reasons[label] = reasons.get(label, 0) + 1
    why = ", ".join(f"{n} {label}" for label, n in sorted(reasons.items(), key=lambda x: -x[1])[:4])
    line = (f"I found {len(out['accepted'])} new contacts for {getattr(business, 'name', 'the business')}: "
            f"{out['decision_makers']} decision-makers, {out['gatekeepers']} gatekeepers.")
    if out.get("via_hunter"):
        line += f" {out['via_hunter']} found via Hunter."
    if out.get("hunter_stopped"):
        line += f" Hunter stopped: {out['hunter_stopped']}."
    if out["rejected"]:
        line += f" {len(out['rejected'])} were rejected ({why})."
    if out.get("stopped"):
        line += f" {out['stopped']}."
    return line


_EMPTY_RUN = {"accepted": [], "decision_makers": 0, "gatekeepers": 0, "rejected": [], "stopped": None}
RUN_FAILED = "Research stopped on an unexpected error. Support has been told; it tries again next weekday morning"


def _where(exc: BaseException) -> str:
    """An error's type and the code lines it passed through, never its message:
    a database error's text can carry the contact's name and email (Codex
    OUT-21 review 1), and logs are not where personal data belongs."""
    import traceback
    frames = traceback.extract_tb(exc.__traceback__)[-6:]
    return type(exc).__name__ + " at " + " <- ".join(
        f"{f.filename.rsplit('/', 1)[-1]}:{f.lineno} {f.name}" for f in reversed(frames))


def _record_summary(session, bid: str, moment: datetime, note: str) -> None:
    try:
        _lock(session, bid)
        cfg = _config(_doc(session, bid))
        cfg["summary"] = note
        cfg["last_summary_at"] = moment.isoformat()
        _save_config(session, bid, cfg)
        session.commit()
    except Exception:
        session.rollback()
        logger.error("Research for business %s: could not record its summary", bid)


def run_due(session, *, moment: Optional[datetime] = None, runner: Callable = run) -> list:
    """From each hourly pass: on weekdays from 06:00 UK, once per business per
    UK day, every business with outreach started and research switched on."""
    moment = moment or now()
    local = moment.astimezone(LONDON)
    if local.weekday() >= 5 or local.hour < 6:
        return []
    today = local.date().isoformat()
    done = []
    rows = session.execute(text(
        "SELECT s.business_id FROM outreach_settings s WHERE s.pause_all = :f"), {"f": False}).fetchall()
    session.rollback()
    for (bid,) in rows:
        bid = str(bid)
        cfg = _config(_doc(session, bid))
        on = {str(b["id"]) for b in _brands(session, bid) if _brand_config(cfg, b["id"])["enabled"]}
        if not on or cfg.get("last_run") == today:
            session.rollback()
            continue
        business = setup.load_business_row(session, bid)
        if business is None:
            session.rollback()
            continue
        # R4.2: one run per audience, its latest approved version only.
        audiences = [r[0] for r in session.execute(text(
            "SELECT c.id, c.brand_id FROM outreach_compliance c WHERE c.business_id = :b AND c.decision = 'approved' "
            "AND c.version = (SELECT max(o.version) FROM outreach_compliance o WHERE o.business_id = c.business_id "
            "AND o.brand_id = c.brand_id AND o.audience_hash = c.audience_hash AND o.decision = 'approved') "
            "ORDER BY c.reviewed_at"), {"b": bid}) if str(r[1]) in on]
        _lock(session, bid)   # claim the day under the business lock: two schedulers never both run
        cfg = _config(_doc(session, bid))
        if cfg.get("last_run") == today:
            session.rollback()
            continue
        cfg["last_run"] = today   # claimed before running: a crash never repeats a day's spend
        _save_config(session, bid, cfg)
        session.commit()
        for compliance_id in audiences:
            try:
                out = runner(session, business, str(compliance_id), moment=moment) or {}
            except Exception as exc:
                # Never silent (OUT-21): where it failed goes to the logs and
                # the owner sees that the run failed, not an empty page.
                session.rollback()
                logger.error("Research for business %s (audience %s) failed: %s", bid, compliance_id, _where(exc))
                _record_summary(session, bid, moment, RUN_FAILED + ".")
                continue
            # Every outcome is the owner's to see, including a refusal before
            # any search (the run itself saves only once it has searched).
            _record_summary(session, bid, moment, summary(business, {**_EMPTY_RUN, **out}))
            logger.info("Research for business %s (audience %s): %s Spent %sp.", bid, compliance_id,
                        summary(business, {**_EMPTY_RUN, **out}), int(out.get("spend_pence") or 0))
        try:
            prepare_due_cards(session, business, moment)
        except Exception:
            session.rollback()
        done.append(bid)
    return done


# ------------------------------------------------------- default adapters ---

def _public_ip(address: str) -> bool:
    try:
        ip = ipaddress.ip_address(address)
    except ValueError:
        return False
    return not (ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast
                or ip.is_unspecified)


def _system_resolve(host: str) -> list:
    return [(info[4][0],) for info in socket.getaddrinfo(host, None)]


def _resolve_within(resolve: Callable, host: str, seconds: float) -> list:
    """DNS bounded by the deadline too (OUT-23 R3.5, R4.4)."""
    from concurrent.futures import ThreadPoolExecutor, TimeoutError as Late
    pool = ThreadPoolExecutor(max_workers=1)
    try:
        return pool.submit(resolve, host).result(timeout=max(0.1, seconds))
    except Late:
        raise TimeoutError("dns") from None
    finally:
        pool.shutdown(wait=False)


def fetch_page(url: str, *, resolve: Optional[Callable] = None, transport=None,
               limit: int = 2_000_000, deadline: Optional[float] = None,
               clock: Optional[Callable] = None) -> Optional[dict]:
    """See _fetch_page. With a deadline the whole fetch (DNS, every hop,
    every read) is abandoned when it passes (Codex OUT-23B code review 2)."""
    if deadline is None:
        return _fetch_page(url, resolve=resolve, transport=transport, limit=limit)
    import time as _time
    clock = clock or _time.monotonic
    try:
        return within(deadline - clock(), _fetch_page, url, resolve=resolve, transport=transport, limit=limit,
                      deadline=deadline, clock=clock)
    except TimeoutError:
        return None


def _fetch_page(url: str, *, resolve: Optional[Callable] = None, transport=None,
                limit: int = 2_000_000, deadline: Optional[float] = None,
                clock: Optional[Callable] = None) -> Optional[dict]:
    """GET a public web page. The model names the URL, so every hop resolves
    the host ONCE, refuses any non-public address, and connects to exactly
    that checked address (Host header and TLS name kept), so DNS rebinding
    cannot redirect the connection (Codex OUT-10 review 1). The body is read
    to at most `limit` bytes. Returns {"url": final url, "text"} or None.
    With a `deadline` (a `clock()` instant), DNS, every hop and the streamed
    read all stop when it passes (OUT-23 R3.5)."""
    import httpx
    import time as _time
    resolve = resolve or _system_resolve
    clock = clock or _time.monotonic

    def left() -> float:
        return 10.0 if deadline is None else min(10.0, deadline - clock())
    for _hop in range(4):
        if left() < 1:
            return None
        try:
            parts = urlparse(url)
            host, port = parts.hostname, parts.port
        except ValueError:      # a malformed address, or one a redirect named (OUT-21)
            return None
        if parts.scheme not in ("http", "https") or not host:
            return None
        try:
            addresses = [a[0] for a in (resolve(host) if deadline is None else _resolve_within(resolve, host, left()))]
        except Exception:
            return None
        if not addresses or not all(_public_ip(a) for a in addresses):
            return None
        pinned = addresses[0]
        port = port or (443 if parts.scheme == "https" else 80)
        target = parts._replace(netloc=f"[{pinned}]:{port}" if ":" in pinned else f"{pinned}:{port}").geturl()
        try:
            with httpx.Client(timeout=max(1.0, left()), follow_redirects=False, transport=transport,
                              headers={"User-Agent": "BusinessHero-Research/1.0 (+contact verification)"}) as client:
                with client.stream("GET", target, headers={"Host": host},
                                   extensions={"sni_hostname": host}) as response:
                    if response.is_redirect and response.headers.get("location"):
                        from urllib.parse import urljoin
                        url = urljoin(url, response.headers["location"])
                        continue
                    if response.status_code != 200:
                        return None
                    body = bytearray()
                    for chunk in response.iter_bytes():
                        body.extend(chunk)
                        if len(body) >= limit:
                            break
                        if deadline is not None and left() <= 0:
                            return None
                    return {"url": url, "text": bytes(body[:limit]).decode(response.encoding or "utf-8", "replace")}
        except Exception:
            return None
    return None


def has_mail_server(domain: str, *, lifetime: float = 5.0) -> bool:
    import dns.resolver
    try:
        return len(dns.resolver.resolve(domain, "MX", lifetime=max(0.5, lifetime))) > 0
    except Exception:
        return False


def within(seconds: float, fn: Callable, *args, **kwargs):
    """Run `fn` and give up at an ABSOLUTE limit (Codex OUT-23B code review
    2): a blocking read is abandoned when the time is up, never waited on.
    The abandoned worker ends at its own per-read timeout; its result is
    discarded."""
    from concurrent.futures import ThreadPoolExecutor, TimeoutError as Late
    if seconds <= 0:
        raise TimeoutError("deadline")
    pool = ThreadPoolExecutor(max_workers=1)
    try:
        return pool.submit(fn, *args, **kwargs).result(timeout=seconds)
    except Late:
        raise TimeoutError("deadline") from None
    finally:
        pool.shutdown(wait=False)


def get_json_within(client, url: str, *, params: Optional[dict] = None, headers: Optional[dict] = None,
                    end: Optional[float] = None, clock: Optional[Callable] = None, limit: int = 2_000_000,
                    cap: float = 10.0) -> tuple:
    """One GET whose WHOLE duration (connect, wait and every streamed chunk)
    stays inside `end` (a `clock()` instant): OUT-23 R3.5, Codex code review
    1. Returns (status, json or None, headers). Raises TimeoutError at the end."""
    import json as _json
    import time as _time
    clock = clock or _time.monotonic

    def left() -> float:
        return cap if end is None else min(cap, end - clock())
    if left() < 0.5:
        raise TimeoutError("deadline")

    def fetch():
        with client.stream("GET", url, params=params, headers=headers, timeout=max(0.5, left())) as response:
            body = bytearray()
            for chunk in response.iter_bytes():
                body.extend(chunk)
                if len(body) > limit:
                    raise ValueError("too large")
                if end is not None and clock() >= end:
                    raise TimeoutError("deadline")
            try:
                data = _json.loads(bytes(body)) if body else None
            except ValueError:
                data = None
            return response.status_code, data, dict(response.headers)
    return fetch() if end is None else within(end - clock(), fetch)


def companies_house(query: str, *, end: Optional[float] = None, clock: Optional[Callable] = None) -> Optional[dict]:
    import httpx
    key = os.environ.get("COMPANIES_HOUSE_API_KEY", "")
    if not key:
        return None
    api = "https://api.company-information.service.gov.uk"

    def get(url, params=None):
        return get_json_within(client, url, params=params, end=end, clock=clock)[1] or {}
    try:
        with httpx.Client(timeout=10.0, auth=(key, "")) as client:
            number = str(query).strip().upper()
            if not re.fullmatch(r"[A-Z0-9]{8}", number):
                hits = get(f"{api}/search/companies", {"q": query, "items_per_page": 5})
                wanted = re.sub(r"\b(limited|ltd|plc|llp)\b\.?", "", str(query).lower()).strip()
                match = next((h for h in hits.get("items", [])
                              if re.sub(r"\b(limited|ltd|plc|llp)\b\.?", "", h.get("title", "").lower()).strip() == wanted),
                             None)
                if not match:
                    return None
                number = match["company_number"]
            profile = get(f"{api}/company/{number}")
            officers = get(f"{api}/company/{number}/officers", {"items_per_page": 50})
    except Exception:
        return None
    return {"number": number, "name": profile.get("company_name"), "status": profile.get("company_status"),
            "type": profile.get("type"),
            "officers": [o.get("name", "") for o in officers.get("items", []) if not o.get("resigned_on")]}




def web_search(brief: str) -> dict:
    """Research's web search through the AI provider chain, with failover
    (OUT-19 H). No SDK retries anywhere: a retry could be billed twice while
    only one reservation was made (Codex OUT-10 review 2)."""
    return ai_router.web_search(brief)
