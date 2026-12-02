# MSG-2 — Codex PACKET review 4 (verbatim)

**REQUEST CHANGES** — targeted review of `10dba85`. No P0/P1 findings.

1. **P2 — New identity-placement contradiction.**  
   **Where:** [§4a, line 59](/Users/michaelrickards/dev/bh2-MSG-2/docs/MSG-2-TICKET.md:59).  
   “Identity sentence first” conflicts with §3’s requirement to place it **after the rules**. Both cannot pass exact snapshots.  
   **Change:** Keep the sentence after the rules; remove “identity sentence first” and replace “name given above” with position-independent wording.

2. **P2 — The exact replacement inventory misses two model-facing references.**  
   **Where:** [§4a, line 63](/Users/michaelrickards/dev/bh2-MSG-2/docs/MSG-2-TICKET.md:63); [extraction prompt, line 190](/Users/michaelrickards/dev/bh2-MSG-2/backend/services/executive_meeting_prompts.py:190).  
   Lines 190–191 still describe “what Aria suggested” and “Aria’s recommendation”. §4a omits these while requiring snapshots to assert exactly its listed differences.  
   **Change:** Explicitly include both descriptions as neutral-wording replacements, preserving the JSON field names, in default and renamed snapshots.

The referenced local design branch still contains the outdated receptionist-greeting claim. I could not substantiate the claimed PR #121 correction from that ref.

Resolved findings were not reopened. No files modified; tests not run for this documentation/source review.
