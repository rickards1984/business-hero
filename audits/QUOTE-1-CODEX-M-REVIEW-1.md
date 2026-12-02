# QUOTE-1 — Codex §M packet review 1 (verbatim)

Reviewed: docs/QUOTE-1-TICKET.md v3.1 (D6, §M, §K row 1e), commit 9fafc61.

**REQUEST CHANGES — §M packet review 1.** Findings below concern only D6, §M and the new §K 1e row.

1. **P1 — D6 discloses account-specific commercial details outside §J’s allowance.**  
   [Ticket:152](/Users/michaelrickards/dev/bh2-QUOTE-1/docs/QUOTE-1-TICKET.md:152) publishes exact cash/trade basket totals and account discount differences; line 153 describes an individual product’s price movement. §J permits only category factors, counts ≥3 and date ranges ([ticket:459](/Users/michaelrickards/dev/bh2-QUOTE-1/docs/QUOTE-1-TICKET.md:459)). Calling these “aggregates” does not make them compliant.  
   **Fix:** remove transaction totals and individual-line findings from the repository; retain them in the authorised local research material. Publish only schema-compliant aggregates, and test the research output for prohibited fields.

2. **P1 — Uplift’s interaction with selling prices and source precedence is undefined.**  
   [Ticket:488](/Users/michaelrickards/dev/bh2-QUOTE-1/docs/QUOTE-1-TICKET.md:488) multiplies an unspecified `price`. §B distinguishes `cost_basis` from `unit_cost`, preserves explicit user prices, and applies markup once ([ticket:212](/Users/michaelrickards/dev/bh2-QUOTE-1/docs/QUOTE-1-TICKET.md:212)). The calculator actually totals `quantity × unit_cost` ([money.py:189](/Users/michaelrickards/dev/bh2-QUOTE-1/backend/services/money.py:189)). Reusing an uplifted past line could also compound uplift unless its original basis/date survive.  
   **Fix:** specify uplift of original material/equipment cost basis before markup, labour charge-out treatment, immutable provenance, and exclusion of explicit line overrides. Define whether stale higher-priority evidence is skipped or retained before research. Add numerical fixtures covering markup, repeated reuse, zero overrides and every resolution tier.

3. **P1 — New index evidence does not necessarily invalidate an acknowledged quote.**  
   [Ticket:492](/Users/michaelrickards/dev/bh2-QUOTE-1/docs/QUOTE-1-TICKET.md:492) promises fingerprint changes, but §D checks on save and gates by quote revision ([ticket:341](/Users/michaelrickards/dev/bh2-QUOTE-1/docs/QUOTE-1-TICKET.md:341)). An index update or supplier expiry need not save the quote, leaving the old acknowledgement deliverable.  
   **Fix:** define evidence-version and time-expiry validation under the delivery lock. Changed evidence must force rechecking and owner acknowledgement without silently repricing the saved quote. Test index publication, approved historical revision and expiry racing acknowledgement/send across every delivery path.

4. **P1 — Own-price trends can change estimates without a defined, comparable calculation.**  
   [Ticket:498](/Users/michaelrickards/dev/bh2-QUOTE-1/docs/QUOTE-1-TICKET.md:498) lets two prices override an official index but specifies no formula, forecast horizon, outlier handling or matching beyond “same item”. Different suppliers, packs, purchase quantities or negotiated discounts can become apparent inflation.  
   **Fix:** define comparable observations, normalisation, effective dates, duplicate/correction handling, bounded calculation and fallback. Preserve original observations and expose the derived rule to the owner for inspection, correction and disabling under P5. Test incompatible observations and corrections/deletions, not merely one versus two prices.

5. **P2 — §M contradicts §A’s age policy and leaves benchmark uplift ambiguous.**  
   [Ticket:489](/Users/michaelrickards/dev/bh2-QUOTE-1/docs/QUOTE-1-TICKET.md:489) uses “§A ages” as the library freshness window but prohibits uplift above 24 months; §A still uses records aged 24–48 months ([ticket:191](/Users/michaelrickards/dev/bh2-QUOTE-1/docs/QUOTE-1-TICKET.md:191)). Thus library uplift has no clear eligible interval, while line 506 incorrectly calls 24 months its limit. Construction earnings also need an explicit proxy rationale before adjusting contractor charge-out rates; §A excludes employee pay as a price.  
   **Fix:** provide one age/eligibility table, distinguish benchmark ranges from input costs, preserve all §A comparability filters, and specify suitable series by price basis. Test boundary dates, minimum charges, ranges, unsupported bases and unchanged spec/scope/region eligibility.

6. **P1 — Migration 057 is collision-free within the stated reservations, but its deployment contract is incomplete and misclassified.**  
   [Ticket:525](/Users/michaelrickards/dev/bh2-QUOTE-1/docs/QUOTE-1-TICKET.md:525) calls 1e AMBER despite pricing changes and a migration. Both are RED under [AGENTS.md:93](/Users/michaelrickards/dev/bh2-QUOTE-1/AGENTS.md:93). MSG reserves through 053 ([MSG design:238](/Users/michaelrickards/dev/bh2-QUOTE-1/docs/MSG-1-DESIGN.md:238)); QUOTE reserves 054–056. The number 057 therefore fits, but §M gives no concrete history schema or current-row selection rules. New `as_of`, category and uplift settings are needed in **1b**, before 057.  
   **Fix:** classify 1e RED; allocate early fields to 054–056 and define 057’s history, keys, backfill, canonical current selection and rollback mirror. Include index approvals, nudges and preferences in the storage/access plan. Require staging rehearsal, rollback, grants/RLS verification and PostgreSQL isolation tests for 1e.

7. **P2 — Supplier-expiry nudges cannot be grounded in the specified stored data.**  
   [Ticket:502](/Users/michaelrickards/dev/bh2-QUOTE-1/docs/QUOTE-1-TICKET.md:502) states an exact supplier expiry date, but supplier storage has only `quoted_on` ([ticket:296](/Users/michaelrickards/dev/bh2-QUOTE-1/docs/QUOTE-1-TICKET.md:296)); §J’s extraction allowlist omits validity ([ticket:469](/Users/michaelrickards/dev/bh2-QUOTE-1/docs/QUOTE-1-TICKET.md:469)). A 30-day freshness window is not contractual validity—D6 itself describes much shorter validity.  
   **Fix:** store confirmed supplier validity and its source, distinguish unknown expiry from freshness, and extend the minimised extraction schema. Test expired-but-recent quotations, unknown validity and supplier/customer expiry comparisons.

8. **P2 — Monthly refresh lacks a durable, bounded publication design.**  
   [Ticket:493](/Users/michaelrickards/dev/bh2-QUOTE-1/docs/QUOTE-1-TICKET.md:493) specifies fetching DBT but not refreshing the separately promised ONS series, persistence of approved releases, restart recovery or maximum usable index age. A failed fetch can leave an arbitrarily old index active. The existing scheduler explicitly documents event-loop blocking hazards ([briefing_scheduler.py:207](/Users/michaelrickards/dev/bh2-QUOTE-1/backend/services/briefing_scheduler.py:207)). The linked [official release](https://www.gov.uk/government/statistics/building-materials-and-components-statistics-october-2026) supplies spreadsheets, requiring bounded download and parsing.  
   **Fix:** specify both feeds, durable candidate/approved versions, atomic promotion, authenticated admin approval, retry/catch-up and staleness fallback. Use nonblocking scheduling, overlap protection, trusted HTTPS origins, redirect controls and download/parser limits. Test restart, timeout, oversized/malformed input, partial releases and concurrent approval.

9. **P2 — Nudges promise owner control but omit the enforceable action and memory contract.**  
   [Ticket:503](/Users/michaelrickards/dev/bh2-QUOTE-1/docs/QUOTE-1-TICKET.md:503) offers one-tap “keep/update” without defining the proposed value, authorisation or stale-evidence handling. Stored/dismissible nudges do not by themselves satisfy P5’s visible, editable and deletable memory. The new data also lacks explicit Aria read-tool coverage.  
   **Fix:** define owner-only, idempotent confirmation of a displayed value and evidence revision; “keep” must not fabricate a fresh observation. Provide scoped tools and controls for history, learned trends, nudges and mutes. Preserve §I’s post-filter minimum and exact comparability in summaries. Test staff rejection, stale cards, duplicate actions, cross-tenant reads and grounding against database values.

10. **P2 — The research trigger broadens without category-specific limits or cap tests.**  
    [Ticket:499](/Users/michaelrickards/dev/bh2-QUOTE-1/docs/QUOTE-1-TICKET.md:499) permits research when evidence becomes unusable, without distinguishing labour, subcontract and “other”, whose §B fallbacks do not permit researched prices. Merely saying “within §E” does not test repeated stale-price research against the same draft budget.  
    **Fix:** restrict research to eligible §B tiers, retain `price_missing` elsewhere, and explicitly reuse the existing draft’s reservation ledger across refreshes/retries. Add cap-exhaustion and uplift-disabled tests. Preserve the existing §E.1 approval dependency.

The proposed tests are therefore **insufficient**: fingerprint hashing, arithmetic and tenant-separated trends alone do not establish safe delivery, source precedence or owner control.

Review only; no files changed and `check.sh` was not run. The existing untracked `data.db` was left untouched. No behaviour is implemented for Mike to click-test at this packet stage.
