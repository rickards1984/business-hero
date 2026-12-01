# MSG-2a: Codex code review 1 (verbatim)

Reviewed: ticket/MSG-2-assistant-name at 84a0e2b. Command: codex exec -s read-only.

**REQUEST CHANGES — MSG2A-CODE-REVIEW-1, `84a0e2b`**

- **P2 — Sign-out does not reliably clear settings.** [useAssistantName.ts:29](/Users/michaelrickards/dev/bh2-MSG-2/frontend/client/src/hooks/useAssistantName.ts:29): cleanup requires the hook to render with `user=null`, but `AppShell.tsx:58` unmounts its consumers immediately. Sign out and back into the same account: its cached name survives, and production’s `refetchOnMount:false` prevents a fresh fetch. Move cleanup to the persistent auth lifecycle; test actual unmount/sign-in.

- **P2 — Invisible marks bypass reserved-name validation.** [assistant_identity.py:79](/Users/michaelrickards/dev/bh2-MSG-2/backend/services/assistant_identity.py:79): accepting every Unicode mark admits `admin\u034f` (combining grapheme joiner) and `Siri\ufe0f` (variation selector). I reproduced both passing validation, although they display as reserved names. NFKC preserves these marks. Reject invisible formatting marks while preserving legitimate script diacritics; add regression cases.

- **P3 — Failed refetches retain the previous name.** [useAssistantName.ts:37](/Users/michaelrickards/dev/bh2-MSG-2/frontend/client/src/hooks/useAssistantName.ts:37): the hook ignores query error state. After loading “Max”, a failed refetch leaves cached `data` intact, so it continues returning “Max” rather than the §10-required “Aria”. Test failure after a successful load.

The owner check, transaction/lock order, protected-key handling, resolver isolation, malformed-value logging, prompt construction, backend chat/voice wiring and overview tool passed inspection. The field cancels before refetching and displays server refusals. I found no broken JSX, literal template interpolation or conditional hook calls in the converted strings.

**The test correction is valid:** the added invoice-chasing fields match `CHASE_DEFAULTS`; assertions were unchanged.

Verification: targeted pytest **135 passed, 13 PostgreSQL tests skipped** (`RLS_LOCAL_DATABASE_URL` unset). Vitest could not start under the read-only sandbox; its alternative config loader also failed on `__dirname`. The builder’s full-check results were not independently reproduced.
