# QUOTE-1: Codex §M review 4 (verbatim; final review approved by Mike 30 Nov 2026)

Reviewed: ticket/QUOTE-1-decisions at bcad2d2. Command: codex exec -s read-only.

**REQUEST CHANGES — QUOTE1-M-REVIEW-4.** Contract review serving P2, P4, P8 and P9.

| Review 3 finding | Resolved? |
|---|---|
| 1 — Issued-revision lifecycle | **Partly:** all delivery paths and subsequent issues are covered; retention and failure handling remain incomplete. |
| 2 — Consistent checking/nudge actions | **Partly:** atomic checking and missing-source rejection are resolved; the combined lock order remains unsafe. |
| 3 — Concurrent observation changes | **Partly:** same-key imports are serialized; corrections moving between keys remain unspecified. |
| 5 — Source-line versus revision identity | **Yes:** separate revision identity permits validity-only and A → B → A corrections; replay is explicitly a no-op. |

1. **P1 — Issuance still lacks a complete persistence contract.** [§M.E rule 1](/Users/michaelrickards/dev/bh2-QUOTE-1/docs/QUOTE-1-TICKET.md:714), M3 and [M9](/Users/michaelrickards/dev/bh2-QUOTE-1/docs/QUOTE-1-TICKET.md:725). M9 stores only one `issued_revision`/snapshot, while M3 permits reproduction only when the current revision matches it. **Scenario:** issue revision 1, edit and issue revision 2, then reproduce revision 1: retention and selection are undefined. Additionally, M3 commits snapshot/status together, whereas §M.E freezes nothing after a failed send; a provider accepting delivery followed by a timeout leaves retry semantics undefined. Specify retained snapshots, revision selection and the success/failure transition, with regression scenarios for both cases.

2. **P1 — Nudge and import locks can deadlock.** [§M.E rules 2–3](/Users/michaelrickards/dev/bh2-QUOTE-1/docs/QUOTE-1-TICKET.md:716), M3 and M7. **Scenario:** a nudge follows the gate order and holds the supplier evidence row `FOR SHARE`; an import holds the item advisory lock and waits to update that row; the nudge then needs the advisory lock to insert its manual observation. Neither can proceed. Define one combined order covering advisory locks, evidence reads/writes and nudge completion; test this interleaving.

3. **P2 — Key-changing corrections lack a two-key locking rule.** [§M.E rule 3](/Users/michaelrickards/dev/bh2-QUOTE-1/docs/QUOTE-1-TICKET.md:718) and M5. Sorted locking is specified for multi-item imports, but not corrections. **Scenario:** correcting an observation from pack A to pack B while another import updates A can leave A’s canonical price stale if only B is locked/recomputed. Require both old and new keys locked in sorted order before mutation, then recompute both.

No files changed; `check.sh` was not run because this reviews a contract, with no implemented behaviour to click-test. These remaining decisions return to Mike under §M.E; no fifth review cycle.
