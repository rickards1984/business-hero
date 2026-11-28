# QUOTE-1: an estimator that wins work (RED: prices customers act on), v2

**v2 (28 Nov 2026)** adds Mike's decisions (D1–D5) and the contract (§A–§K) answering Codex packet review 1 (`audits/QUOTE-1-CODEX-PACKET-REVIEW-1.md`; mapping in §L). **Where the intent sections and the contract differ, the contract governs.**

**North Star:** P2 and P8 (trust over cleverness: a wrong price costs more than a missing feature), P4 (the owner decides), P5 (what Aria learns is visible and editable), P7 (every call through the router), P9 (one business, sealed).

**Asked for by Mike, 22 Nov 2026.** The problem was first recorded on 2 Nov (memory: trade-quotation-estimator).

## Why

Mike has lost two jobs on price after quoting with the most capable models, prompted by hand. One roof quote came out about 80% above a like-for-like quote. The EPDM option came out at **over £260/m²** where, from Mike's memory, **about £130–180/m²** was right.

The models weren't short of intelligence. Nothing checked their answer against what the job typically costs, against trade (rather than retail) material prices, or against the business's own rates. They over-specified, and nobody was there to stop it.

**What it's for (Mike, 22 Nov):** saving time by producing the **first draft**. It's useful from the first quote, because there's always something to work with. The user then amends it line by line, including material costs. Each amendment teaches it, so drafts get closer each time, until most need little or no change. Design for that loop: making a line easy to amend, and learning from the amendment, matter as much as the first guess.

**The rule this ticket enforces:** the AI drafts the quote, and Business Hero's engine checks it. The engine is plain code with the business's own data, never the model marking its own work. **The user decides, line by line.**

## What exists today (checked in code, 22 Nov, origin/main 31fcfd5)

- **The AI call:** `quoting_api.generate_ai_quote` (`POST /v1/quotes/ai/generate`) makes one call that turns a job description and up to 5 photos into grouped line items (category, quantity, unit, unit cost).
  - It calls OpenAI directly over httpx. Its task is `quote`: gpt-5.4, or `QUOTE_AI_MODEL`, and OpenAI only on the admin page.
  - Quote drafting inside Aria's chat (`quote_chat`; configured as `gpt-6.1-sol`, `ai_models.py:83`) is the same, and its handler totals the model's prices itself, adds a fixed 20% VAT and says "I've priced up the job" (`assistant_chat.py:234–254`).
- **The prompt pushes prices up:**
  - "Be thorough … include all necessary items a professional would include" invites over-specifying.
  - "Realistic UK material prices from major suppliers" means retail prices.
  - Day-rate ranges are hard-coded (labourer £120–180, skilled £200–350, …).
- **`quote_settings`:**
  - `labour_rates`: a list of role and **daily** rate. There's no hourly rate, and it's used only as prompt text.
  - `default_markup`, `industry` and `default_tax_rate`.
- **Line items:** `markup_percentage` is per line, and the quote editor (`QuotesPage.tsx`) can edit lines.
- **What's missing:**
  - checks against typical rates (£/m² or equivalent);
  - a trade-price basis or a materials markup;
  - supplier prices;
  - warnings;
  - learning from won and lost quotes;
  - any record of other quotes the customer has had.

## What it does (intent)

### 1. The most capable models, chosen on the admin page
- `quote` and `quote_chat` move onto `services/ai_text`, like AI-1d. That gives any provider, with fallbacks and costing.
- **The default chain (Mike, 22 Nov):** no gpt-5.4. The two strongest models first and second, on different providers, so one provider's outage or used-up credit never stops quoting:
  1. **Claude Opus 5.5** or **GPT-6.1**, whichever Mike chooses as the default;
  2. the other one, as the automatic fallback;
  3. a third strong model as the last fallback. Recommended: a third provider, Grok's top model, once `XAI_API_KEY` is set. Without that key, Claude Sonnet 5.5 is a separate fallback model, but on Anthropic again.

  Exact model IDs and prices are confirmed against the price table at build time. Mike can change any of it on the admin page.
- "Test this model" gets an estimating set, built from jobs with known fair prices. Mike's EPDM roof is the first case.

### 2. The business's own rates, used as numbers, not prompt text
- **Labour rates per role, daily and/or hourly.** For example: labourer £x/day or £y/hour; skilled roofer, electrician and so on.
  - Set in Quote settings.
  - The AI picks *which* role and *how long*.
  - **The engine fills in the rate.** The model never prices labour.
- **A materials markup %**, the business's own figure added on top of trade cost, shown as its own figure on the quote. It can be overridden per quote and per line.

### 3. Materials at trade prices, not retail
For each material line, the engine uses the first of these that exists:
1. **The user's own price:** typed on the line, or from their supplier price list. Upload a CSV or the supplier's export; it's remembered per item.
2. **What they paid or quoted before** (learned, see 5).
3. **The AI's researched price**, converted to an estimated trade price.
   - It uses the provider's web search, with the source and date cited.
   - Retail-to-trade is a factor the business sets, with a starting suggestion that is checked at build time and labelled as an assumption.
   - These lines are marked **"estimated: check"**.

The line shows where its price came from, and the user can change any row.

### 4. The engine's checks, before the user sees a total
- **Typical-rate benchmarks:** the job's total, and its main parts, are compared against a typical range per unit. Examples: £/m² for flat roofing by membrane; £/m² for plastering; £ per point for electrics.
  - **Where the ranges come from:**
    - the business's own past won jobs (best);
    - ranges Mike or the business sets;
    - published typical-cost figures, gathered and cited at build time, with their date shown. These are never the model's guess.
  - **Above the range → a warning** on the quote: "EPDM roof at £262/m²: typical £130–180/m² (your past jobs: £150/m²). Check spec and quantities." Below the range also warns, as a possible missed item.
  - No benchmark for a job type: the quote says so, rather than implying it was checked.
- **Spec creep:** a line the job description didn't ask for (an upgrade, an extra, "while we're there" work) is flagged, along with a premium material where a standard one would do. Economical by default.
- **Arithmetic and units:** quantity × unit price is checked; quantities are checked against the measured area or length; units must be consistent (no m² against linear metres); there must be no duplicate lines; and VAT and markup must not be added twice.
- **Other quotes:** at the start the estimator asks: "Has the customer had other quotes? Their total or per-m²?" If given, that becomes a benchmark too.

### 5. Learning from the business's own quotes
- A won quote's per-unit figures feed that business's benchmarks.
- Line edits teach the estimator; for example, if the owner always trims labour on roofing, it starts closer next time.
- A lost-on-price reason, asked when a quote is marked lost, lowers confidence in the ranges that produced it.

### 6. Line by line, the user decides
- Every line can be edited, re-researched, or sent to the AI to double-check, for that line only.
- The quote can't be sent while a warning is unacknowledged. One click acknowledges it, with an optional note.
- Every figure shows its source: your rate, your supplier, your past job, researched with a citation, or an estimate.

## Out of scope for QUOTE-1
These are already recorded separately. (The **existing** send, email, WhatsApp, PDF and convert paths are in scope: each is gated, §D.)
- a new sending flow, acceptance, staged invoices per project and chasing (memory: trade-quotation-estimator);
- the trade site portal.

## Cost
- Every AI call is costed under `quote` (the profit rule). Web research costs more per line, so it runs on material lines without a user, supplier or past price, and it's capped per quote.
- Using the most capable models for estimating is worth its cost here: one won job pays for years of it.
- The price per quote goes into the price catalogue at build time.

## Decisions (Mike, 28 Nov 2026)

### D1. Benchmarks: researched by region, for every trade we can cite, and labour rates too
- **Research them now**, cited and dated, never the model's guess. The starting trades are the ones with published typical costs:
  - roofing (flat by membrane: EPDM, GRP, felt; pitched re-roof; repairs);
  - groundworks (excavation, footings, drainage, slabs);
  - basic carpentry (studwork, doors, skirting, decking);
  - plastering, brickwork, electrics (per point), plumbing (per fitting) and decorating, where sources are good enough.
- **Labour rates by role and region:** labourer, apprentice, skilled tradesperson and specialist (e.g. roofer, electrician), daily and hourly.
- **Regions:** the 12 UK ITL1 regions (London, South East, … Scotland, Wales, Northern Ireland). Published cost guides and ONS earnings data use them. Each figure has a source, a date and a region. A figure that isn't regional gets a published regional factor, labelled as such.
- **This is knowledge Aria holds, not drop-downs.** The library is a versioned data file in the repo (`backend/data/quote_benchmarks/`). The engine and Aria read it; the user never has to browse it.

### D2. Onboarding for trade users: two questions
- When a business's industry is a trade: **"Which region do you work in?"** (suggested from the business address where there is one) and **"Which trades do you quote for?"**
- Those answers narrow the benchmarks and the starting labour rates.
- **Aria suggests; the user teaches; Aria remembers.**
  - Aria starts from the regional figures.
  - When the user corrects a rate or a price, Aria asks once: "Is £X/day your usual rate for a roofer?"
  - A yes saves it to the business's own rates (§2), which always beat the regional figures from then on.
  - Every saved rate can be seen and changed in Quote settings.
- An existing business without these answers is asked the first time it drafts a quote.

### D3. Retail vs trade: there's no reliable published average
- **No authoritative published "trade price" list exists.** Trade discounts depend on the merchant, the account's age, the order size and negotiation. Rules of thumb vary widely by category; for example, timber and aggregates differ from branded products. Any single figure would be a guess presented as fact.
- **Evidence instead:** Mike has offered past PGR builders' merchant quotations.
  - Mike puts them in `~/Documents/BH-quote-research/merchant-quotes/`, **outside the repo**. They hold Mike's account details and are never committed.
  - Claude compares each line with the same product's retail price at the time, where one can be found, and derives a **starting factor per material category** (e.g. timber, aggregates, membranes, plasterboard).
  - Only the derived factors go into the repo, with the number of lines behind each and the date range, labelled **"starting assumption from sample quotations"**.
- **Per business and per supplier:** the business can set its own factor overall, per category, or per supplier. Its own figures always win.
- **Suggested material prices** are shown on every material line, marked "estimated: check", and are always editable.
- **Upload your own supplier quotation** (PDF or photo, as well as CSV). This extends §3.1.
  - The AI reads the quotation into lines: item, unit, price, supplier and date.
  - **The user confirms them before anything is saved**, and they become that business's supplier prices.
  - Each is dated. A price older than 90 days is marked "may be out of date".

### D4. Warnings block sending
- Yes: **block and warn.** The quote can't be sent or exported while a warning is unacknowledged. One click acknowledges it, with an optional note (§6).

### D5. Research cap: 50p per quote
- **50p of web research per quote**, adjustable on the admin page. This covers research only; the drafting call is costed separately under `quote`.
- **Most quotes should need little research.** The regional library (D1) is researched once, at build time, not per quote. Per-quote research is only for materials with no user, supplier, past or library price.
- **When the cap is reached,** the remaining lines are marked "estimated: check" without research, and the quote says so. It never silently stops.
- The real cost per quote is measured on the eval set and goes into the price catalogue.


## Contract (v2)

### §A. The benchmark library: comparable figures only (review finding 3)
- **Where it lives:** `backend/data/quote_benchmarks/*.json`, versioned, loaded by `services/quote_library.py`. Its records are reference data, the same for every business.
- **Every record has all of:**
  - `trade`, `job_type`, and `unit` (`m2`, `m`, `point`, `each`, `day`, `hour`);
  - `basis`: one of `contractor_price_ex_vat`, `contractor_price_inc_vat`, `employee_pay`, `material_trade`, `material_retail`;
  - `includes`: `labour`, `materials` or both;
  - `spec`: e.g. "EPDM 1.2 mm, fully bonded, on new 18 mm OSB deck";
  - `scope_includes` and `scope_excludes`: e.g. strip existing, deck, insulation, trims, waste disposal, access equipment;
  - `size_band` (min and max quantity), `minimum_charge` if published;
  - `region`: an ITL1 code or `UK`, plus `regional_factor` (value and source) when a UK figure was adjusted;
  - `low`, `typical`, `high`;
  - source title, publisher, URL, published date and accessed date;
  - `confidence`: `published_survey`, `published_guide` or `single_source`.
- **Comparable means all of these match:** trade, job type, unit, basis, and what's included. The quote section's quantity must be inside the size band, and the region must match, or a UK figure has a cited regional factor. Basis is normalised (ex-VAT ↔ inc-VAT) only by the business's own VAT setting.
- **Otherwise it isn't compared.** The check reads "No comparable benchmark for this (reason)", never a range.
- **Labour:**
  - `employee_pay` figures (e.g. ONS earnings) describe wages, not prices. They're **never** used as a charge-out rate or as a benchmark for a price.
  - Charge-out day and hour rates come only from `contractor_price_*` records.
- **Age:**
  - published within 24 months: used;
  - 24–48 months: used, and the warning says "figure from <year>";
  - older: not used.
- **Mike's £130–180/m² (22 Nov) is testimony, not a source.** It's recorded as "Mike, from memory" in the eval set (§K), never in the library.
- **The roof gate's fixture** (`backend/tests/fixtures/quote_roof_epdm.json`):
  - 20 m² flat roof on a single-storey extension, in the North West;
  - strip the existing felt, new 18 mm OSB deck, 120 mm PIR insulation, EPDM fully bonded, new trims, one skip, tower access;
  - contractor price, ex-VAT.
  
  Its expected range comes from library records that are comparable to it. If none exist when 1a is done, the gate fails, so 1a has to deliver them. Mike can replace the fixture's details with the lost job's real ones.
- **Tests cover:** missing evidence, stale evidence, incompatible evidence (each mismatched field), and below-range and above-range figures.

### §B. One price-resolution table and one arithmetic (finding 5)

**Labour lines.** The model chooses the **role** and the **quantity** (hours or days). Any price the model gives for labour is discarded. The rate is the first of these that exists:

| # | Source | Label on the line |
|---|---|---|
| 1 | The user's figure on this line or quote. An explicit 0 is allowed and labelled "zero rate". | Your figure |
| 2 | The business's saved rate for the role, in the same unit | Your rate |
| 3 | The business's saved rate in the other unit, converted using the business's `hours_per_day` (default 8, in Quote settings) | Your rate (converted) |
| 4 | The library's contractor rate for that role and the job's region | Typical for <region>: check |
| 5 | None | **No rate: enter one.** This blocks delivery (§D). |

**Material lines.** The price is the first of these that exists:

| # | Source | Notes |
|---|---|---|
| 1 | The user's figure on this line | |
| 2 | The business's supplier price for a **matched** item | A match is one of: the same supplier item code; a match the user confirmed once and that is remembered; or the same description and unit after normalising case and spaces. A pack converts only when both the pack size and the unit are known. Among matches: the preferred supplier, if set; otherwise the cheapest price dated within 90 days; otherwise the newest, labelled "may be out of date". |
| 3 | The business's own price for the same item on its sent or accepted quotes, within 12 months | Labelled with the quote it came from |
| 4 | A library `material_trade` price | Labelled "typical trade price: check" |
| 5 | A library or researched `material_retail` price × the factor | Labelled "estimated from retail: check", with the factor used |
| 6 | None | **No price: enter one.** This blocks delivery. |

**The factor** (trade ÷ retail, between 0 and 1) is the first of these that exists:
1. the business's factor for that supplier;
2. the business's factor for the category;
3. the business's overall factor;
4. the library's category factor (D3);
5. none: the retail price is shown unconverted, with a warning that the trade price is probably lower.

**Arithmetic.**
- `_calculate_totals` (`quoting_api.py:185`) stays the only place totals are worked out.
- The engine produces line items in today's shape (`quantity`, `unit`, `unit_cost`, `markup_percentage`), with `Decimal` values and unit costs rounded half-up to 2 dp.
- **Markup:**
  - Material lines carry the business's `materials_markup` (a new setting; it starts at today's `default_markup`).
  - Labour lines carry 0, because a charge-out rate already includes margin.
  - The user can override markup on any line.
- **VAT** comes only from the business's tax context (`_quote_tax_context`, `:157`), never a fixed 20%. Discounts work as today.
- **Fixtures:** worked numerical examples go through save, reload, the PDF data (`_get_quote_pdf_data`, `:759`) and the chat summary, and must come out identical.

### §C. Storage: migrations 054–056, each with an RLS runbook (finding 7)
(047–053 are reserved for the messenger, `docs/MSG-1-DESIGN.md` §6.)

- **054 `quote_checks`:**
  - `quotes` gains `revision` (int, +1 on every update) and `draft_id`.
  - `quote_line_items` gains `line_key` (uuid, stable across the delete-and-reinsert in `update_quote` `:436–532`; sent by the client, and generated when missing), `price_source`, `source_ref` (jsonb: record id, supplier price id, quote id, or citation) and `requested_by`.
  - New `quote_check_results` (quote_id, business_id, revision, result jsonb, checked_at).
  - New `quote_warnings` (id, business_id, quote_id, revision, code, line_key, fingerprint, message, acknowledged_by, acknowledged_at, note).
- **055 `trade_pricing`:**
  - `business_trade_profile` (business_id primary key, region, trades text[], hours_per_day, answered_at, declined_at);
  - `business_rates` (business_id, role, unit, pence, confirmed_by, confirmed_at);
  - `supplier_prices` (business_id, supplier, item_code, description, unit, pack_size, pence, quoted_on, upload_id);
  - `supplier_uploads` (business_id, status, storage_path, created_by, expires_at);
  - `business_price_factors` (business_id, scope ∈ overall/category/supplier, key, factor);
  - `quote_corrections` (business_id, quote_id, line_key, field, from, to, at).
- **056 `quote_drafts`:** `quote_drafts` (id, business_id, created_by, created_at, research_cap_pence, reserved_pence, spent_pence).
- **Every table** has `business_id` with composite foreign keys to the business's own rows (the 046 lesson: real unique targets, checked on staging first), and an RLS policy limiting rows to members of that business.
- **Deployment order:** each migration is applied to staging and production **before** the PR that uses it merges, as with 046.

### §D. The delivery gate and acknowledgements (finding 1)
- **One function, `services/quote_gate.assert_deliverable(session, business_id, quote_id)`.** It takes the quote row `FOR UPDATE`. It refuses with 409 and the list of warnings when either is true:
  - the latest check's revision isn't the quote's current revision (re-check needed);
  - any warning on that revision is unacknowledged.
- **Every delivery path calls it before any side effect:**
  - `POST /{id}/send` (`:551`);
  - `send-email` (`:840`);
  - `send-whatsapp` (`:950`);
  - `convert-to-invoice` (`:606`);
  - `generate-pdf` (`:815`);
  - the messenger's Drive/OneDrive export (MSG design §5.5), which uses the same function.
- **PDF preview:** a quote that can't be delivered still previews, but with a "DRAFT: not checked" watermark on every page. The clean PDF only comes from a deliverable quote.
- **Scope:** the gate applies to every quote created or edited after 1b is deployed; each save runs the checks. Quotes from before then, never edited since, are labelled "created before checks" and aren't blocked. Their first edit puts them under the gate.
- **Acknowledgements are bound to the revision.**
  - A warning's `fingerprint` is the hash of its code, line key and figures.
  - When an edit produces the **same** fingerprint, the acknowledgement carries over.
  - Changed figures produce a new, unacknowledged warning.
  - Only an active owner can acknowledge (the same check as MSG-2's `_is_active_owner`).
- **Concurrency:** update and gate both lock the quote row. A send that races an edit sees either the old revision with its checks, or the new revision, which must be checked first. It never sees a mix.
- **Tests:**
  - each path called directly through the API, with unacknowledged warnings, has **no side effect** (no email or WhatsApp call, no status change, no invoice, no clean PDF);
  - an edit after acknowledgement re-blocks when the figures changed, and doesn't when they didn't;
  - a concurrent edit and send, on PostgreSQL;
  - a legacy quote, and a legacy quote after its first edit.

### §E. The research cap: reserved per draft, atomically (finding 2)
- **The identity:** generation (form or chat) first creates a `quote_drafts` row and returns its `draft_id`. The saved quote keeps it, so re-researching a line later uses the same budget.
- **What counts:** web-search fees **plus** the tokens of research calls. The drafting call itself doesn't count against the cap; it's costed under `quote` and stays under `profit_guard`.
- **Before each research attempt (including retries and fallbacks):**
  - The attempt's worst cost is `max_searches × the provider's search fee + max tokens × the price`. `max_searches` is 3 per call.
  - It's reserved with one statement:
    ```sql
    UPDATE quote_drafts SET reserved_pence = reserved_pence + :worst
    WHERE id = :d AND business_id = :b AND spent_pence + reserved_pence + :worst <= research_cap_pence
    RETURNING id
    ```
  - No row returned means the cap is reached: the line is labelled "not researched: cap reached".
- **Settling:**
  - `spent += actual` and `reserved −= worst`, in one statement.
  - A timeout, cancel or unknown charge settles at the worst.
  - A crash leaves `reserved` in place, so it counts against the cap (the cautious side).
- **The cap:** 50p by default (D5), set on the admin page, and copied onto each draft when it's created.
- **Tests (PostgreSQL):**
  - parallel attempts at the edge of the cap;
  - retries and fallbacks each reserving;
  - repeat research of the same line;
  - an attempt bigger than what's left being refused;
  - a cancel settling at the worst.

### §F. One engine for both entry points (finding 6)
- `services/quote_engine.price_and_check(session, business_id, draft) → (lines, totals, warnings)`. `generate_ai_quote` and the chat quote tool both call it.
- **The chat path:**
  - It takes figures only from the engine's output, with VAT from the business's tax context.
  - Its wording reports what was drafted: "I've drafted it: £X + VAT. 3 lines are estimates and 1 warning needs checking." It never says "priced up".
  - The old handler's own arithmetic is removed.
- **A line with no evidence** (cap reached, nothing in the library) has **no number**. It shows "price needed" and blocks delivery. It's never the model's figure.
- **Grounding tests:** the chat reply's figures equal the engine's, under the business's stored rates, tax settings and sources; and a fixed 20% never appears.

### §G. Models, images and research through the router (finding 8), in 1c
- `quote` and `quote_chat` move to `services/ai_text`.
- **1c adds to `ai_text`:**
  - **Images** for both OpenAI (`image_url` parts) and Anthropic (`image` blocks with base64 data, from today's `quoting_api.py:1242` input), kept through fallbacks;
  - **Native web search**: Anthropic's web search server tool and OpenAI's search tool. Citations are parsed into `source_ref`, and search counts are costed at the prices `ai_costs` already holds (`ai_costs.py:49`, `:68`).
- **Tests:** the real payload shape per provider, images preserved after a failover, and citations and search costs recorded.

### §H. The trade profile (finding 9)
- **Canonical storage:** `business_trade_profile` (§C).
- **`industry` keeps its current role:** `feature_flags.industry` wins over `quote_settings.industry`, as in `quoting_api.py:1165`. It only decides whether to ask the questions: a business counts as a trade if its industry is one of `construction`, `trades`, `roofing`, `building`, `electrical` or `plumbing` (the list sits in one constant, checked against the wizard's options at build time).
- **Trades** come from a fixed list: roofing, groundworks, carpentry, plastering, bricklaying, electrical, plumbing, decorating, general_building or other. A business can choose several.
- **Region:** an ITL1 code, suggested from the business address's postcode where there is one.
- **Each quote has a job region**, which starts as the profile's region and can be changed on that quote. It's for work outside the home region.
- **Declined or not answered:** UK-wide figures are used, labelled "UK figures: set your region for closer ones". The questions are asked once more, at the next quote.
- **Tests:** conflicting industry values, a multi-trade business, a job outside the home region, and a declined answer.

### §I. Learning, visibly (finding 10), in 1c
- **A usual rate only changes when the user says yes.** "Save £X/day as your usual roofer rate?" Yes → `business_rates`. Without a yes it's a one-off edit, saved as a `quote_corrections` row, and the rate doesn't change.
- **The business's own ranges:**
  - A section counts only from a quote that is **accepted**, comparable (§A fields), and dated within 24 months.
  - Each quote counts once, keyed by its id. If it's un-accepted, edited or deleted, it's removed.
  - The range is shown from 3 such jobs onwards, over the last 10, leaving out any above 2× or below 0.5× the median.
- **Decline reason:** `/decline` gains an optional `reason` (price, timing, chose another, no response, other).
  - The next comparable quote's check reads "Your last 2 quotes like this were lost on price".
  - It doesn't change any figure automatically.
- **Spec creep, made checkable:**
  - The model tags each line with `requested_by`: either the phrase in the job description that line answers, or `standard_for_job`, when the library record's `scope_includes` lists that item.
  - A line with neither is flagged "not asked for".
  - A line whose library material is marked `premium` is flagged when a standard alternative exists.
  - The tags are the model's, and the warning says so.
- **Aria's read tools,** tenant-scoped and with grounding tests (North Star §8): `get_trade_profile`, `get_business_rates`, `get_supplier_prices`, `get_quote_checks`.
- **Tests:** a declined "save as usual", repeated status changes, a source quote that's edited or deleted, two businesses kept apart, and fewer than 3 jobs (no range shown).

### §J. Privacy of quotations (finding 4)
- **Mike's merchant quotations (D3):**
  - They stay in `~/Documents/BH-quote-research/merchant-quotes/`.
  - They're read by Claude Code in a local session (Anthropic) with Mike's consent of 28 Nov 2026. No other processor is used; they aren't uploaded to Business Hero or to any other provider.
  - The working extraction stays in the same folder.
  - **The repo gets only aggregated factors:** category, factor, number of lines (at least 3), and the date range. The data file has no free-text fields, so names, addresses, account numbers and quote numbers can't appear. A test checks the file against its schema, which contains no supplier name ("a regional builders' merchant").
  - The eval set uses the fixture of §A, not the quotations.
- **Customer uploads (1d):**
  - Files go to a private, tenant-scoped storage path (`<business_id>/supplier-uploads/<id>`).
  - The extraction call goes through `ai_text` to the providers already covered (P9).
  - Logs carry counts and ids, never line contents or file text.
- **Before confirmation:** the extracted lines live only on the `supplier_uploads` row, with status `pending`, visible only to that business. Nothing reaches `supplier_prices` until the user confirms.
- **Retention:**
  - Pending uploads, and their files, are deleted after 7 days.
  - A confirmed upload's file is kept until the user deletes it, and also goes when the business is deleted (MSG design §5.12).
- **Tests:** another business can't read a pending or confirmed upload (on PostgreSQL); logs carry no line text; and the citations shown on a customer's PDF never include supplier account details.

### §K. Delivery: four PRs, each a complete packet (findings 7, 11)

| PR | What | Risk | Builder → reviewer | Branch | Budget | Depends on |
|---|---|---|---|---|---|---|
| **1a** | The library (§A) and factors (§J). Loader, schema tests, and the roof fixture's comparable records | RED (customer-facing figures) | Claude → Codex reviews **every** source and figure | `ticket/QUOTE-1a-library` | M | Mike's quotations in the folder |
| **1b** | Migrations 054–056 with runbooks; the engine (§B, §F) wired into **both** entry points; the gate (§D); the cap (§E) | RED | Codex → Claude; **tests first, reviewed before code** | `ticket/QUOTE-1b-engine` | L | 1a merged; 054–056 applied |
| **1c** | Router move, images and search (§G); learning (§I); Aria's tools; the eval set | RED | Codex → Claude; tests first | `ticket/QUOTE-1c-models` | L | 1b |
| **1d** | Trade profile and onboarding questions (§H); supplier uploads (§J) | RED (privacy) | Codex → Claude; tests first | `ticket/QUOTE-1d-profile` | M | 1b (055 is already applied) |

- **Every step can ship on its own:**
  - After 1b, both entry points are fully checked and gated, using business rates, the library and UK or postcode-derived regions.
  - 1c and 1d add sources and learning; nothing is ever half-enforced.
  - Before 1d, the region comes from the business's postcode, or else UK-wide figures are used with that label.
- **Repair limit:** 3 cycles per PR, then escalate to Mike.
- **Verification for every PR:** `./check.sh full`, plus `scripts/rls-local.sh test` for 1b–1d.
- **Manual checks on staging:**
  - **1b:** draft the roof fixture's job from both the Quotes form and chat; confirm the warning or the in-range result; try to send it unacknowledged by each path; acknowledge; send.
  - **1c:** the same job with each provider first; a photo kept after a failover; the research cap hit on purpose.
  - **1d:** answer and decline the questions; upload a sample supplier quotation; confirm part of it; check another business can't see it.
- **The eval set (1c):**
  - Mike's EPDM case, with his remembered range as testimony, plus fixtures for at least groundworks and carpentry.
  - Run via "Test this model" (§1). Every model in the default chain must land in range, or warn, on every case.

### Definition of done (beyond docs/DEFINITION_OF_DONE.md)
- **The roof case:** the §A fixture returns lines whose £/m² is inside the comparable benchmark, or else a blocking warning names the range and its source. An over-£260/m² result can't reach a customer by any path in §D.
- No labour line carries the model's price. Each one uses rows 1–4 of the labour table, with its label, or blocks.
- Every material price shows its source, and the source's date where it has one.
- The engine's checks are tested with fixed data and no model. The models are tested by the eval set. Codex reviews each PR (RED).

### §L. Codex packet review 1: where each finding is answered

| Finding | Answer |
|---|---|
| 1 Server-side delivery gate | §D: one gate on every path, revision-bound acknowledgements, legacy handling, bypass, edit and concurrency tests |
| 2 Concurrency-safe cap | §E: a durable draft identity, an atomic reservation, worst-cost settlement, PostgreSQL tests; what "research" includes |
| 3 Comparable price basis | §A: required fields, the comparability rule, "not comparable", age rules, the roof fixture, Mike's range as testimony |
| 4 Quotation privacy | §J: processor, location, aggregate-only data, schema test, uploads' pending state, retention and tenant tests |
| 5 Resolution and arithmetic | §B: the labour and material tables, the factor order, conversion, zero overrides, markup, VAT, rounding, fixtures through save, reload and PDF |
| 6 Chat presents unchecked prices | §F: one engine for both paths, no-evidence lines have no number, grounding tests |
| 7 Persistence and PR order | §C migrations 054–056 with stable `line_key` and revisions; §K dependencies and each PR safe on its own |
| 8 Images and search adapters | §G in 1c, with payload tests; evidence corrected (`gpt-6.1-sol`) |
| 9 Trade-profile contract | §H: canonical table, trade test, vocabulary, job-region override, declined answers |
| 10 Learning and checks rules | §I: explicit confirmation, thresholds, outliers, idempotent outcomes, decline reasons, `requested_by` tags, Aria's tools |
| 11 Complete RED packet | §K: per-PR risk, builder and reviewer, branch, budget, dependencies, tests first, repair limit, verification and manual checks |
