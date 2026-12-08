# MSG-1 Codex design review 5 (§4.3a, a colleague not a feed)

Reviewed commit f3f113a, 2 Dec 2026. Verbatim.

CHANGES REQUESTED

1. **P1 — Unprompted cards conflict with R3.** [docs/MSG-1-DESIGN.md:94](/Users/michaelrickards/dev/bh2-MSG-1q/docs/MSG-1-DESIGN.md:94) permits proactive offers “as a chip or card”, but §5.3 requires owner-derived authorisation **before creating a card**. Specify suggestion chips only until tapped; existing authorised job/cards may be surfaced within §5.1 privacy. Explicitly retain AUTO-1/OUT-11 as independent reporting sources, never authority for messenger actions.

2. **P2 — `sent` is not an `aria_actions` state.** [docs/MSG-1-DESIGN.md:101](/Users/michaelrickards/dev/bh2-MSG-1q/docs/MSG-1-DESIGN.md:101). Successful chases become `done` (`backend/services/aria_actions.py:711`); uncertain outcomes remain `executing`. Replace the test with `action_type = send_invoice_chase AND status = done`, using persisted payload/result and execution time. Test that proposed, failed and uncertain actions never produce a success report; distinguish emails sent from invoices covered by grouped chases.

3. **P2 — Eligibility and ranking are not deterministic.** [docs/MSG-1-DESIGN.md:95](/Users/michaelrickards/dev/bh2-MSG-1q/docs/MSG-1-DESIGN.md:95). “Important”, “urgent”, “about to expire” and within-category ranking lack predicates. ARIA-1’s `is_important` (`backend/services/inbox_sorting.py:81`) does not establish that a reply remains needed; it can also include high-priority FYI. Define the exact eligibility fields, resolved/replied exclusions, urgency thresholds, grouping-before-ranking and stable tie-breakers. Reconcile “one line each” with grouped summaries and five-item maximum.

4. **P2 — Dismissal suppression has several valid interpretations.** [docs/MSG-1-DESIGN.md:97](/Users/michaelrickards/dev/bh2-MSG-1q/docs/MSG-1-DESIGN.md:97). Define item-type taxonomy, explicit dismissal versus merely ignoring, distinct-item counting, rolling-window boundaries, what “action” resets, and whether suppression hides offers or whole items. Scope state to **business + user**, deduplicate repeated taps/devices, and specify re-enable reset behaviour. Urgency must use finding 3’s fixed predicate.

5. **P2 — No delivery-history or repetition contract.** [docs/MSG-1-DESIGN.md:95](/Users/michaelrickards/dev/bh2-MSG-1q/docs/MSG-1-DESIGN.md:95). Three pushes daily still permits repeatedly notifying the same unchanged email/card; in-chat proactive messages have no bound. Specify event identity, reporting windows, cooldown/re-alert conditions and durable deduplication across workers/devices. Define the cap’s business/user scope, local-date boundary and atomic accounting. Apply §5.1 visibility **before** grouping, counting or selecting notifications.

6. **P2 — Push rules contradict the approved sections.** [docs/MSG-1-DESIGN.md:91](/Users/michaelrickards/dev/bh2-MSG-1q/docs/MSG-1-DESIGN.md:91). §4.3 promises brief-ready push; §5.11 includes ordinary job-finished/card-waiting notifications; the addition forbids quiet-day push and allows only urgent extras. Update both sections to one eligibility contract. Explicitly preserve generic R6 payloads: detailed outcome text belongs inside authenticated chat, never push.

7. **P2 — Missing data can become false reassurance.** [docs/MSG-1-DESIGN.md:91](/Users/michaelrickards/dev/bh2-MSG-1q/docs/MSG-1-DESIGN.md:91). “Nothing needs you” must require successful, sufficiently fresh source checks—not empty results from failed/disconnected sources or suppression. Define those prerequisites and a data-unavailable response; test these separately from a genuinely quiet day, consistent with North Star P2.

Read-only review; no files changed or tests run.

