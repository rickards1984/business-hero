# QUOTE-1 — Codex §M packet review 3 (verbatim)

Reviewed: docs/QUOTE-1-TICKET.md v3.3, commit aed8df1. Repair cycle 3 of 3.

**REQUEST CHANGES — §M packet review 3, repair cycle 3 of 3.**

Reviewed v3.3 against both preserved reviews, §D and `quoting_api.py`. This review serves P2, P4, P5, P8 and P9. Branch-history figures are excluded.

Review-2 findings:

| # | Resolved? | Assessment |
|---|---|---|
| 1 Expired price blocks forever | **Yes** | M3 distinguishes expiry already checked from expiry crossed afterwards; keep → acknowledge → send is specified. |
| 2 Historical quotes | **Partly** | Frozen reproduction is specified, but first issue and subsequent issues remain incomplete. Finding 1 below. |
| 3 Evidence not locked | **Partly** | Delivery now locks existing evidence rows, but checking and other dependent writes lack a complete protocol. Findings 2–3. |
| 4 Provenance versus edits | **Yes** | New provenance on basis edits, original-basis reuse, missing-month fallback and numerical fixtures are specified. |
| 5 Observations and trend | **Partly** | Ordering, endpoints, final deletion and zero-denominator treatment are defined. Concurrent recompute and duplicate/correction semantics remain unsafe. Findings 3 and 5. |
| 6 Nudge update and deletion | **Partly** | Targets, owner-entered values and deletion rules are defined. The live-version check is not made atomic with the action. Finding 2. |
| 7 Release discovery and revisions | **Partly** | Daily discovery and weekly revision checks improve coverage. Persisted unfinished releases have no recovery transition. Finding 4. |
| 8 Incomplete releases approvable | **Yes** | Structural failures are non-overridable; only valid unusual releases can be approved. M1 defines missing-baseline fallback. |
| 9 Delivery verification | **Yes** | §K and DoD include 1e verification, independent review and staging acceptance. |
| 10 Incorrect mapping claim | **Yes** | The mapping now accurately records the pending escalation. No history rewrite is required by this finding. |

1. **P1 — The issued-revision lifecycle still omits legitimate delivery paths and subsequent issues.**

   **Evidence:** [M3:559](/Users/michaelrickards/dev/bh2-QUOTE-1/docs/QUOTE-1-TICKET.md:559) freezes only the **first** successful send through three endpoints. [§D:334](/Users/michaelrickards/dev/bh2-QUOTE-1/docs/QUOTE-1-TICKET.md:334) also treats clean PDF, conversion and messenger export as delivery. Conversion currently accepts a **draft** ([quoting_api.py:623](/Users/michaelrickards/dev/bh2-QUOTE-1/backend/quoting_api.py:623)). M3 allows editing a sent quote but never specifies how its next successful delivery establishes a new issued snapshot.

   A draft can therefore produce a customer-facing PDF or invoice without an issued revision. After a sent quote is edited and sent again, the only defined snapshot remains the first issue. Moreover, conversion’s “AS ISSUED” comment is not an existing immutable-revision implementation: it reads the current quote and current line rows ([quoting_api.py:630](/Users/michaelrickards/dev/bh2-QUOTE-1/backend/quoting_api.py:630)).

   **Concrete fix:** define one issue operation for every §D delivery path, including first delivery from a draft and delivery after edits. Specify retention and selection of issued revisions, the snapshot fields each renderer/converter consumes, and what constitutes successful issuance when an external send fails. Add tests for draft → PDF/conversion, send → edit → send → reproduce, and failed send/retry.

   **Disposition: needs Mike.** This is an unresolved money-facing lifecycle decision at the repair limit.

2. **P1 — Evidence locking protects delivery, but does not yet guarantee that checked figures and recorded evidence versions agree.**

   **Evidence:** [M3:538](/Users/michaelrickards/dev/bh2-QUOTE-1/docs/QUOTE-1-TICKET.md:538) requires a check snapshot, but [M3:549](/Users/michaelrickards/dev/bh2-QUOTE-1/docs/QUOTE-1-TICKET.md:549) defines locks only for the gate and evidence writers. [M7:665](/Users/michaelrickards/dev/bh2-QUOTE-1/docs/QUOTE-1-TICKET.md:665) similarly says actions re-read versions without requiring the comparison and mutation to share a protected transaction.

   A checker can calculate from supplier version 1, then record version 2 after a correction; the gate subsequently sees version 2 and accepts figures never checked against it. A nudge action can also pass its version comparison before another transaction changes that evidence, then apply a stale action.

   **Concrete fix:** require checking to derive figures and capture versions from the same protected evidence read, with validation before saving the check. Require nudge validation, its price/rate mutation and completion state to commit atomically under a compatible lock order. Specify that missing/deleted recorded sources fail validation. Add races that pause **between evidence read and check save**, and **between nudge validation and mutation**.

   **Disposition: needs Mike.** This is the remaining substantive part of review-2 finding 3, not a wording-only correction.

3. **P1 — Transactional recompute alone does not serialize competing observation changes.**

   **Evidence:** [M5:617](/Users/michaelrickards/dev/bh2-QUOTE-1/docs/QUOTE-1-TICKET.md:617) requires recompute in the observation transaction, while [M3:554](/Users/michaelrickards/dev/bh2-QUOTE-1/docs/QUOTE-1-TICKET.md:554) says writers lock their own rows. Neither requires a shared item lock **before** reading the winning observation. [M5:618](/Users/michaelrickards/dev/bh2-QUOTE-1/docs/QUOTE-1-TICKET.md:618) deletes the current row entirely.

   Two imports can each select a winner without seeing the other’s uncommitted observation, then overwrite the canonical row in the wrong order. Locking the row only when updating it does not correct a winner already selected. A first insert or final deletion also leaves no persistent current row to use as the common lock.

   **Concrete fix:** serialize all insert/correction/deletion operations for a tenant and exact comparable item using a stable key lock. Acquire it before mutation and winner selection; recompute after acquisition. Define deterministic ordering for multi-item operations and corrections that move between keys. Test concurrent imports, first inserts, correction versus deletion, and final deletion versus new insertion.

   **Disposition: needs Mike.** The pricing invariant remains unproven after the last repair cycle.

4. **P2 — Stored candidates can be stranded after a crash.**

   **Evidence:** [M4:577](/Users/michaelrickards/dev/bh2-QUOTE-1/docs/QUOTE-1-TICKET.md:577) fetches publications not already stored; [M4:583](/Users/michaelrickards/dev/bh2-QUOTE-1/docs/QUOTE-1-TICKET.md:583) introduces a persisted `candidate` state. No transition resumes a stored candidate after interruption. Weekly re-fetch covers only two publications and defines a corrected release only when the checksum changes ([M4:578](/Users/michaelrickards/dev/bh2-QUOTE-1/docs/QUOTE-1-TICKET.md:578)).

   A process stopping after candidate persistence but before validation can leave a publication stored and permanently unprocessed.

   **Concrete fix:** every run must resume unfinished candidates independently of discovery and checksum changes. Define retryable operational failure separately from final structural invalidity, and make approval/state promotion recoverable and idempotent. Test crashes after candidate persistence and before promotion, including an unfinished publication outside the newest two.

   **Disposition: can be folded in without another packet review**, using this explicit recovery contract and implementation regression tests. It does not clear the other blockers.

5. **P2 — The observation uniqueness rule conflicts with correction and restoration.**

   **Evidence:** [M5:615](/Users/michaelrickards/dev/bh2-QUOTE-1/docs/QUOTE-1-TICKET.md:615) declares uniqueness over source identity, date and price without excluding deleted observations. [M5:625](/Users/michaelrickards/dev/bh2-QUOTE-1/docs/QUOTE-1-TICKET.md:625) implements correction by inserting a new observation and soft-deleting the old one.

   Correcting only validity preserves every uniqueness field and therefore conflicts with the old row. Correcting a price and later restoring its original value has the same problem. Including price in the duplicate identity also does not establish how a changed extraction of the same source line is reconciled.

   **Concrete fix:** separate stable source-line/import identity from observation revision identity. Define replay, correction and restoration explicitly, allowing revisions with unchanged price/date and retaining their audit relationship. Test validity-only correction, A → B → A correction, and replay of a corrected import.

   **Disposition: needs Mike.** This requires a remaining schema/identity decision at the repair limit.

No files changed; the existing untracked `data.db` was untouched. `check.sh` was not run because this was a packet review, not an implementation change; there is no new behaviour to click-test.

**Verdict: REQUEST CHANGES.** Escalate findings 1, 2, 3 and 5 to Mike under the three-cycle limit; do not start a fourth packet repair/review loop autonomously.
