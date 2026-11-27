# VOICE-MIG: move speech off the retiring OpenAI models

**ID** VOICE-MIG
**Asked for by** Mike, 27 Nov 2026 (recorded as a follow-up in `docs/AI-1-TICKET.md`, HK-3 notes, item 5).
**Goal** Nothing Business Hero says or hears stops working when OpenAI retires `tts-1`, `tts-1-hd` and `gpt-4o-mini-tts` (**6 Jan 2027**) and `whisper-1` (**26 Feb 2027**). `gpt-realtime-2` itself is not affected.
**Dependencies** HK-3 (merged, #119): the `RETIRING` table and the admin warnings.
**Affected systems** Backend (speech endpoints, realtime session setup, switchboard defaults, prices), the admin AI-models page, OpenAI. No database migration.
**Security & data risk** **AMBER.** No data model change, but the receptionist answers real customer calls live, and transcription runs inside those calls: a wrong session field can break a live call (the NS-A2 precedent, 2 Oct 2026, where every session closed with `beta_api_shape_disabled`).
**Builder** Codex. **Reviewer** Claude Code.
**Branch** `ticket/VOICE-MIG` (worktree `~/dev/bh2-VOICE-MIG`).
**Budget band** M (half day). **Max repair cycles** 3, then escalate.

## What uses the retiring models today (checked on f3fda20)

| Task (`services/ai_models.py`) | Default now | Used by | Retires |
|---|---|---|---|
| `speak` | `tts-1` (`compatible=("tts-1",)`) | `POST /v1/tts` (`main.py:2519`, `client.audio.speech.create`), Aria reading replies aloud | 6 Jan 2027 |
| `voice_preview` | `gpt-4o-mini-tts` → `tts-1-hd` → `tts-1` | receptionist voice previews (`receptionist_api.py` ~660–830; `ReceptionistTab.tsx`, `AdminOnboardingWizard.tsx`) | 6 Jan 2027 (all three) |
| `transcribe` | `whisper-1` (`compatible=("whisper-1",)`) | `input_audio_transcription` model in **live** realtime sessions: Aria voice (`realtime_voice.transcribe_model`) and the phone receptionist (`receptionist_call_handler._voice_models`) | 26 Feb 2027 |

Costs: `profit_guard.TTS_PENCE_PER_1K_CHARS_BY_MODEL` prices only the three retiring TTS models.

## Step 0, before any code: confirm the replacements from OpenAI's own documentation

`docs/AI-1-TICKET.md` records, from HK-3's reading of OpenAI's deprecations page (25 Nov 2026): `gpt-realtime-2.1-mini` for text-to-speech (not the `/audio/speech` API) and `gpt-transcribe` / `gpt-live-transcribe` for transcription. **Re-read OpenAI's current deprecations page and the speech, transcription and realtime API references, and record in this ticket, with links and the date read:**
1. the recommended replacement for each retiring model;
2. for TTS: which API it uses, its request/response shape, output formats (we need MP3 for `/v1/tts`; previews play in the browser), its voices (do `alloy, echo, fable, onyx, nova, shimmer` all exist? which don't?), whether it accepts steering instructions (the previews use `instructions` for accent), and its price;
3. for transcription inside a realtime session: the exact model name accepted by `session.audio.input.transcription.model` in the **GA** realtime schema, and its price.

If any of these can't be confirmed from OpenAI's documentation, **stop and escalate** (AGENTS.md §8). Don't guess model names or session fields.

## What it does

1. **Transcription (`transcribe`):** default to the confirmed replacement; `compatible` lists it (and keeps `whisper-1` only until its date, which the `RETIRING` table already enforces). Both realtime session builders keep the GA shape exactly, changing only the model name.
2. **Text to speech (`speak`, `/v1/tts`):** move to the confirmed replacement through its own API. `/v1/tts` keeps its contract (`{"audio": base64, "format": "mp3"}`), its auth, rate limit, `_assert_ai_access(... "aria_voice")` and 4,096-character cap. A voice the new model lacks maps to the nearest that exists (a fixed, tested mapping), never an error.
3. **Voice previews (`voice_preview`):** use the confirmed replacement. **Recommended:** generate previews with the same model and voice family the receptionist actually uses on calls (`gpt-realtime-2`), if Step 0 shows that's supported, so what an owner hears in the preview is what callers hear. Accent steering is kept where the new model supports instructions; if not, say so in the ticket.
4. **Fallback chains:** after 6 Jan no retiring model remains in any chain; each task falls to a working model or fails honestly with a logged reason (the HK-3 behaviour).
5. **Prices:** add each new model's published price to `ai_costs` / `profit_guard`, so every call is costed (the profit rule). A model with no price is refused before any spend (`require_priced`).
6. **Admin page:** the retiring-model warnings for speech disappear once the defaults move; choosing a retired speech model on the page is refused.
7. **HK-3 follow-ups that touch these files** (from `audits/HK-3-CODEX-CODE-REVIEW-2.md`): log "has been retired" once per model, not on every resolution; add routing tests at the 6 Jan and 26 Feb boundaries.

## Acceptance criteria

- [ ] On and after 6 Jan 2027 (tests on a fixed date), `speak` and `voice_preview` never send `tts-1`, `tts-1-hd` or `gpt-4o-mini-tts`; on and after 26 Feb 2027, `transcribe` never sends `whisper-1`, whatever is saved on the admin page or set by environment variable.
- [ ] `/v1/tts` returns the same JSON shape and MP3 audio; every voice in today's list produces audio.
- [ ] The receptionist's and Aria's realtime `session.update` payloads are byte-for-byte the GA shape they are today, except for the transcription model name (a snapshot test).
- [ ] Voice previews work for every preset in `ReceptionistTab.tsx` and the onboarding wizard.
- [ ] Every new model has a price; no speech call is uncosted.
- [ ] **Must not:** change the realtime models (`voice_aria`, `voice_receptionist`); change the receptionist's voice on live calls; touch the database; add a provider other than OpenAI for speech.

## Required tests

- Switchboard: defaults, `compatible`, and resolution on 5 Jan / 6 Jan / 25 Feb / 26 Feb 2027 for all three tasks, including a retired model saved on the admin page and set by environment variable.
- `/v1/tts`: request shape sent to OpenAI (mocked), voice mapping, response contract, cost recorded.
- Voice previews: each preset, fallback when the first model fails, cost recorded.
- Realtime session payload snapshots for Aria voice and the receptionist.
- "Retired" logged once per model.

## Verification

```bash
./check.sh full
.venv/bin/python -m pytest backend/tests/test_hk3_model_retirement.py backend/tests/test_voice_mig.py -v
```

Then, on staging after merge (Mike, with Claude's steps): one Aria voice reply played aloud, one receptionist voice preview, one test call to the staging receptionist with its transcript checked.

## Likely files

`backend/services/ai_models.py`, `backend/main.py` (`/v1/tts`), `backend/receptionist_api.py`, `backend/realtime_voice.py`, `backend/receptionist_call_handler.py`, `backend/services/ai_costs.py`, `backend/services/profit_guard.py`, `backend/tests/test_voice_mig.py` (new), `backend/tests/test_hk3_model_retirement.py`.

## Completion evidence (filled in by the builder)

- Step 0 findings with links and the date read:
- `./check.sh full` output:
- Status: proposed
