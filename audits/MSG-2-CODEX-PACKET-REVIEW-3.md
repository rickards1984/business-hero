# MSG-2 — Codex PACKET review 3 (verbatim)

**REQUEST CHANGES** — reviewed `d992492`. No P0/P1 findings.

1. **P2 — Review-2 finding 1 remains partly unresolved: meeting prompt changes are excluded from the permitted snapshot differences.**  
   **Where:** [ticket §3](/Users/michaelrickards/dev/bh2-MSG-2/docs/MSG-2-TICKET.md:33), [§7](/Users/michaelrickards/dev/bh2-MSG-2/docs/MSG-2-TICKET.md:67).  
   §3 requires names outside rule text, but §7 permits only adding the identity sentence to meeting prompts. Existing meeting text includes “You are Aria”, “Same Aria” and “Do not roleplay as anyone other than Aria” ([prompt source](/Users/michaelrickards/dev/bh2-MSG-2/backend/services/executive_meeting_prompts.py:22)). Keeping these contradicts the renamed identity; neutralising them violates the exact permitted differences.  
   **Change:** Explicitly permit and specify neutral wording for meeting identity references, including the roleplay constraint, preserving their meaning. Assert those changes in default and renamed prompt snapshots.

Review-2 findings **2 and 3 are resolved at packet level**: persisted meeting identity with legacy fallback and frontend/history coverage; existing tenant-scoped overview tool extended with isolation coverage.

The referenced design is accessible, but §4.4 still contains the acknowledged outdated receptionist-greeting description; linking it does not reconcile that text.

No files modified. Tests not run: documentation and source review only.
