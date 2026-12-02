# MSG-2a: Codex code review 2 (verbatim)

Reviewed: ticket/MSG-2-assistant-name at 67a0fb0. Command: codex exec -s read-only.

**REQUEST CHANGES — MSG2A-CODE-REVIEW-2, `67a0fb0`**

- **P2 — Invisible-character rejection also blocks legitimate script variants.** [assistant_identity.py:45](/Users/michaelrickards/dev/bh2-MSG-2/backend/services/assistant_identity.py:45): the blanket range rejects Mongolian variation selectors with valid bases. Reproduced: `"\u182d\u180b\u1820\u182f"` passed previously but now raises `InvalidName`. Unicode documents this sequence as a legitimate alternate spelling of *gal*. An owner choosing it receives 422; an existing stored value falls back to Aria. Preserve valid script-specific sequences while rejecting invisible padding on reserved names, and add positive regression coverage. [Unicode specification](https://www.unicode.org/versions/Unicode17.0.0/core-spec/chapter-13/)

The three original failure scenarios are addressed, with meaningful regression tests. Both `AuthProvider` mounts have `QueryClientProvider` ancestors; the shared cache module introduces no circular dependency. The Unicode bypass tests fail without the new check, but the Hindi positive case misses the regression above.

Verification: **141 focused pytest tests passed**. Vitest remained blocked by the read-only sandbox, including an alternative-loader attempt. Your full-check and PostgreSQL results were not independently reproduced.
