# MSG-1 Codex design review 6 (§4.3a v2)

Reviewed commit 538b799, 2 Dec 2026. Verbatim.

CHANGES REQUESTED

1. **P2 — Delivery uniqueness conflicts with recurring briefs.** [docs/MSG-1-DESIGN.md:118](/Users/michaelrickards/dev/bh2-MSG-1q/docs/MSG-1-DESIGN.md:118): lifetime uniqueness applies to `brief` and `chat`, although an unchanged overdue task may need reporting tomorrow. Adding dates to event keys instead defeats push deduplication. **Fix:** separate stable event identity from delivery occurrence; specify per-channel uniqueness, per-type reporting windows, first-brief behaviour and worsening transitions. “In the window” currently has no definition.

2. **P2 — Grouped ranking remains underspecified.** [docs/MSG-1-DESIGN.md:110](/Users/michaelrickards/dev/bh2-MSG-1q/docs/MSG-1-DESIGN.md:110): groups have no defined monetary value, timestamp or event key; the example combines two types despite grouping by type. Five lines plus overflow can mean six lines. **Fix:** define aggregation and missing-value rules, grouped identity, whether types may combine, and whether overflow occupies the fifth slot. Include `chase_unknown` explicitly in the type/ranking table.

3. **P2 — “Unpaid” can report invoices that are not owed.** [docs/MSG-1-DESIGN.md:101](/Users/michaelrickards/dev/bh2-MSG-1q/docs/MSG-1-DESIGN.md:101): the predicate omits archived/cancelled/draft exclusions and canonical outstanding-balance calculation. It also permits chase offers while an earlier send remains uncertain. AUTO-1 explicitly blocks those customers. **Fix:** reuse `home_summary.invoice_owed` semantics; retain overdue reporting but suppress new chase offers for unresolved sends, linking to the uncertain action instead.

4. **P2 — Reply and callback resolution still lack executable contracts.** [docs/MSG-1-DESIGN.md:102](/Users/michaelrickards/dev/bh2-MSG-1q/docs/MSG-1-DESIGN.md:102): “approved reply cards” can include an unsuccessful or uncertain send, contradicting the preceding `done` requirement. The callback predicate names neither a stored flag nor a reliable relationship between caller, outbound call and completed task. **Fix:** require successful reply evidence, scope thread matching by account and define missing-thread handling; specify the persisted callback flag and linked resolution records. Approval alone must never establish that someone received a reply.

5. **P2 — The fixed catalogue can produce false reassurance.** [docs/MSG-1-DESIGN.md:112](/Users/michaelrickards/dev/bh2-MSG-1q/docs/MSG-1-DESIGN.md:112): all sources can be healthy with no *eligible* items while invoices are 29 days overdue or unanswered emails are older than 72 hours. “Nothing needs you” then overstates coverage. The catalogue also omits §4.3’s money-in/due content. **Fix:** reconcile the catalogue with §4.3 and qualify empty-state wording to its actual coverage. Define `stale` versus `unavailable` explicitly, including their different push treatment.

Review-5 findings **1, 2, 4 and 6 are resolved**; **3, 5 and 7 remain partial** above. `done` matches the real action state. The authority separation, privacy-before-selection, generic lock-screen payloads and policy-document row introduce no further conflict identified.

Read-only review; no files changed or tests run.

