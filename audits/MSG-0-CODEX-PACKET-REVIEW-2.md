# MSG-0 — Codex PACKET review 2 (verbatim)

**REQUEST CHANGES** — reviewed `5e9c978`. No P0 findings.

Review-1 answers: **1, 3, 4, 8 resolved for MSG-0 by deferring caching; 6, 9, 10 resolved; 2, 5, 7 partly resolved.**

1. **P1 — Cancellation cannot meet its promised bound before a stream exists.**  
   **Where:** [Ticket §5](/Users/michaelrickards/dev/bh2-MSG-0/docs/MSG-0-TICKET.md:79), §3 read timeout.  
   The watcher can close only an acquired stream. Cancellation while connecting, sending the request or waiting for response headers has nothing to close. Swallowing a close failure also leaves the worker potentially blocked for the 20-second read timeout. A cooperative mock’s `.close()` does not establish the promised one-second bound or worker termination.  
   **Change:** Specify cancellation covering request establishment and blocked reads, including unsuccessful closure. Require tests for cancellation before headers and a close that fails or does not unblock reading; verify worker/watcher termination and exactly-once settlement. Either provide a mechanism supporting the one-second guarantee or explicitly revise that guarantee.

2. **P2 — Missing-usage accounting has contradictory required outcomes.**  
   **Where:** [Ticket §3.2–§4](/Users/michaelrickards/dev/bh2-MSG-0/docs/MSG-0-TICKET.md:55).  
   §3.2 requires worst-case estimated billing when final usage is missing, but the success and text-only truncation rows require final, non-estimated billing unconditionally. A completed answer without its usage chunk therefore cannot satisfy both required tests. Current `turn` explicitly supports successful replies without usage by recording `_worst`, marked estimated (`ai_chat.py:511–513`).  
   **Change:** Separate reply completeness from usage completeness. Make both rows bill final usage when available, otherwise `_worst` with `estimated=True`; explicitly retain the completed reply without fallback. Test completed normal and text-truncated replies with missing usage.

No files modified. `check.sh` was not run: this was a packet review, with no implementation changes.
