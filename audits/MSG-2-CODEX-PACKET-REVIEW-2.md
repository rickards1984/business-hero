# MSG-2 — Codex PACKET review 2 (verbatim)

**REQUEST CHANGES** — reviewed `3abf464`. No P0 findings.

Review-1 answers: **1, 2, 5 and 7 resolved at packet level; 3, 6 and 8 partly resolved.** Finding 4’s description now matches the code, but its departure from the referenced design remains unverified: `docs/MSG-1-DESIGN.md` is absent from this commit.

1. **P2 — Prompt requirements and acceptance criteria conflict.**  
   **Where:** [ticket §3–§4](/Users/michaelrickards/dev/bh2-MSG-2/docs/MSG-2-TICKET.md:31), [§7](/Users/michaelrickards/dev/bh2-MSG-2/docs/MSG-2-TICKET.md:65).  
   §3 permits names only in a separate JSON-string sentence; §4 instead specifies interpolation into receptionist identity and disclosure rules. Meanwhile, byte-for-byte unchanged default snapshots cannot accommodate adding identity to the currently unnamed chat and receptionist prompts. Tests cannot satisfy all these requirements.  
   **Change:** Specify one consistent prompt construction method across surfaces. Replace byte-for-byte compatibility with explicitly enumerated permitted identity changes, while keeping disclosure and authority rules unchanged.

2. **P2 — Meeting identity preservation assumes labels are already stored.**  
   **Where:** [ticket §4](/Users/michaelrickards/dev/bh2-MSG-2/docs/MSG-2-TICKET.md:42), [§5](/Users/michaelrickards/dev/bh2-MSG-2/docs/MSG-2-TICKET.md:56).  
   Messages store `role="aria"`, not the displayed name; [_build_transcript](/Users/michaelrickards/dev/bh2-MSG-2/backend/services/executive_meeting_orchestrator.py:1050) reconstructs labels. Meeting prompts are also rebuilt on subsequent turns. Simply applying the current resolver would relabel historical meetings and change identity during an existing meeting, contrary to the packet.  
   **Change:** Specify a persisted meeting identity snapshot using existing JSON storage, with `Aria` fallback for legacy meetings. Use that snapshot for subsequent typed/voice turns and historical labels. Require a start-as-Max → rename → continue → reopen-history test, including frontend labels.

3. **P2 — The read-tool requirement remains explicitly waived without authority.**  
   **Where:** [ticket §9, answer 8](/Users/michaelrickards/dev/bh2-MSG-2/docs/MSG-2-TICKET.md:101).  
   Putting the preference in prompts makes it visible, but does not satisfy the mandatory tenant-scoped read-tool requirement in North Star §8 and AGENTS.md. The current tool layer exists; prompt inclusion is not the stated exemption.  
   **Change:** Expose the resolved preference through an existing tenant-scoped read tool or a small dedicated tool, with isolation coverage, or record Mike’s explicit approval of an exception.

No files modified. Tests were not run; this was a packet and source review.
