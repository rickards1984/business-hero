# OUT-30 — Codex code review 1 (verbatim)

Run 11 Dec 2026 against 3b0305c (58b046c..3b0305c), `codex exec -s read-only`. Final message, unedited:

1. **P1 — Selecting Today breaks the dashboard.** [outreach_dashboard.py:338](/Users/michaelrickards/dev/bh2-OUT-30/backend/services/outreach_dashboard.py:338) has no `"today"` entry in `_summary()`, although the API and UI now accept it. I reproduced `KeyError: 'today'`. Selecting Today produces a failed dashboard request; the error view also removes the period controls. Add an HTTP-level Today regression test.

2. **P2 — Campaign headroom can borrow another brand’s allowance.** [outreach_limits.py:167](/Users/michaelrickards/dev/bh2-OUT-30/backend/services/outreach_limits.py:167) uses inbox headroom calculated from the **maximum** allowances across its brands, without constraining the campaign to its own brand. I reproduced an exhausted brand’s campaign reporting `headroom=5, binding=campaign` because another brand shares that inbox. Admission allows zero. Calculate campaign headroom and binding using that campaign’s brand.

3. **P2 — The visible Today strip still counts by reservation date.** [outreach_dashboard.py:566](/Users/michaelrickards/dev/bh2-OUT-30/backend/services/outreach_dashboard.py:566) derives per-inbox `sent_today` from `usage_events.local_send_date`; the new shared acceptance-time count only replaces the top-level total. An earlier reservation reconciled as accepted today therefore appears in Results but not today’s inbox strip. A3/D2 requires acceptance-time counts on both surfaces; retain reservation-date counters for admission separately.

4. **P2 — Missing acceptance evidence becomes an asserted acceptance date.** [outreach_dashboard.py:123](/Users/michaelrickards/dev/bh2-OUT-30/backend/services/outreach_dashboard.py:123) substitutes `created_at` for missing `accepted_at` and treats NULL origin as live. I reproduced an accepted-state row without an acceptance timestamp counting as one email sent and one person contacted today. Creation time cannot establish D2’s acceptance date. Exclude or explicitly qualify incomplete records; do not silently manufacture the period attribution. NULL-origin treatment likewise needs provenance evidence.

5. **P2 — Coming up can project sends from a paused legacy-grant campaign.** [outreach_autopilot.py:637](/Users/michaelrickards/dev/bh2-OUT-30/backend/services/outreach_autopilot.py:637) includes every campaign whose grant validates. Legacy campaign-grant validation does not require `ready`/`running`, and `refusal()` checks inbox state, not campaign status. A paused campaign retaining its grant can therefore consume projected capacity and appear before sends the real sender can make. Apply the campaign-status gate to the shared selection and test a retained legacy grant on a paused campaign.

6. **P2 — Reply approval cards still expose raw ISO timestamps.** [ApprovalCard.tsx:235](/Users/michaelrickards/dev/bh2-OUT-30/frontend/client/src/components/ApprovalCard.tsx:235) renders `fact.review_due_at` verbatim, alongside its version counter, outside Technical details. This remains reachable through outreach reply approvals and violates B3. The rendered-screen fixtures return no approval cards, so they miss this surface. Format the date and include a populated reply approval in coverage.

7. **P2 — Coming up never reveals the recipient on tap.** [OutreachHomeParts.tsx:26](/Users/michaelrickards/dev/bh2-OUT-30/frontend/client/src/components/OutreachHomeParts.tsx:26) fetches only campaign wording. It receives no enrolment identity and cannot retrieve the promised person’s name/email. Multiple recipients at the same campaign step open identical details. Add the tenant-scoped, retention-aware recipient detail required by A4/D3 while keeping names out of the collapsed list.

The five deviations:

- **(1) Acceptable by code inspection.** The cap PUT preserves owner/entitlement checks and serializes with admission on `businesses` before locking the campaign. It does not subsequently request the settings lock; I found no reverse-lock cycle with admission.
- **(2) Sending-safe, but weaker than the immediate-clear contract.** `spare_in_flight=True` skips **all** cleanup whenever `next_at` is future—including an ordinary post-send cooldown—not just the active attempt. Revoked authority is still checked before sending, and the next sweep clears stranded cards.
- **(3) Acceptable.** Conditional dismissal and token identity checks preserve executing/done outcomes and newer pace reservations.
- **(4) Not acceptable without evidence**, as finding 4 describes.
- **(5) The shared generator and additional suppression/reply/deadline checks are sensible**, but they do not establish complete plan/admission agreement; finding 5 remains.

I found no new demonstrated double-send, tenant-isolation, or human-approval-under-automation-authority defect.

Verification: the focused backend run had **23 passes and 106 setup errors** because this read-only environment cannot create temporary files. Vitest was also blocked at configuration startup. Separate in-memory probes confirmed findings 1, 2 and 4. I did not obtain a green `check.sh full` or verify the 375/1280px walkthrough. **I cannot reach Postgres; lock/race behaviour remains unverified against Postgres.** No files changed.

CHANGES REQUESTED
