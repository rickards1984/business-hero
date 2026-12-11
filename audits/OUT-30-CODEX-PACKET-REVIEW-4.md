# OUT-30 — Codex packet review 4 (verbatim)

Run 11 Dec 2026 against 5ca488d, `codex exec -s read-only` (extra cycle granted by Mike). Final message, unedited:

Reviewed `5ca488df022d5e4be5d4fefa9e13ca73c5bcf821`. Static packet/code review; no files changed, tests run or production queries executed.

| Review-3 finding | Status | Evidence |
|---|---|---|
| 1. Brand allowance confused with achievable capacity | **Resolved** | [A2 (b)–(c)](/Users/michaelrickards/dev/bh2-OUT-30/docs/OUT-30-TICKET.md:129) now consumes campaign, inbox and brand constraints together. The examples correctly yield 10 and 8. |
| 2. Missing monthly/all-mail counters and fixture conditions | **Partial** | [A2](/Users/michaelrickards/dev/bh2-OUT-30/docs/OUT-30-TICKET.md:122) fixes the counters and specifies grants, eligible enrolments, successful provider/search responses and pace advancement. A remaining mutation during the full claim path invalidates the fixed-headroom oracle, described below. |

The counter definitions now match enforcement:

- **Brand month:** `_cold_limits` counts cold usage events in `reserved`, `committed` or `unknown`, by `local_send_date` within the UK calendar month. Its allowance is effective brand daily limit × that month’s weekdays. [Metering](/Users/michaelrickards/dev/bh2-OUT-30/backend/services/metering.py:890)
- **Inbox all-mail:** admission uses `outreach_daily_usage.reserved + accepted + unknown`, including bespoke replies. A2 correctly requires that source, rather than accepted-message counts. [Ceiling check](/Users/michaelrickards/dev/bh2-OUT-30/backend/services/metering.py:829)
- **Inbox cold limit:** `mailbox_daily_cap` includes health/warm-up validity, boost, owner cap **and provider limit**. A2’s requirement to use this helper preserves those constraints. [Helper](/Users/michaelrickards/dev/bh2-OUT-30/backend/services/metering.py:683)

D1’s button safely maps to the existing `20` sentinel through the specified cap-only endpoint; it does not remove inbox or brand safeguards. Its explanatory sentence must use A2’s conditional headroom and conditional warm-up wording. B7’s presentation patterns introduce no sending authority, but its new metrics have the grounding gap below.

Only **new approval-blocking problems**:

1. **P2 — The oracle assumes limits stay fixed, but successful sending can raise the inbox limit.**

   [A2’s fixture conditions](/Users/michaelrickards/dev/bh2-OUT-30/docs/OUT-30-TICKET.md:127) permit a healthy inbox with `sending_days=4`, `warmup_stage=5`, no accepted mail today, owner/campaign caps of 20 and ample brand allowance. Initial inbox and campaign headroom are **5**.

   On the first acceptance, [settlement](/Users/michaelrickards/dev/bh2-OUT-30/backend/services/metering.py:942) increments sending days to five and changes `warmup_stage` to 10. Subsequent admissions use a cap of **10**. The full path therefore admits ten, contradicting oracle (a); the same transition affects (b) and (c).

   Restrict the fixed-headroom fixtures to records that cannot change limits during the run, and add a separate transition case with an independently calculated expected result. Otherwise the stated conditions do not establish the promised oracle equality.

2. **P2 — B7 adds numeric claims without defining their grounding contract.**

   [B7](/Users/michaelrickards/dev/bh2-OUT-30/docs/OUT-30-TICKET.md:163) requires KPI trends and per-step sent/replied rates. Existing [dashboard records](/Users/michaelrickards/dev/bh2-OUT-30/backend/services/outreach_dashboard.py:87) support aggregate results but do not select step attribution; A3/A4’s tests do not define these new metrics.

   Specify trend comparison periods, rate denominators, reply-to-step attribution, duplicate/unmatched reply handling and zero-denominator behaviour, with tenant-scoped shared computation, Aria access and grounding tests. Alternatively, defer these numeric additions and retain B7’s presentation changes. Listing patterns in build notes does not establish what their figures mean.

CHANGES REQUESTED
