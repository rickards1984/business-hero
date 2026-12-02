# QUOTE-1 — Codex §M packet review 2 (verbatim)

Reviewed: docs/QUOTE-1-TICKET.md v3.2, commit 3b686e1.

**REQUEST CHANGES — §M packet review 2.**

Reviewed the current v3.2 packet against review 1 and the relevant code. This review serves P2, P4, P5, P8 and P9. History rewriting is excluded as requested.

Each previous finding’s status:

| Review 1 finding | Resolved? | Assessment |
|---|---|---|
| 1. Commercial figures | **Yes, for the current-file disclosure identified** | The transaction totals and individual product movements are removed. The mapping falsely claims history was rewritten; see finding 10 below. |
| 2. Uplift and precedence | **Partly** | Original basis, single markup and explicit-price exclusions are specified. Edits and fallback cases remain incomplete; finding 4. |
| 3. Evidence invalidation | **No** | M3 adds checks, but leaves expiry recovery, historical quotes and concurrent evidence changes unsafe; findings 1–3. |
| 4. Own-price trends | **Partly** | Removing the pricing override resolves the forecasting risk. Observation selection and correction semantics remain incomplete; finding 5. |
| 5. Ages and labour proxy | **Yes** | The unified table resolves the library-age contradiction; earnings and benchmark-range uplift are withdrawn. |
| 6. Migration contract | **Partly** | RED classification, early fields and staging/RLS requirements are present. Canonical history writes and release versions need completion; findings 5 and 7. |
| 7. Supplier validity | **Yes, for storage and grounding** | Validity and its source now appear in storage, extraction and tests. Delivery treatment remains defective; finding 1. |
| 8. Refresh design | **Partly** | Worker execution, fetch limits, approval and staleness are covered. Recovery and same-month revisions remain incomplete; finding 7. |
| 9. Nudge actions and memory | **Partly** | Owner checks, tools, mutes and non-freshening “keep” are specified. Update semantics and deletion remain incomplete; finding 6. |
| 10. Research trigger | **Yes** | Material/equipment restriction, shared draft ledger and cap tests are explicit. §E.1 remains an unresolved approval dependency. |

1. **P1 — An expired supplier price can permanently block delivery, even after re-checking.**  
   Evidence: [M3:524](/Users/michaelrickards/dev/bh2-QUOTE-1/docs/QUOTE-1-TICKET.md:524) tests whether validity has passed, then refuses delivery. [M3:528](/Users/michaelrickards/dev/bh2-QUOTE-1/docs/QUOTE-1-TICKET.md:528) allows keeping the figure, while M1 continues selecting that supplier evidence. Saving and acknowledging again does not make `valid_until` future-dated, so the next delivery fails again.  
   **Fix:** distinguish an expiry newly crossed since checking from an expiry already evaluated. Define whether expired evidence is skipped or retained as an explicitly acknowledged estimate. Test recent-but-expired evidence through re-check → keep → acknowledge → delivery, including unknown validity.

2. **P1 — Historical quotes have no consistent delivery-gate contract.**  
   Evidence: [M3:530](/Users/michaelrickards/dev/bh2-QUOTE-1/docs/QUOTE-1-TICKET.md:530) prohibits re-checking sent/accepted quotes, but [§D:334](/Users/michaelrickards/dev/bh2-QUOTE-1/docs/QUOTE-1-TICKET.md:334) gates invoice conversion and clean PDFs. The existing [conversion:623](/Users/michaelrickards/dev/bh2-QUOTE-1/backend/quoting_api.py:623) accepts sent/accepted quotes and explicitly preserves their issued figures at line 630. An index change could therefore block conversion with no permitted recovery. A blanket status exemption would instead conflict with §D’s requirement to check subsequent edits.  
   **Fix:** define a frozen issued revision and its evidence. Permit unchanged historical reproduction/conversion; require edits to create a newly checked revision. Test conversion and PDF reproduction after expiry/index changes, plus editing a sent quote.

3. **P1 — The quote lock does not protect the evidence being validated.**  
   Evidence: [M3:521](/Users/michaelrickards/dev/bh2-QUOTE-1/docs/QUOTE-1-TICKET.md:521) records release IDs and supplier IDs/validity; [M4:552](/Users/michaelrickards/dev/bh2-QUOTE-1/docs/QUOTE-1-TICKET.md:552) promotes releases independently; [M5:579](/Users/michaelrickards/dev/bh2-QUOTE-1/docs/QUOTE-1-TICKET.md:579) permits observation corrections. Locking the quote alone does not serialize these writes. Moreover, correcting supplier pence without changing its ID/validity is invisible to M3’s listed tests. The four-month index-suspension boundary is also absent from those tests.  
   **Fix:** define versioned evidence and a shared locking/version-validation protocol for promotion, correction, checking and delivery. Include supplier revisions, index usability and relevant settings. Add PostgreSQL races where evidence changes **after gate validation**, and tests for correction/deletion and index suspension.

4. **P1 — Immutable provenance conflicts with editable cost basis.**  
   Evidence: [§B:226](/Users/michaelrickards/dev/bh2-QUOTE-1/docs/QUOTE-1-TICKET.md:226) permits cost-basis edits, while [M1:499](/Users/michaelrickards/dev/bh2-QUOTE-1/docs/QUOTE-1-TICKET.md:499) makes provenance immutable and requires later reuse to read `original_pence`. Editing a £100 basis to £150 can therefore leave subsequent quotes reusing £100. M1 also does not define the fallback when the required historical index month is absent.  
   **Fix:** specify that a confirmed basis edit creates a new provenance version, with an explicit evidence date and source; retain the old version for audit. Define missing-index fallback. Add numerical fixtures for basis edits, repeated reuse, markup, retail-factor conversion, zero overrides and missing index months.

5. **P2 — Observation writes do not reliably maintain the promised current price or truthful trend.**  
   Evidence: [M5:571](/Users/michaelrickards/dev/bh2-QUOTE-1/docs/QUOTE-1-TICKET.md:571) says every confirmation updates `supplier_prices`, while line 572 says the newest observation wins. Importing an older quotation after a newer one can produce different answers under those rules. “Newest” lacks an explicit primary ordering; `created_at`, the tie-breaker, is missing from the field list. Deleting the final observation is unspecified. Trend selection also omits duplicate handling, endpoint selection and zero-denominator treatment.  
   **Fix:** recompute the canonical current row transactionally after every insert/correction/deletion, using explicit observation-date ordering and deterministic ties. Define no-observation behavior, duplicate identity and trend endpoints; suppress percentage change from zero. Test out-of-order imports, duplicates and final deletion, including the rollback mirror.

6. **P2 — A nudge’s “Update” does not identify what it changes or what the new value means.**  
   Evidence: [M7:614](/Users/michaelrickards/dev/bh2-QUOTE-1/docs/QUOTE-1-TICKET.md:614) promises an exact-value save but does not distinguish updating a draft line, business rate or supplier price. Saving an indexed estimate as a fresh supplier observation could reset its age and permit compounded uplift, contradicting M1. Dismissal also leaves stored evidence without an explicit deletion contract under P5.  
   **Fix:** specify each topic’s permitted action target, transaction, provenance and live evidence-version check. Estimated values must remain estimates and retain their original basis/date. Define correction/deletion of retained nudge evidence and invalidation after source deletion. Test those transitions, not just rendered text and duplicate requests.

7. **P2 — Refresh scheduling can miss releases and never discover revisions to a stored month.**  
   Evidence: [M4:542](/Users/michaelrickards/dev/bh2-QUOTE-1/docs/QUOTE-1-TICKET.md:542) polls only through the 20th and stops once that month is stored. That prevents late catch-up and re-fetching corrected releases. Release month also needs separating from publication date: the linked [October release](https://www.gov.uk/government/statistics/building-materials-and-components-statistics-october-2026) was published on 4 November. [M2:517](/Users/michaelrickards/dev/bh2-QUOTE-1/docs/QUOTE-1-TICKET.md:517) does not order same-month corrected versions against the bundled file.  
   **Fix:** discover the latest available publication independently of calendar month; retry missed publications and periodically check checksums for revisions. Specify immutable release IDs, same-month ordering, rejection state and file/database precedence. Test restart after the 20th, late publication, corrected same-month data and rejection followed by replacement.

8. **P2 — Admin approval can admit an incomplete release without defined per-series fallback.**  
   Evidence: [M4:553](/Users/michaelrickards/dev/bh2-QUOTE-1/docs/QUOTE-1-TICKET.md:553) holds releases missing mapped series, but line 557 allows admin approval without distinguishing completeness failures from suspicious movements. M2 then selects that release globally. M1’s ratio may lack its numerator or historical denominator.  
   **Fix:** make structural validity, positive index values and required coverage non-overridable. Reserve admin approval for valid but unusual data; alternatively specify explicit per-series fallback and record the actual selected versions. Test approval attempts on missing-series, missing-baseline and zero-value releases.

9. **P2 — §M’s required verification is not fully carried into the delivery packet.**  
   Evidence: [§K:664](/Users/michaelrickards/dev/bh2-QUOTE-1/docs/QUOTE-1-TICKET.md:664) requires PostgreSQL isolation verification only for 1b–1d; [DoD:678](/Users/michaelrickards/dev/bh2-QUOTE-1/docs/QUOTE-1-TICKET.md:678) likewise omits 1e from independent review. M9 promises grant/RLS checks, but the delivery checklist remains contradictory and has no 1e behavioral acceptance sequence.  
   **Fix:** include 1e in the exact verification command and reviewer requirements. Add staging acceptance for history correction/deletion, nudge update/keep, held-release approval and evidence invalidation across delivery paths.

10. **P3 — The review mapping claims an action that has not occurred.**  
    Evidence: [mapping:720](/Users/michaelrickards/dev/bh2-QUOTE-1/docs/QUOTE-1-TICKET.md:720) says “Branch history rewritten”, contrary to the stated pending escalation.  
    **Fix:** record that current-file figures were removed and history rewriting awaits Mike’s approval. This finding does **not** require rewriting history.

No files changed; existing untracked `data.db` was untouched. `check.sh` was not run: this was a packet review, with no implementation to click-test. §E.1’s existing approval dependency remains in force independently of these findings.
