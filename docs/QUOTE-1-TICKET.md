# QUOTE-1: an estimator that wins work (RED: prices customers act on), v3.3

**v2 (28 Nov 2026)** added Mike's decisions (D1–D5) and a contract answering Codex packet review 1. **v3.1 (30 Nov 2026)** added D6 and §M (living prices); **v3.2** answered Codex §M review 1 and **v3.3** answers §M review 2; §M review 3's remaining points were decided by Mike (§M.E: option (a), one final review), and §E.1 is decided (B) (`audits/QUOTE-1-CODEX-M-REVIEW-{1,2}.md`, mapped in §L). **v3** answers packet review 2 (`audits/QUOTE-1-CODEX-PACKET-REVIEW-{1,2}.md`; mappings in §L). **Where the intent sections and the contract differ, the contract governs.**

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

### D6. Prices that stay current, and an Aria that checks them (Mike, 30 Nov 2026)
- **Mike's ask:** "Aria can check, when required, typical costs for quoting, such as price per metre, materials cost adjustments when needed (the user uploading quotes, looking at inflation and so on). Whatever future-proofs this feature and keeps it relevant and not way off. Aria needs to be able to learn and remember … proactive, not a passive learner that's told what to do all the time."
- **What it means:** every price knows how old it is; an old price is brought forward by an official index, never left stale or silently changed; and Aria raises price problems itself, but a saved figure only changes on a yes (P4). Contract: §M.
- **What Mike's quotations show** (read locally on 30 Nov 2026; this repo holds only the qualitative findings and, later, §J-compliant category factors; figures stay in the local research notes, §J):
  - There are 9 distinct documents across November 2025 to October 2026. Most come from one builders' merchant; one is from a steel stockholder.
  - **The merchant's "list price" isn't a retail price.** Its line discounts vary so widely that a "% off list" figure says nothing about trade versus retail. A factor must compare the **net** price with the same product's public retail price at the time; that comparison is 1a research.
  - **The account type changes the net price** on the same goods, so a factor is a starting assumption, never a fact about any business.
  - **Prices move quickly.** Merchant quotations are valid for days, not months. That is why §M keeps a supplier's stated validity separate from how fresh its price is.
  - Some categories have fewer than §J's minimum of 3 lines, so they get no factor until more quotations are added.

## Contract (v3)

### §A. The benchmark library: comparable figures only
- **Where it lives:** `backend/data/quote_benchmarks/*.json`, versioned and loaded by `services/quote_library.py`. Its records are reference data, the same for every business. A JSON schema test rejects any record missing a field below.
- **Each record:**
  - **What it prices:** `id`, `version`, `trade`, `job_type`, `unit` (`m2`, `m`, `point`, `each`, `day`, `hour`, `hire_week`) and `category` (labour, material, equipment, all_in).
  - **The price basis:**
    - `basis`: one of `contractor_price`, `employee_pay`, `material_trade`, `material_retail`, `hire`;
    - `tax_basis`: one of `ex_vat`, `inc_vat_20`, `inc_vat_5`. **A source whose VAT treatment can't be established isn't admitted.**
  - **What it covers:**
    - `spec_key`, from a fixed vocabulary per job type (e.g. `flat_roof.epdm_1_2mm_bonded`, `flat_roof.grp`, `flat_roof.felt_torch_on`);
    - `scope_includes` and `scope_excludes`, as sets from a fixed per-job-type scope vocabulary (e.g. `strip_existing`, `new_deck`, `insulation`, `trims`, `waste_disposal`, `access_equipment`).
  - **Size and region:**
    - `size_band` (min and max quantity) and optional `minimum_charge`;
    - `region`: an ITL1 code or `UK`. A UK record may carry a `regional_factors` table, but only from a source that publishes factors for building work by ITL1 region; that source is cited, and the factor isn't extrapolated across trades it doesn't cover.
  - **The figures and their source:**
    - `low`, `typical` and `high`, in pence;
    - source title, publisher, URL, published date, accessed date and `confidence`.
- **How a figure is normalised:**
  - The source's own `tax_basis` converts it to ex-VAT: ÷1.20 for `inc_vat_20`, ÷1.05 for `inc_vat_5`.
  - The comparison is always made against the quote's **ex-VAT net**.
  - **The business's VAT registration never changes a source's figure.**
- **A section is comparable to a record only when every one of these holds:**
  1. trade, job_type, unit and spec_key are equal;
  2. `basis` is `contractor_price` (or `all_in` for a whole-job record);
  3. the section's scope includes every one of the record's `scope_includes` and none of its `scope_excludes`. **Every priced line in the section must be classified:** a line whose `scope_item` is in neither list is extra work, compared separately or not at all. Only the subtotal of lines inside the record's scope is compared. A fixture with extra work checks this (review 3, finding 5);
  4. the section's quantity is inside `size_band`;
  5. the record's region is the quote's job region, or the record is UK-wide with a published factor for that region.

  Otherwise there's **no comparison**. The check reads "No comparable benchmark: <first failing rule>".
- **Below the size band:**
  - With a `minimum_charge`, the only check is whether the section total is below that charge (a "possible missed minimum" warning).
  - Without one, there's no comparison.
- **Labour:** `employee_pay` is never a price or a benchmark. Only `contractor_price` records give typical day and hour rates.
- **Age:**
  - up to 24 months: used;
  - 24–48 months: used, with "figure from <year>" on its warning;
  - older: not used.
- **Mike's £130–180/m²** is testimony in the eval set (§K), never a library record.
- **Postcode areas to ITL1** (about 120 areas) ship in 1a. They give a region before onboarding asks for one (§H).
- **The roof fixture** (`backend/tests/fixtures/quote_roof_epdm.json`):
  - 20 m², single-storey extension, North West;
  - `spec_key` `flat_roof.epdm_1_2mm_bonded`;
  - scope: `strip_existing`, `new_deck`, `insulation`, `trims`, `waste_disposal`, `access_equipment`;
  - priced ex-VAT.
  
  1a must deliver at least one record comparable to it; otherwise the roof gate fails.
- **Numerical fixtures:**
  - an inc-VAT source normalised correctly for an unregistered business;
  - a spec or scope mismatch giving no comparison;
  - a UK record with and without a regional factor;
  - below band with and without a minimum charge;
  - stale and expired records.

### §B. Prices, markup and arithmetic
**`unit_cost` stays the selling price.** It's what the customer pays per unit, ex-VAT, and it's what the calculator uses today (`money.py:186–189`: quantity × unit_cost). `markup_amount` remains informational, as now (`quoting_api.py:77–78`).

- **New, on each line:**
  - `cost_basis` (pence per unit): what the business pays, for materials, equipment and subcontract;
  - `price_source`, `source_ref` and `price_missing`.
- **The engine sets selling prices once:**
  - **Materials and equipment:** `unit_cost = round_half_up(cost_basis × (1 + materials_markup/100), 2 dp)`.
  - **Subcontract:** the same formula, with `subcontract_markup`.
  - **Labour:** `unit_cost` is the resolved rate (a charge-out rate already includes margin), so `cost_basis` is empty and markup is 0.
  - **Markup amount:** `markup_amount = (unit_cost − cost_basis) × quantity`, stored as today.
- **Markup is applied exactly once.**
  - Reusing a past price (material row 3 below) takes that line's **`cost_basis`**, never its `unit_cost`, so margin never compounds.
  - Lines saved before 1b have no `cost_basis` and are **not** reused.
- **When the user edits a line:**
  - editing `unit_cost` sets `price_source=user` and leaves `cost_basis` as it was;
  - editing `cost_basis` recomputes `unit_cost`;
  - editing markup recomputes `unit_cost`.
- **Missing prices:**
  - A line whose price couldn't be resolved has `price_missing = true`. It is stored with `unit_cost` 0 because the calculator needs a number, but it's **displayed as "Price needed", never £0.00**.
  - The quote's total shows "incomplete".
  - The flag is cleared only by the user entering a price; an explicit 0 is allowed and labelled "zero price".
  - `_decimal_line_items` (`quoting_api.py:138`) and the frontend mapping (`QuotesPage.tsx:332`) carry `price_missing` through unchanged.
  - A test checks that no conversion turns a missing price into a deliverable 0.

**Labour rate** (the model's figure is always discarded), first that exists:

| # | Source | Label |
|---|---|---|
| 1 | The user's figure on this line (0 allowed) | Your figure |
| 2 | `business_rates` for the role, in the same unit | Your rate |
| 3 | `business_rates` in the other unit × or ÷ `hours_per_day` (Quote settings, default 8) | Your rate (converted) |
| 4 | The library's `contractor_price` for the role, in the job region | Typical for <region>: check |
| 5 | None | `price_missing` (an **error**, §D) |

**Material and equipment cost basis** (the model's figure is always discarded), first that exists:

| # | Source | Notes |
|---|---|---|
| 1 | The user's figure | |
| 2 | A matched `supplier_prices` row | Matched by the same item code, a remembered match the user confirmed (`supplier_matches`), or the same normalised description and unit. A pack converts only when both pack size and unit are known. Choosing between matches: the preferred supplier (`suppliers.preferred`); otherwise the cheapest dated within 90 days; otherwise the newest, labelled "may be out of date" |
| 3 | The `cost_basis` of the same item on the business's sent or accepted quotes within 12 months | Labelled with that quote |
| 4 | A library `material_trade` or `hire` price | "Typical trade price: check" |
| 5 | A library or researched `material_retail` price × the factor | "Estimated from retail: check", showing the factor |
| 6 | None | `price_missing` (an error) |

**Subcontract cost basis:**
1. the user's figure;
2. a confirmed subcontractor quotation (an upload, 1d);
3. the same subcontract item on the business's quotes within 12 months;
4. otherwise `price_missing`. There's no library row for subcontract.

**"Other" lines:**
1. the user's figure;
2. otherwise `price_missing`.

**The factor (trade ÷ retail, in (0, 1]),** first that exists:
1. the business's factor for that supplier;
2. the business's factor for the category;
3. the business's overall factor;
4. the library's category factor (D3);
5. none: the retail price is used unconverted, with a warning that it is probably above the trade price.

**VAT** comes only from `_quote_tax_context` (`:157`). Discounts work as today.

**Worked fixtures** go through save, reload, the PDF data (`:759`), **convert-to-invoice** (`:606–740`, which copies `unit_cost`), and the chat summary:
- a material with cost £100 and 20% markup: unit_cost £120, line £120, markup £20;
- labour: 2 days at £250;
- a missing price;
- a 0 entered by the user;
- a business that isn't VAT-registered.

### §C. Storage: migrations 054–056 (047–053 are the messenger's)
- **054 `quote_checks`:**
  - `quotes` gains `revision` (+1 on every update), `draft_id`, `job_region`, and `decline_reason` (price, timing, chose another, no response, other, or null).
  - `quote_line_items` gains:
    - `line_key` (a stable uuid, sent by the client and kept across the delete-and-reinsert at `update_quote` `:436–532`, generated when missing);
    - `cost_basis`, `price_source`, `source_ref` jsonb and `price_missing`;
    - `section_key` (the job section the line belongs to), `spec_key`, `scope_item` (one scope vocabulary item or null), and `requested_by`.
  - New `quote_check_results` (business_id, quote_id, revision, result jsonb with per-section comparability evidence, checked_at).
  - New `quote_issues` (id, business_id, quote_id, revision, severity `error`|`warning`, code, line_key, fingerprint, evidence jsonb, message, acknowledged_by, acknowledged_at, note).
  - `quote_settings` gains `materials_markup` (backfilled from `default_markup`), `subcontract_markup` (backfilled from `default_markup`) and `hours_per_day` (8).
- **055 `trade_pricing`:**
  - `business_rates` (business_id, role, unit, pence, confirmed_by, confirmed_at), **backfilled** from `quote_settings.labour_rates`. Existing records are `{role, daily_rate}` **in pounds** (`QuotesPage.tsx:74`, `quoting_api.py:1231`), so each becomes `(role, 'day', daily_rate × 100)`. A real-format fixture checks it: `{role: "Roofer", daily_rate: 250}` → 25,000 pence → still "£250/day", including in the rollback mirror (review 3, finding 2). The backfill is idempotent, and the runbook gives counts before and after.
  - `suppliers` (business_id, id, name, preferred).
  - `supplier_prices` (business_id, supplier_id, item_code, description, description_norm, unit, pack_size, pence, quoted_on, upload_id), plus §M M9's `as_of`, `price_category`, `valid_until`, `validity_source` and `reviewed_on`.
  - `supplier_matches` (business_id, description_norm, supplier_price_id, confirmed_by).
  - `business_price_factors` (business_id, scope, key, factor).
  - `quote_corrections` (business_id, quote_id, line_key, field, from, to, at).
  - `business_trade_profile` (business_id, region, trades text[], answered_at, declined_at).
  - `supplier_uploads` (business_id, id, kind `supplier`|`subcontractor`, status `pending`|`confirmed`|`discarded`, storage_path, extracted jsonb holding only §J's minimised fields, created_by, expires_at).
- **Rates have one owner.** From 1b, `business_rates` is canonical:
  - The Quote settings API reads it and writes it.
  - It also mirrors writes into `quote_settings.labour_rates`, so a code rollback still sees current rates. The mirror is removed in a later ticket.
  - **A test:** a business whose rates exist only in the old field before migration gets "Your rate" after it, never the library's.
- **056 `quote_research`:**
  - `quote_drafts` (business_id, id, created_by, created_at, research_cap_pence, reserved_pence, spent_pence, closed);
  - `quote_research_attempts` (business_id, id, draft_id, state `reserved`|`settled`, reserved_pence, spent_pence, created_at, settled_at).
- **Access (the 046 precedent, `046_inbox_reply_examples.sql:39–40`):**
  - Every new table does `REVOKE ALL … FROM PUBLIC, anon, authenticated, service_role` and enables RLS with **no client policies**. Only the backend reads and writes them, through the API's own authorisation.
  - New columns on existing tables are written only by the backend's endpoints.
  - Composite foreign keys go to `(business_id, id)` on real unique keys, checked on staging first (the 046 lesson).
- **Tests (local PostgreSQL, `scripts/rls-local.sh`):**
  - an `authenticated` client can't select, insert or update any new table directly, as the owner or as a non-owner in the **same** business;
  - `anon` can't either;
  - the backend's endpoints refuse staff;
  - **existing quote tables too** (review 3, finding 3): their member write policies (`028_baseline_live_state.sql:742`, `:754`) are verified on the live state, and a direct client write to a quote's lines, prices or `revision` either fails or makes the check stale, so the gate refuses it.
- **Deployment:** each migration is applied to staging and production, with its runbook, before the PR that uses it merges.

### §D. Errors, warnings and the delivery gate
- **Errors can't be overridden.** They block delivery until the quote is changed:
  - `price_missing` on any line;
  - inconsistent units or arithmetic (quantity × unit_cost ≠ line total, m² against m, duplicate lines, VAT or markup counted twice);
  - a check older than the current revision.
- **Warnings are the owner's to acknowledge:**
  - outside the comparable range, or below a minimum charge;
  - not asked for, or a premium material;
  - an estimated or retail-unconverted price;
  - a stale source;
  - lost on price before (§I).
- **The roof rule (P4: the owner decides):** an over-range result can reach a customer only after an owner has acknowledged a warning that names the range, its source and its date. It can never reach a customer unflagged.
- **The gate is `services/quote_gate.assert_deliverable(session, business_id, quote_id)`.**
  - It locks the quote row with `FOR UPDATE`.
  - It refuses with 409 when there's any error, an unacknowledged warning on the current revision, or a check that isn't for the current revision.
  - **Every delivery path calls it before any side effect:**
    - `/send` (`:551`), `/send-email` (`:840`), `/send-whatsapp` (`:950`);
    - `/convert-to-invoice` (`:606`), `/generate-pdf` (`:815`);
    - the messenger's export (MSG design §5.5).
  - A quote that can't be delivered still previews as a PDF, with "DRAFT: not checked" on every page, from a separate endpoint (`/preview-pdf`). The clean PDF only comes from `/generate-pdf` once the gate passes.
- **Scope:**
  - Every quote created or edited after 1b is deployed is checked on each save.
  - A quote from before then that hasn't been edited since is labelled "created before checks" and isn't blocked.
  - Its first edit brings it under the gate.
- **Acknowledgement:** `POST /v1/quotes/{id}/issues/{issue_id}/acknowledge` with `{revision}`.
  - Only an active owner may call it (`_is_active_owner`, as MSG-2).
  - It's refused with 409 unless `revision` is the current one, which covers a stale browser tab.
  - It's done under the same row lock.
- **The fingerprint** is the hash of the code, the line key, and **all of the warning's evidence**. For example:
  - the lines' description, quantity, unit, unit_cost, cost_basis and price_source;
  - `requested_by`, `spec_key` and the section's scope set;
  - the job region;
  - the benchmark's id and version;
  - the section's net.
  
  An acknowledgement carries to a new revision only when the fingerprint is identical. A change of scope, spec or region gives a new, unacknowledged warning.
- **Tests:**
  - each path called directly with an error and with an unacknowledged warning: **no side effect** (no email or WhatsApp call, no status change, no invoice, no clean PDF);
  - acknowledging every warning still leaves an error blocking;
  - a scope-only edit re-blocks;
  - an acknowledgement racing an edit, and a send racing an edit, on PostgreSQL;
  - a staff member's acknowledgement is refused;
  - a stale-revision acknowledgement is refused;
  - a legacy quote, and a legacy quote after its first edit.

### §E. The research cap
- **The identity:** generation (form or chat) creates a `quote_drafts` row first; the saved quote keeps its `draft_id`.
- **What counts:** search fees and the research calls' tokens, including search content billed as input. The drafting call doesn't count; it's under `quote` and `profit_guard`.
- **Each research attempt reserves its bounded cost first:**
  - `searches × fee + (request characters + searches × SEARCH_CONTENT_TOKENS) × p_in + output_limit × p_out`.
  - `p_in` and `p_out` are taken at the model's **higher** price tier where prices depend on context (`ai_costs.py:151–153`).
  - `searches` is 3, and **each adapter enforces it**: Anthropic's `max_uses`, OpenAI's `max_tool_calls`. A provider with no enforceable search limit isn't used for research.
  - `SEARCH_CONTENT_TOKENS` is a per-provider constant, measured on the eval set and set in `ai_costs`.
  - **Search content can't be bounded exactly**, so the cap is defined as: *no research attempt starts unless spent + reserved + its bound ≤ cap*. If an attempt's actual cost exceeds its bound, the excess is recorded accurately, the draft is `closed` to further research, and the overrun is logged for tuning `SEARCH_CONTENT_TOKENS`.
- **Reserve** (one transaction):
  - insert a `quote_research_attempts` row (`reserved`);
  - then `UPDATE quote_drafts SET reserved_pence = reserved_pence + :bound WHERE id = :d AND business_id = :b AND NOT closed AND spent_pence + reserved_pence + :bound <= research_cap_pence RETURNING id`;
  - if no row comes back, roll back: the line is "not researched: cap reached".
- **Settle exactly once:**
  - `UPDATE quote_research_attempts SET state='settled', spent_pence=:actual WHERE id=:a AND state='reserved' RETURNING reserved_pence`.
  - Only if a row comes back are the draft's counters moved, in the same transaction.
  - A timeout, cancel or unknown charge settles at the bound.
  - Attempts still `reserved` after 15 minutes are settled at their bound by the existing scheduler.
- **The cap** is 50p by default (D5), set on the admin page and copied onto each draft.
- **Tests (PostgreSQL):**
  - parallel attempts at the edge of the cap;
  - retries and fallbacks each reserving;
  - the same attempt settled twice (moves the counters once);
  - an overrun closing the draft;
  - the sweeper;
  - repeat research of a line;
  - an attempt too big for what's left.

### §E.1 How strict is the 50p cap? (review 3, finding 1): **Mike chose B on 30 Nov 2026**
Codex is right that §E's figure is an **estimate**. Web search returns pages whose length the providers don't let us cap exactly, so one research attempt can cost a little more than reserved. Mike's choice:

- **Option B (recommended): 50p is the admission limit.**
  - No research starts unless its estimate fits.
  - One attempt can overrun by a few pence; the overrun is recorded exactly, and research then stops for that quote.
  - The platform-wide `profit_guard` limits still apply on top.
  - It costs nothing extra to build.
- **Option A: 50p is a hard ceiling.**
  - Business Hero fetches search results itself, through a search API with a fixed fee per query.
  - It cuts the results to a fixed length before the model reads them, so every attempt has a true maximum.
  - That needs a new supplier, so a new processor, cost and terms, and roughly one more PR.

**Decided (30 Nov 2026): Option B.** 50p is the admission limit; a single attempt's overrun is recorded exactly and stops research for that quote. Option A is not built.

### §F. One engine for both entry points
- `services/quote_engine.price_and_check(session, business_id, draft) → (lines, totals, issues)`. Both `generate_ai_quote` and the chat quote tool call it.
- **The chat path:**
  - It shows only the engine's figures, with VAT from the business's tax context.
  - It reports what was drafted, e.g. "I've drafted it: £X + VAT so far; 2 prices needed, 3 estimates, 1 warning to check".
  - The old arithmetic and fixed 20% (`assistant_chat.py:234–254`) are removed.
- **A line without evidence has no number.** It shows "Price needed" (an error, §D).
- **Grounding tests:**
  - chat figures equal the engine's under stored rates, tax and sources;
  - no fixed 20%;
  - a "Price needed" line is never totalled as a price.

### §G. Models, images and research through the router (1c)
- `quote` and `quote_chat` move to `services/ai_text`.
- **1c adds to `ai_text`:**
  - **Images:** OpenAI `image_url` parts and Anthropic base64 `image` blocks, from today's `quoting_api.py:1242` input, preserved across fallbacks.
  - **Native web search with enforced limits (§E):** Anthropic's web search tool and OpenAI's search tool. Citations are parsed into `source_ref`, and search costs come from `ai_costs`.
- **Tests:** real payload shapes per provider, images kept after a failover, search limits present in every research request, citations stored, and costs recorded.

### §H. The trade profile (1d)
- **Storage:** `business_trade_profile` (§C).
- **`industry` keeps its current role:** `feature_flags.industry` wins over `quote_settings.industry` (`quoting_api.py:1165`). It only decides whether to ask the questions.
  - A business counts as a trade if its industry is in `TRADE_INDUSTRIES`. That's one constant, `construction`, `trades`, `roofing`, `building`, `electrical` and `plumbing`, checked against the wizard's and Quotes page's options at build time.
- **Trades** come from a fixed list (several allowed): roofing, groundworks, carpentry, plastering, bricklaying, electrical, plumbing, decorating, general_building or other.
- **Region:** an ITL1 code, suggested from the business postcode (§A's table).
- **Each quote's `job_region`** starts as the profile's region, and can be changed on that quote.
- **Before 1d, or if declined:** the region comes from the postcode table; with no postcode, UK-wide figures are used, labelled "UK figures: set your region for closer ones". A declined answer is asked once more, at the next quote.
- **Tests:** conflicting industry values, several trades, a job outside the home region, a declined answer, and no postcode.

### §I. Learning, visibly (1c)
- **Usual rates change only on a yes.** Aria asks: "Save £X/day as your usual roofer rate?"
  - Yes → `business_rates`.
  - No answer, or no, → a `quote_corrections` row only.
- **The business's own range for a comparable section** (§A rules, by section):
  - It counts accepted quotes only, within 24 months. Each quote counts once, keyed by its id, and comes out again if it's un-accepted, edited or deleted.
  - It takes the last 10, then removes any outside 0.5×–2× of their median.
  - **It's shown only if at least 3 remain after that.**
- **Decline reason:** `/decline` takes an optional `reason`.
  - The warning "2 of your last 4 comparable quotes were declined on price" appears only when at least 2 comparable quotes within 12 months have `decline_reason = 'price'`; it states the true counts.
  - No figure changes automatically.
- **Checking "asked for":** a line's `requested_by` is checked, not trusted. It's accepted only if:
  - it's a phrase that occurs in the job description (normalised for case and spaces); or
  - it's `standard_for_job` with a `scope_item` in the comparable record's `scope_includes`.
  
  Anything else is "not asked for". A `premium`-marked library material is flagged when the record lists a standard alternative.
- **Tests:** a declined "save as usual", repeated status changes, edited or deleted source quotes, two businesses kept apart, 3 jobs filtered down to 2 (no range), the loss statement with 1 versus 2 qualifying quotes, and a fabricated `requested_by`.

### §J. Privacy of quotations
- **Mike's merchant quotations (1a):**
  - They stay in `~/Documents/BH-quote-research/merchant-quotes/`.
  - They're read only by Claude Code in a local session (Anthropic), with Mike's consent of 28 Nov 2026, and aren't uploaded anywhere else.
  - The repo gets only aggregated factors (category, factor, line count ≥ 3, date range). The file's schema has no free-text field and no supplier name; a test enforces it.
- **Customer uploads (1d):**
  - **Processors:** 1d creates `docs/PROCESSORS.md`, naming each provider that may receive upload content (OpenAI and Anthropic, as configured on the admin page) with a link to its API data terms. **Mike confirms the list before 1d merges.**
    - The extraction task's chain contains only listed providers.
    - Fallbacks never leave the list.
    - Extraction calls never carry search tools.
  - **Minimisation before sending:**
    - For a PDF with a text layer, the text is extracted locally. Lines matching account-detail patterns (sort code, account number, IBAN, "Account No.") are removed before the call.
    - Images are sent whole, and the upload screen says which provider reads them.
    - `PROCESSORS.md` also records each provider's **own** retention of API inputs (including whole images) and the settings that apply to our account (review 3, finding 4).
  - **What's kept:** extraction returns, and stores, only item, item code, unit, pack size, price, supplier name, date, and validity (`valid_until`, `validity_source`, §M M6) (schema-enforced on `supplier_uploads.extracted`).
  - **Before confirmation:** pending lines live only on that row, visible only through that business's API. Nothing reaches `supplier_prices` until the user confirms.
  - **Retention:**
    - Pending uploads are deleted after 7 days.
    - On confirmation the original file is deleted, unless the user ticks "keep a copy". A kept copy is deleted with the business (MSG §5.12) or when the user deletes it.
  - **Logs** carry counts and ids only.
  - **Tests:**
    - an outbound payload snapshot per provider, with redaction applied;
    - fallbacks stay on the list;
    - another business can't read a pending or confirmed upload (PostgreSQL);
    - logs carry no line text;
    - customer-facing citations never include supplier account details.

### §M. Living prices: dated, indexed, checked by Aria (D6; v3.2 answers §M review 1)
**The rules in brief:**
- An old **cost** is brought forward by an official materials index. It's labelled, and never compounded.
- A **saved quote is never silently repriced.** If its evidence changes, it has to be checked again before it's sent.
- Aria raises price problems herself. A figure only changes when an owner says yes to the exact value shown.

**M1. What can be uplifted, and when.** Ages are measured from the evidence's `as_of` date to the check date. There's one table; where it differs from §A's age rules, this table governs uplift and §A still governs comparability.

| Evidence (§B tier) | Used as it is | Uplifted by the index | Not used |
|---|---|---|---|
| The user's figure on this line (all tiers 1) | always | **never** | never |
| A supplier price (material tier 2) | up to 30 days | 31 days to 24 months | over 24 months |
| A past quote's `cost_basis` (material tier 3) | up to 90 days | 91 days to 12 months (tier 3's own limit) | over 12 months |
| A library `material_trade`, `hire` or `material_retail` record (tiers 4–5) | up to 12 months | 12 to 48 months (keeping §A's "figure from <year>" after 24) | over 48 months |
| Labour rates (yours or the library's), subcontract, "other" | as §B | **never**: the index measures materials, not pay or charge-out rates | as §B |
| Library `contractor_price` and `all_in` ranges, used for the §A comparison | as §A | **never** (the same reason) | as §A |

- **What's multiplied:** the line's **original cost basis, before markup**. `uplifted_cost = round_half_up(original_pence × I(latest) ÷ I(as_of month))`. Then §B's markup is applied once: `unit_cost = uplifted_cost × (1 + markup)`.
- **Provenance is immutable.** `source_ref` stores `original_pence`, `as_of`, the series, both index months, both index values and the index release id.
  - Reusing a past line as tier 3 reads its `original_pence` and `as_of`, **never its uplifted figure**, so uplift never compounds.
- **Stale evidence is kept, not skipped.** An uplifted tier-2 price still beats tier 3 and below.
  - A tier is skipped only when its evidence is in the "not used" column.
  - Research (1c) is considered only after every tier in the table has nothing usable.
- **Labels and warnings:**
  - An uplifted line reads "£X (Apr 2026 price, +4.1% timber index since): estimate".
  - It raises the existing "estimated price" **warning** (§D) and counts toward the chat summary's estimates (§F).
- **The uplift switch:** a business can turn uplift off in Quote settings. Old evidence is then used unchanged, with a "may be out of date" warning.
- **Series mapping:** each `price_category` maps to at most one DBT series (fixed in 1a and Codex-reviewed). An unmapped category is never uplifted; it gets "may be out of date".
- **The index must be current.** If the latest approved index month is more than 4 months before the check date, uplift is suspended. Lines show "may be out of date", and the platform admin is alerted (M4).

- **Edits make a new provenance version.** When a user edits a line's cost basis, it becomes tier 1 ("your figure, edited <date>") with `original_pence` equal to the new figure and `as_of` equal to the edit date.
  - The previous provenance stays in `quote_corrections` for audit.
  - A later reuse as tier 3 reads the line's **current** provenance, so £100 edited to £150 is reused as £150 from the edit date.
- **A missing index month:** if `I(as_of month)` is missing, the nearest earlier month within 3 months is used and named on the line. Otherwise there's no uplift, and the line shows "may be out of date".
- **Numerical fixtures** go through markup, invoice conversion and the chat summary:
  - £100 cost, index 110→121, 20% markup: cost £110.00, unit_cost £132.00;
  - the same line reused twice: still £110.00, never £121.00;
  - an edit from £100 to £150, then reuse;
  - a retail × factor line, where uplift applies to the retail price before the factor;
  - a user's 0, which is never uplifted;
  - a missing index month, within 3 months and beyond.

**M2. The index (data in 1a, refresh in 1e).**
- **The source:** DBT's monthly *Building materials and components statistics*, specifically the construction material price indices. These are accredited official statistics under the Open Government Licence ([release](https://www.gov.uk/government/statistics/building-materials-and-components-statistics-october-2026)).
  - DBT advises the indices rest on few quotes and shouldn't be relied on for long-term contracts. The uplift's horizon is bounded (M1), and it's always an estimate.
  - **There's no labour series.** The ONS earnings proxy in v3.1 is withdrawn: pay isn't charge-out (§A).
- **The baseline in 1a:** `backend/data/quote_benchmarks/indices.json`, a reviewed file of series id, `price_category`, month, value, release, URL and accessed date.
- **Which index the engine uses:**
  - the newest **approved** release in `quote_index_releases` (1e), when it's newer than the file;
  - otherwise the file.

**M3. Saved quotes, evidence versions and the gate (1b).**
- **Every evidence source carries a `version`,** raised on any change:
  - `supplier_prices` rows (a correction, deletion or recomputed current price, M5);
  - `business_rates` rows;
  - the single-row `quote_index_state`: the release in use, plus whether uplift is suspended;
  - the business's uplift switch in `quote_settings`.
- **What a check records:** its **evidence snapshot**, per line: each source's id and version, `valid_until` and its state at the check (valid, expired or unknown), and the M1 column it fell in. The snapshot is part of the §D fingerprint.
- **The gate refuses only changes since the check, never states.** Under its lock (below), `assert_deliverable` refuses with 409 "Prices need re-checking" when any of these holds:
  1. a recorded version differs from the current one;
  2. a supplier price recorded as **valid** has since passed its `valid_until`;
  3. a line has crossed an M1 column since the check, including the index becoming suspended (M1's 4-month rule).
  
  **An expiry already seen at the check doesn't block.** Re-checking an expired price that the owner keeps records it as expired. It carries an "expired supplier price" estimate warning, which the owner acknowledges, and delivery then proceeds. Unknown validity never blocks.
- **Recovering from a refusal:**
  - The owner reopens the quote, and the engine re-checks it, showing changed figures as **suggested changes**, line by line.
  - Keeping or accepting each one is a save, so it makes a new revision, and its warnings come up unacknowledged.
  - **The stored lines are never changed without that save.**
- **Locking protocol** (one order everywhere, so there's no deadlock):
  - **The gate:**
    - takes the quote row `FOR UPDATE`;
    - then takes the snapshot's evidence rows `FOR SHARE`, ordered by table then id;
    - then the `quote_index_state` row `FOR SHARE`.
  - **Evidence writers** (index promotion, observation corrections and deletions, rate edits, the uplift switch) take only their own rows `FOR UPDATE`, never a quote. So:
    - a writer that commits first is seen by the gate;
    - a writer that starts after the gate waits until delivery commits.
  - **Gate validation, the issued snapshot (below) and the status change are one transaction.** The external side effect sends the issued revision's own content.
- **Issued revisions are frozen.**
  - The first successful `/send`, `/send-email` or `/send-whatsapp` records `issued_revision` and its snapshot.
  - **Reproducing that exact revision** (`/generate-pdf`, `/convert-to-invoice`, a re-send) checks only that the quote is still at `issued_revision`. Evidence changes after issue never block it, and conversion keeps the issued figures (`quoting_api.py:630`).
  - **Editing a sent quote** creates a new revision, checked and gated as normal (§D scope).
  - Quotes from before 1b keep §D's "created before checks" rule.
- **Tests (PostgreSQL where marked):**
  - per §D path: an index promotion, supplier correction or rate edit committed **before** the gate → refused, no side effect;
  - the same committed **after** the gate's transaction (PostgreSQL) → the delivery stands and the issued revision reproduces unchanged;
  - an expired price through re-check → keep → acknowledge → send;
  - unknown validity never blocks;
  - a valid price crossing its expiry after the check → refused;
  - the 4-month index suspension crossed after the check;
  - convert-to-invoice and the clean PDF of an issued revision after an index change;
  - editing a sent quote → new revision gated;
  - a writer and the gate racing (PostgreSQL, both orders).

**M4. Keeping the index current (1e).**
- **Finding releases:**
  - **Every day** (not only on certain dates), the job reads the GOV.UK Content API for the statistics collection. That's a JSON listing of publications with their published dates.
  - It fetches any publication it hasn't stored, so a missed day, a late publication or a restart is caught up by the next run.
  - **Weekly,** it re-fetches the two newest publications. A changed checksum means a **corrected** release.
- **Release identity:**
  - Each fetched file is an immutable release: `(publication URL, file checksum)` gives the id. It records `data_month` (the latest month in its data), `published_on` and `fetched_at`.
  - **Order:** `data_month`, then `published_on`, then `fetched_at`. A corrected release for the same month therefore comes after the original.
  - **The file or the database:** the 1a file is a release too, with its own `data_month`. An approved database release is used when it's ordered at or after the file's.
- **States:** `candidate`, `invalid`, `held`, `approved`, `rejected`.
  - **`invalid` is final and can't be approved:**
    - a parse error;
    - any value not finite or not positive;
    - any mapped series missing;
    - fewer than 24 months of history before `data_month`.
  - **`held`:** valid but unusual (a series moving more than 10% on the month, or an earlier month revised by more than 2%). A platform admin approves or rejects it (`require_platform_admin`, idempotent).
  - **Otherwise** it's approved automatically.
  - **Promotion is one transaction.** It updates `quote_index_state` (`FOR UPDATE`, raising its version, M3) to the newest approved release. A rejected release can be replaced by a later corrected one.
  - **Releases are used whole.** Each uplifted line records its release id.
- **Running the job:**
  - It runs in a worker thread (`asyncio.to_thread`), never on the event loop (`briefing_scheduler.py:207`).
  - A PostgreSQL advisory lock stops two runs at once.
  - Fetching is HTTPS only, to `www.gov.uk` and `assets.publishing.service.gov.uk`, including redirects, with at most 3 redirects.
  - Timeouts: 10 s to connect, 30 s to read. Downloads are capped at 10 MB.
  - Parsing is read-only, with limits on sheets, rows and cells.
  - No business data is ever sent.
- **Recovery (review 3, finding 4, folded in):**
  - Every run first resumes any release still `candidate`, whatever its age and whether or not it was just discovered.
  - Operational failures (a timeout, a network error, a crash) leave a release `candidate` with an attempt count and the last error, to be retried. Only structural failures make it `invalid`.
  - Approval and promotion are idempotent: re-running either on a release already in that state changes nothing.
  - **Tests:** a crash after the candidate is stored and before validation; a crash before promotion; an unfinished release older than the newest two.
- **Staleness:** M1's 4-month rule suspends uplift, and the admin is alerted.
- **Tests:**
  - a restart after the 20th;
  - a publication that appears late;
  - a corrected same-month release ordered after the original;
  - rejection followed by a replacement;
  - approval refused for invalid releases (a missing series, too little history, a zero value);
  - promotion raises the state's version;
  - timeout, oversized and malformed input;
  - an off-list redirect;
  - two runs at once, and two approvals at once.

**M5. Price history, and the business's own trend (1e).**
- **Storage:** `price_observations` (057).
  - **Fields:** business_id, id, supplier_id, `item_key` (the §B match key), unit, pack_size, `pence` (cost per unit, ex-VAT, normalised by §B's pack rule), `observed_on`, `valid_until`, `validity_source`, `source_kind` (upload, csv, manual or quote_line), source_id, `created_at`, `deleted_at` and created_by.
  - **Duplicates:** an observation is unique on `(business, supplier, item_key, unit, pack_size, observed_on, pence, source_kind, source_id)`, so re-importing the same quotation is idempotent.
- **The current price is always recomputed.**
  - After every insert, correction or deletion, in the same transaction, the matching `supplier_prices` row is set from the non-deleted observation with the greatest `(observed_on, created_at, id)`, and its `version` is raised (M3). An older quotation imported after a newer one doesn't replace it.
  - **When no observation is left,** the `supplier_prices` row and its `supplier_matches` are deleted, so pricing falls to the next §B tier.
  - **Backfill:** one observation per existing `supplier_prices` row.
  - **Rollback:** `supplier_prices` stays canonical and the old code still reads it, so only the history is lost.
- **The own trend is information, never a price.** It's shown only when there are 2 or more non-deleted observations with the **same key**, at least 30 days apart, within 24 months.
  - **The two ends:** the earliest and latest `observed_on`. Same-day duplicates count once (the newest).
  - **The statement:** "£X on <date> → £Y on <date>". The "+Z%" is left out when £X is 0.
  - **Never combined:** observations from different suppliers, keys, units or pack sizes.
- **Visible and editable (P5):** Quote settings lists each item's history, and the owner can correct or delete an observation. A correction is a new observation that marks the old one deleted, so the recompute above applies.
- **Tests:**
  - out-of-order imports;
  - a duplicate import;
  - a correction;
  - deleting the last observation (the next tier takes over);
  - a zero start;
  - different packs, suppliers and units never combined;
  - 1 observation versus 2;
  - the backfill counts;
  - rollback reading `supplier_prices`;
  - another business's observations never read (PostgreSQL).

**M6. Supplier validity (1b, 1d).**
- **Storage:** `supplier_prices` and the observations gain `valid_until` (date or null) and `validity_source` (`stated` or `unknown`).
  - §J's extraction allowlist gains these two fields, and the CSV import gains an optional column.
  - A manual entry may set them.
- **Validity isn't freshness.** A price can be recent but past its validity, or old but with no validity known.
- **Aria's "your supplier's prices expired" nudge fires only when `valid_until` is known.** Unknown validity never produces an expiry claim.
- **Tests:**
  - a quotation that's recent but expired;
  - unknown validity;
  - supplier validity ending before or after the customer quote's.

**M7. Proactive Aria, with the owner deciding (1e).**
- **Nudges are stored rows** in `aria_nudges` (057): business_id, id, topic, subject key, an `evidence` snapshot of row ids and values, `evidence_rev`, state (`open`, `done` or `dismissed`), created_at and acted_by.
  - The text is rendered from that evidence, never written by a model.
  - **Limits:** one open nudge per topic per subject; one new nudge per topic per business per 7 days.
  - **Muting:** "Don't remind me" stores a mute in `aria_nudge_mutes` (business_id, topic, until), for 90 days by default. It's listed and removable in Quote settings.
- **Topics:**
  - an old price uplifted on a draft;
  - a supplier price past its known validity (M6);
  - a usual rate not reviewed for 12 months;
  - the largest index moves in the business's categories;
  - the own-trend statement (M5);
  - a range statement, only under §I's rules unchanged (at least 3 comparable accepted quotes after filtering, true counts).
- **Where they appear:**
  - on a draft quote (1e, with no other dependency);
  - in the morning brief and the messenger, when those exist.
- **Actions are owner-only** (`_is_active_owner`) and idempotent per `(nudge id, action)`.
  - Each action re-reads the versions of its evidence rows and refuses with "this has changed" if they differ from the nudge's `evidence_rev`.
  - **No action ever saves a derived figure** (an uplifted estimate, an index figure, a trend). Each topic allows only these:

  | Topic | Actions and what they write |
  |---|---|
  | Old price uplifted on a draft | **Enter today's price**: the owner types a value, which becomes a `manual` observation with today's date (M5). **Upload a quote** opens §J. **Keep**: nothing written; the nudge is closed |
  | Supplier price past its known validity | the same three |
  | Usual rate not reviewed for 12 months | **Update**: the owner types the new rate into `business_rates` (version raised). **Keep**: sets `reviewed_on`, without freshening any price |
  | Index moves, own trend, range | information only: **Dismiss** |

- **Nudge records are kept to a minimum (P5):**
  - Closed and dismissed nudges are deleted after 90 days.
  - The owner can delete any nudge or mute in Quote settings.
  - Deleting an observation or rate deletes the open nudges that cite it, in the same transaction.
- **Aria's read tools** are tenant-scoped and read-only:
  - `get_price_history` (M5);
  - `get_price_nudges` (open nudges and mutes);
  - `get_index_status` (the release in use, its month, and whether it's suspended).
  
  Every statement she makes about prices must come from these tools or the §B evidence.
- **Tests:**
  - staff can't act on a nudge (403);
  - a stale nudge after the evidence changed;
  - a duplicate action;
  - the rate limit and mutes;
  - another business's nudges are never visible (PostgreSQL);
  - nudge text equals what's rendered from the stored evidence;
  - "keep" doesn't freshen the price.

**M8. When Aria researches (1c).**
- **Only material and equipment lines** are researched, and only when no M1 tier has usable evidence.
- Labour, subcontract and "other" lines are never researched. They follow §B, ending in `price_missing`.
- **A re-check (M3) uses the quote's existing `draft_id`** and its reservation ledger, so the research cap covers the quote's whole life.
- §E.1's approval still applies.
- **Tests:**
  - the cap is reached across a re-check;
  - uplift is switched off and the evidence is old (research isn't triggered for evidence still in a "used" or "uplifted" column);
  - labour is never researched.

### §M.E Mike's decision (§M review 3; repair cycles exhausted)
Codex's review 3 resolved most of reviews 1 and 2. Four points remain, all about **what happens when two things happen at once, or after a quote has been sent**. They concern 1b and 1e only. **1a (the price library) doesn't depend on any of them.**

1. **When a quote counts as "issued"** (finding 1).
   - Today, a draft can be turned into a PDF or invoice without being sent, and a quote that's sent, edited and re-sent needs its own frozen copy each time.
   - **Proposed rule:** every customer-facing action (send, email, WhatsApp, clean PDF, convert to invoice, messenger export) is an "issue" that freezes that revision. Only a revision that was actually delivered, or whose PDF was actually produced, counts. A failed send freezes nothing, and a retry issues again.
2. **Checking and acting on a consistent view of prices** (finding 2).
   - **Proposed rule:** the check reads its evidence under the same `FOR SHARE` locks as the gate, and saves the check in that same transaction. A nudge action validates and saves in one transaction under the same lock order. A recorded source that's missing fails validation.
3. **Two price imports at the same moment** (finding 3).
   - **Proposed rule:** a PostgreSQL advisory lock keyed on (business, supplier, item key, unit, pack size) is taken before any observation change, then the winner is recomputed. A multi-item import takes its locks in sorted key order.
4. **Correcting a price that's already been corrected** (finding 5).
   - **Proposed rule:** separate *which source line* an observation came from (unique) from *which revision* of it this is (a revision number). A correction adds a revision; a replay of the same import is a no-op.

**Decided (30 Nov 2026): option (a).** The four rules above are part of the contract (they bind M3, M5 and M7 and govern wherever those sections are less specific). Mike approved **one further Codex review** (§M review 4) of these rules; it is the last. If it still requests changes, the remaining points go back to Mike; no fifth cycle.

**§M review 4 (`audits/QUOTE-1-CODEX-M-REVIEW-4.md`, 1 Dec 2026): REQUEST CHANGES, back to Mike; resolved by his choice (a) below.** Rule 4 is resolved. Three gaps remain, each with the fix Codex specifies:
- **P1, issuing:** keep **every** issued revision's snapshot (not one), say how a revision is selected for reproduction, and define success/failure when a provider accepts a send but the reply times out (a retry must not send twice).
- **P1, locks:** one combined lock order covering the import advisory lock, evidence rows and nudge actions. As written, a nudge and an import can deadlock.
- **P2, corrections:** a correction that moves an observation from one item key to another locks **both** keys in sorted order, then recomputes both.

These affect 1b (issuing) and 1e (imports, nudges). **1a (the price library) is unaffected.**

**Decided (1 Dec 2026): Mike chose (a).** Codex's three fixes are written into the contract below (§M.F), with no further plan review. They're enforced where the code is: the **1b and 1e test reviews** must show a test for each scenario in §M.F before any implementation is written.

### §M.F Review 4 fixes (part of the contract; they override M3, M5, M7 and M9 where those are less specific)

**F1. Issuing: every issued revision is kept, and a send is never repeated by accident (1b).**
- **Storage (migration 054, replacing the two `quotes` columns in M9):**
  - `quote_revision_snapshots` (business_id, quote_id, revision, snapshot jsonb, created_at). Primary key (business_id, quote_id, revision). Rows are **never updated or deleted**.
  - `quote_deliveries` (business_id, id, quote_id, revision, channel, idempotency_key unique, state, provider_ref, created_at, resolved_at). `state` is one of `pending`, `sent`, `failed`, `unknown`.
  - `quotes.issued_revision` stays, as a pointer to the **latest** issued revision.
- **When a revision counts as issued:** it has at least one delivery in `sent` or `unknown`. A snapshot whose deliveries all `failed` freezes nothing, and the revision stays editable.
- **An external send (email, WhatsApp, messenger, `/send`) takes three steps:**
  1. **One transaction:** the gate (M3), then the snapshot row (inserted if it's not already there), then a `pending` delivery with a fresh idempotency key. Commit.
  2. **The provider call,** outside the transaction. It sends the snapshot's content and passes the idempotency key wherever the provider supports one.
  3. **One transaction:** the delivery becomes `sent` (the provider accepted it), `failed` (the provider refused it explicitly) or `unknown` (a timeout or dropped connection after the request left). `sent` and `unknown` move `issued_revision` and the quote's status.
- **Retries:**
  - A `failed` delivery can be retried freely. That's a new delivery, gated again.
  - An `unknown` delivery is **never retried automatically.**
    - Where the provider honours idempotency keys, a retry reuses the **same key and delivery row**, so the provider de-duplicates it.
    - Where it doesn't, the owner sees "This may already have reached the customer" and must confirm. That confirmed re-send is a new delivery.
  - A `pending` delivery older than 15 minutes (a crash between steps 1 and 3) becomes `unknown` under the same rule.
- **Local actions** (clean PDF, convert to invoice) are one transaction: the gate, the snapshot, a `sent` delivery and the action itself. If the PDF or invoice fails, the whole transaction rolls back and nothing is frozen.
- **Choosing which revision to reproduce:**
  - `/generate-pdf`, `/convert-to-invoice` and a re-send take an optional `revision`. The default is `issued_revision` (the latest issued).
  - Only issued revisions can be reproduced. Each one is rebuilt from **its own snapshot** and is never blocked by later evidence.
  - Converting a revision that's been superseded needs explicit confirmation ("Revision 1 was replaced by revision 2 on <date>").
- **Tests (PostgreSQL):**
  - Issue revision 1, edit it, then issue revision 2. Reproduce each one, and check the output is identical to its own snapshot. The default reproduces revision 2.
  - The provider accepts and then times out → `unknown`, and the revision is issued. A retry reuses the key, so the provider is called once with that key. With no idempotency support, the re-send needs confirmation.
  - The provider refuses → `failed`, and nothing is frozen. The retry is gated and issued as normal.
  - A crash after step 1 → `unknown` after 15 minutes.
  - A failed PDF → rollback, with no snapshot and no delivery.

**F2. One lock order for everything (1b and 1e).** Locks are taken in the level order below, and in sorted order within a level. **No transaction takes a lower level after a higher one.**

| Level | Lock | Taken by |
|---|---|---|
| 1 | `pg_advisory_xact_lock` per price key (business, supplier, item key, unit, pack size), all of a transaction's keys in sorted order | anything that inserts, corrects, moves or deletes an observation: imports, corrections, a nudge's "Update" or "Enter today's price" |
| 2 | The quote row, `FOR UPDATE` | the gate (M3) |
| 3 | Evidence rows (`business_rates`, `supplier_prices`, `price_observations`), ordered by table then id: `FOR SHARE` to read, `FOR UPDATE` to write | the gate, checks, nudge validation, evidence writers |
| 4 | `quote_index_state`: `FOR SHARE` to read, `FOR UPDATE` to promote | the gate, checks, index promotion |
| 5 | The nudge row, `FOR UPDATE` | nudge actions and mutes |

- **Keys are found first and locked second.**
  - A transaction works out its key set with an unlocked read, then takes the level-1 locks, then re-reads under the lock.
  - If the key set has changed, it rolls back and starts again (at most 3 times, then a "please try again" error).
- **A nudge action** therefore takes its advisory locks *before* any evidence row. That's the deadlock in Codex's scenario, and it can no longer happen.
- **Safety net:** a PostgreSQL deadlock or serialization error (40P01 or 40001) is retried at most 3 times, and logged. **The tests require zero retries** in the scenarios below.
- **Tests (PostgreSQL, both orders):**
  - Codex's interleaving: a nudge's "Enter today's price" against an import of the same key;
  - the gate against an import;
  - a check against an index promotion;
  - two multi-item imports with overlapping keys in opposite orders.

**F3. A correction that moves an observation to another key (1e).**
- Moving an observation from key A to key B (a different pack size, unit or item) takes the level-1 locks on **both A and B, in sorted order**, before it changes anything. It then **recomputes the canonical price for both**.
- Deleting an observation locks and recomputes its key. A replay is still a no-op (§M.E rule 4).
- **Tests (PostgreSQL):**
  - Move A → B while an import updates A. A's and B's canonical prices are both correct afterwards, whichever transaction commits first.
  - Move A → B → A: the revision history is kept, and both canonical prices are correct.

**M9. Storage summary.**
- **1b, migration 054:** `quotes` gains `issued_revision` (the latest issued); new tables `quote_revision_snapshots` (every issued revision, never changed) and `quote_deliveries` (each attempt, with idempotency key and state). See §M.F F1.
- **1b, migration 055:**
  - `as_of`, `price_category`, `valid_until`, `validity_source`, `reviewed_on` and `version` on `business_rates` and `supplier_prices`, where each applies;
  - the single-row, platform-level `quote_index_state`: in-use release id, suspended, version. It starts pointing at the 1a file;
  - the uplift switch, with a version, in `quote_settings`.
- **1e, migration 057 (RED):** `quote_index_releases` (platform-level, with M4's states), `price_observations`, `aria_nudges` and `aria_nudge_mutes`.
  - Access follows §C: REVOKE ALL, RLS with no client policies.
  - Composite keys go to `(business_id, id)`.
  - A runbook covers the backfill counts, rollback and the staging rehearsal.
  - Grant and RLS checks run with `scripts/rls-local.sh`.

### §K. Delivery: five PRs

| PR | What | Risk | Builder → reviewer | Branch | Budget | Depends on |
|---|---|---|---|---|---|---|
| **1a** | The library (§A), postcode→ITL1 table, factors (§J), loader and schema tests, records comparable to the roof fixture | RED | Claude → **Codex** reviews every source and figure | `ticket/QUOTE-1a-library` | M | Mike's quotations in the folder |
| **1b** | Migrations 054–056 with runbooks; the engine (§B, §F) wired into **both** entry points; errors, warnings and the gate (§D); the cap (§E) on any research call; uplift, evidence versions and supplier validity (§M M1, M3, M6); CSV supplier-price import; Aria's tools for data that 1b adds: `get_quote_checks`, `get_business_rates`, `get_supplier_prices` | RED | Codex → **Claude**; tests first, reviewed before code | `ticket/QUOTE-1b-engine` | L | 1a merged; 054–056 applied |
| **1c** | The router move, images and search (§G); learning (§I); the eval set | RED | Codex → **Claude**; tests first | `ticket/QUOTE-1c-models` | L | 1b |
| **1d** | Trade profile and questions (§H), with `get_trade_profile`; supplier and subcontractor uploads (§J); `docs/PROCESSORS.md` | RED (privacy) | Codex → **Claude**; tests first | `ticket/QUOTE-1d-profile` | M | **1c** (images); Mike confirms PROCESSORS.md |
| **1e** | Living prices (§M): migration 057, the monthly index refresh with admin hold (M4), price history and own-trend statements (M5), nudges and their actions and tools (M7) | RED (prices, migration) | Codex → **Claude**; tests first | `ticket/QUOTE-1e-living-prices` | M | 1d; 057 applied; the morning brief and messenger only for those surfaces |

- **Every step can ship on its own.**
  - After 1b, both entry points are fully checked and gated. They use business rates, supplier prices typed in or imported by CSV, the library, and the postcode region or the UK-wide figures.
  - No PR exposes a quote path that isn't enforced.
- **Repair limit:** 3 cycles per PR, then Mike.
- **Verification for every PR:** `./check.sh full`, plus `scripts/rls-local.sh test` for 1b–1e.
- **Manual checks on staging:**
  - **1b:** the roof fixture's job from the form and from chat; the warning or in-range result; delivery tried by each path with an error and with an unacknowledged warning; acknowledge, then send.
  - **1c:** the same job with each provider first; a photo kept through a failover; the cap hit on purpose.
  - **1d:** answer and decline the questions; upload a sample quotation; confirm part of it; check another business can't see it.
  - **1e:** correct and delete a price in the history; act on a nudge with Update, Enter today's price and Keep; approve and reject a held release; promote a release between acknowledging and sending a quote (refused, then re-check and send); reproduce a sent quote's PDF after a promotion.
- **The eval set (1c):**
  - Mike's EPDM case (his range as testimony), plus fixtures for groundworks and carpentry.
  - It runs via "Test this model". Every model in the default chain must land in range, or warn, on every case.

### Definition of done (beyond docs/DEFINITION_OF_DONE.md)
- **The roof case:** the §A fixture returns a £/m² inside the comparable benchmark, or else a warning naming the range, source and date. That warning must be acknowledged by an owner before any §D path delivers the quote.
- No labour line carries the model's price. Each uses labour rows 1–4, labelled, or is `price_missing`, an error that blocks delivery.
- Every price shows its source, and the source's date where it has one. A missing price is never delivered as £0.
- The engine is tested with fixed data and no model; the models by the eval set.
- Each PR is reviewed independently: Codex reviews 1a, and Claude reviews 1b–1e.

### §L. Review mappings

**Packet review 1:**

| Finding | Answer |
|---|---|
| 1 Delivery gate | §D |
| 2 Concurrency-safe cap | §E |
| 3 Comparable basis | §A |
| 4 Quotation privacy | §J |
| 5 Resolution and arithmetic | §B |
| 6 Chat shows unchecked prices | §F, §B (`price_missing`) |
| 7 Persistence and PR order | §C, §K |
| 8 Images and search adapters | §G |
| 9 Trade profile | §H |
| 10 Learning rules | §I |
| 11 Complete packet | §K |

**Packet review 3:** findings 2–5 are folded in above (§C, §J, §A). Finding 1 is escalated to Mike (§E.1).

**Packet review 2:**

| Finding | Answer |
|---|---|
| 1 Markup doesn't match the calculator | §B: `unit_cost` is the selling price, `cost_basis` is new, markup applied once, past prices reused from `cost_basis`, fixtures through invoice conversion |
| 2 Acknowledgement bypasses blockers | §D: errors can't be overridden, warnings are acknowledged; the roof rule is restated (owner-acknowledged, never unflagged); `price_missing` carried through the API and frontend |
| 3 Fingerprint ignores meaning | §D: the fingerprint covers all evidence; acknowledgement takes the displayed revision; scope-only and race tests |
| 4 Comparability and VAT | §A: `tax_basis` per record, normalised independently of the business; spec and scope matching; size band and minimum charge; regional-factor limits; fixtures |
| 5 Undefined worst cost | §E: separate input/search/output bounds at the higher tier, enforced search limits, the cap's honest definition with overrun closing the draft, attempt rows with exactly-once settlement |
| 6 RLS writes | §C: REVOKE ALL with no client policies (046 precedent); direct-client tests, including a non-owner in the same business |
| 7 Missing storage and rate migration | §C: job_region, section evidence, decline_reason, markups, supplier matches and preferences, extracted lines; the `business_rates` backfill and mirror |
| 8 Other line categories | §B: equipment, subcontract and other, each with its own order and markup |
| 9 Upload processors | §J: `docs/PROCESSORS.md` confirmed by Mike, a chain restricted to it, redaction, minimised storage, retention, payload tests |
| 10 Unsupported learning claims | §I: minimum counted after filtering; a conditional, truthful loss statement; `requested_by` verified |
| 11 Dependencies and reviewers | §K: 1d depends on 1c; Aria's tools ship with their data; reviewers corrected in the DoD |

**§M review 1** (`audits/QUOTE-1-CODEX-M-REVIEW-1.md`):

| Finding | Answer |
|---|---|
| 1 D6 discloses commercial details | D6 keeps only qualitative findings; the figures stay in local notes. They remain in branch commit 9fafc61; rewriting that history awaits Mike's approval |
| 2 Uplift vs selling price and precedence | M1: the original cost basis is uplifted before markup; labour, subcontract and "other" never; the user's figure never; immutable provenance, so no compounding; stale evidence kept ahead of research |
| 3 Index changes vs acknowledgement | M3: evidence version in the fingerprint; the gate re-tests release, validity and age boundaries under its lock; re-check means a new revision; no silent repricing |
| 4 Own trend undefined | M5: the trend is information only, from exact same-key observations, no forecast; history visible and editable |
| 5 Ages and the labour proxy | M1: one table; benchmark ranges and labour never uplifted; ONS earnings withdrawn |
| 6 Migration and RED | M9: fields in 055 (1b), 057 tables defined, 1e is RED, with runbook, rehearsal and RLS tests |
| 7 Supplier validity | M6: `valid_until` and `validity_source`, in extraction and CSV; validity separate from freshness |
| 8 Refresh design | M4: DBT only, worker thread, advisory lock, origin and redirect limits, size and parser bounds, candidate/approved/held with atomic promotion, staleness cap |
| 9 Nudge actions and memory | M7: stored evidence, owner-only idempotent actions on the shown value and evidence revision, "keep" never freshens, mutes visible, read tools |
| 10 Research trigger | M8: material and equipment only, after every tier, sharing the draft's ledger across re-checks |

**§M review 2** (`audits/QUOTE-1-CODEX-M-REVIEW-2.md`):

| Finding | Answer |
|---|---|
| 1 Expired price blocks forever | M3: the gate refuses changes since the check, not states; an expiry seen at the check is an acknowledged estimate warning; unknown validity never blocks |
| 2 Historical quotes | M3: frozen `issued_revision` and snapshot; reproducing it (PDF, conversion, re-send) is never blocked by later evidence; edits make a new, gated revision |
| 3 Evidence not locked | M3: versions on every evidence source and `quote_index_state`; one lock order (quote, then evidence `FOR SHARE`); writers lock only their rows; races tested both ways |
| 4 Provenance vs edits | M1: an edit makes a new provenance version, reused as edited; the missing-index fallback; numerical fixtures |
| 5 Observations and trend | M5: recomputed current price ordered by `(observed_on, created_at, id)`; duplicate key; last deletion falls through; trend ends defined; no % from zero |
| 6 What Update changes | M7: a table of targets per topic; only owner-typed values are saved, never derived figures; nudge deletion rules |
| 7 Refresh misses and revisions | M4: daily discovery through the Content API; weekly checksum re-fetch; immutable release ids; ordering; file vs database |
| 8 Incomplete releases approvable | M4: `invalid` is final (structure, positive values, coverage, history); only `held` is approvable; releases used whole |
| 9 1e verification | §K: rls-local for 1b–1e, 1e staging checks; DoD reviewer 1b–1e |
| 10 Mapping claim | §L corrected |
