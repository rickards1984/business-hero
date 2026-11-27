# MSG-2: rename the assistant

**ID** MSG-2 (design: `docs/MSG-1-DESIGN.md` §4.4, §6; Mike's decision 4, 27 Nov 2026)
**Goal** A business can give its assistant any name it likes (default "Aria"), and that name is used everywhere the assistant speaks or is shown: chat, voice, the dashboard, approval cards, the sign-off on emails she drafts, the morning brief and notifications, and the phone receptionist.
**Dependencies** None. No migration: the name is a JSON key in `business_settings.settings`, and there's no rename tool or card (design §4.4, v3). Runs in parallel with MSG-0/MSG-1.
**Affected systems** Backend (settings API, prompts, sign-off, receptionist prompt), frontend (settings UI, every visible "Aria"), no database change.
**Security & data risk** **AMBER.** The name goes into model prompts (injection surface) and into emails customers receive (impersonation). No money, no new data.
**Builder** Claude Code. **Reviewer** Codex.
**Branch** `ticket/MSG-2-assistant-name`. **Budget band** S–M. **Max repair cycles** 3.

## What exists today (checked on f3fda20)

- `business_settings.settings` JSONB, `GET`/`PUT /v1/business/settings` (`main.py:1476`, `:1523`; the PUT locks the row and keeps Aria's standing permissions). No owner-only check exists on it today; `business_members.role` (default `'owner'`) is the role.
- **Prompts that name her:** `realtime_voice.py:529` ("You are Aria, the AI Admin assistant for …"), the chat system prompt in `assistant_chat.py`, `services/executive_meeting_prompts.py`, `services/ai_eval.py` (test prompts: leave).
- **Sign-off:** `services/aria_actions.sign_off(assistant_name, …)` already takes a name but every caller passes `DEFAULT_ASSISTANT_NAME` (`aria_actions.py:172, 282, 335`); `outreach_send.py:287` passes `'Aria'`.
- **Receptionist:** `receptionist_api.py:1224` "You are the AI receptionist for {business_name}" (unnamed); the greeting is the owner's own `greeting_message`.
- **Frontend:** "Aria" appears 266 times across 42 files (`AriaShellHeader.tsx` tab label, `AriaHero`, cards, empty states, settings pages…).

## What it does

1. **One resolver:** `services/assistant_identity.name(business_id) -> str`, reading `settings.assistant_name`, falling back to "Aria"; cached per request. Every backend use goes through it.
2. **Validation (server-side, on PUT):** trimmed; 1–24 characters; letters (Unicode letters, so "Siân" and "Zoë" work), spaces, apostrophes, hyphens; no leading/trailing punctuation; not in a refused list (profanity; "admin", "support", "system", "assistant" alone; names that claim a real organisation: "HMRC", "Xero", "OpenAI", "Anthropic", "ChatGPT", "Grok", "Siri", "Alexa", and the business's own customers aren't checked). Refusal returns a clear message.
3. **Who may change it:** a business member whose `business_members.role = 'owner'`, or a platform admin. Other members get 403.
4. **Where it's used:**
   - chat system prompt, realtime voice prompt (`realtime_voice.py`), board-meeting prompts: "You are {name}, …";
   - the receptionist: "You are {name}, the AI receptionist for {business_name}", and it still says it's an automated assistant when asked or at the start (no change to that rule);
   - `sign_off(...)` for chat cards, chases and outreach: the resolved name (customers see "{name}, AI assistant to {owner} at {business}");
   - the frontend: a `useAssistantName()` hook (from the settings response) replacing every user-visible "Aria". Component and file names, CSS classes and code identifiers stay as they are.
5. **Prompt safety:** the name is inserted only after validation, and in prompts it's quoted as a name, never as instructions (validation makes this structural: no punctuation that can close a quote, no newlines).
6. **Settings UI:** in the existing business settings page, "Your assistant's name" with a live preview of a sign-off, and "Reset to Aria". Onboarding gets the same field, optional.
7. **Chat:** asked to change her name, the assistant replies with a link to that setting (no tool).

## Acceptance criteria

- [ ] With no name set, every surface says "Aria" exactly as today (snapshot tests for the chat prompt, voice prompt, receptionist prompt and sign-off).
- [ ] With the name "Max", the chat prompt, voice prompt, board-meeting prompt, receptionist prompt, every sign-off (chat cards, chases, outreach) and every visible frontend label say "Max".
- [ ] Invalid names are refused by the server with a message: empty, 25+ characters, newline, `"`, `{`, `<`, a refused word.
- [ ] A non-owner member gets 403 changing it; an owner and a platform admin can.
- [ ] Changing it takes effect on the next message/call, with no deploy.
- [ ] **Must not:** change file/component names; touch the database schema; alter the receptionist's automated-assistant disclosure; let the model change the name.

## Required tests

- `backend/tests/test_assistant_identity.py`: resolver default and set; validation table (valid incl. Unicode, each invalid case); role check; each prompt and `sign_off` caller uses the resolved name.
- Frontend: a test or `tsc` + grep check that no user-visible string literal "Aria" remains outside the default constant and the hook (allow-list for code identifiers).

## Verification

```bash
./check.sh full
.venv/bin/python -m pytest backend/tests/test_assistant_identity.py -v
```
Click test (Mike, on staging): set the name to something, check the dashboard, chat, a drafted email's sign-off and a receptionist test call; reset to Aria.

## Likely files

`backend/services/assistant_identity.py` (new), `backend/main.py` (settings PUT), `backend/schemas.py`, `backend/assistant_chat.py`, `backend/realtime_voice.py`, `backend/services/executive_meeting_prompts.py`, `backend/receptionist_api.py`, `backend/services/aria_actions.py`, `backend/services/outreach_send.py`, frontend settings page, onboarding, `frontend/client/src/hooks/useAssistantName.ts` (new), and the 42 files that show "Aria".

## Completion evidence (filled in by the builder)

- `./check.sh full` output:
- Status: proposed
