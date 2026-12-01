# VOICE-MIG: move speech off the retiring OpenAI models

**ID** VOICE-MIG
**Asked for by** Mike, 27 Nov 2026 (recorded as a follow-up in `docs/AI-1-TICKET.md`, HK-3 notes, item 5).
**Goal** Nothing Business Hero says or hears stops working when OpenAI retires `tts-1`, `tts-1-hd` and `gpt-4o-mini-tts` (**6 Jan 2027**) and `whisper-1` (**26 Feb 2027**). `gpt-realtime-2` itself is not affected.
**Dependencies** HK-3 (merged, #119): the `RETIRING` table and the admin warnings.
**Affected systems** Backend (speech endpoints, realtime session setup, switchboard defaults, prices), the admin AI-models page, OpenAI. No database migration.
**Security & data risk** **AMBER.** No data model change, but the receptionist answers real customer calls live, and transcription runs inside those calls: a wrong session field can break a live call (the NS-A2 precedent, 2 Oct 2026, where every session closed with `beta_api_shape_disabled`).
**Builder** Codex. **Reviewer** Claude Code.
**Branch** `ticket/VOICE-MIG` (worktree `~/dev/bh2-VOICE-MIG`).
**Budget band** L (1–2 days; was M before Step 0). **Max repair cycles** 3, then escalate.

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

### Step 0 findings (read by Claude Code, 27 Nov 2026)

Sources: [deprecations](https://developers.openai.com/api/docs/deprecations), [text to speech](https://developers.openai.com/api/docs/guides/text-to-speech), [speech to text](https://developers.openai.com/api/docs/guides/speech-to-text), [realtime](https://developers.openai.com/api/docs/guides/realtime), [realtime transcription](https://developers.openai.com/api/docs/guides/realtime-transcription), [realtime conversations](https://developers.openai.com/api/docs/guides/realtime-conversations), [realtime client events reference](https://developers.openai.com/api/reference/resources/realtime/client-events), [pricing](https://developers.openai.com/api/docs/pricing).

- **Retirements:** `tts-1`, `tts-1-hd`, `gpt-4o-mini-tts` (all snapshots) on 6 Jan 2027, replacement **`gpt-realtime-2.1-mini` via the Realtime API**. `whisper-1`, `gpt-4o-transcribe`, `gpt-4o-mini-transcribe` (+ `-2025-12-15`), `gpt-4o-transcribe-diarize` on 26 Feb 2027, replacement `gpt-live-transcribe` or `gpt-transcribe`. Also `gpt-realtime` and `gpt-realtime-2025-08-28` on **20 Jan 2027** (replacement `gpt-realtime-2.1`); our `gpt-realtime-2` isn't listed.
- **TTS has no like-for-like:** the guide says `gpt-realtime-2.1-mini` "isn't a supported model for `/v1/audio/speech`". It's reached over the Realtime API (WebSocket/WebRTC) only; no HTTP route returning its audio is documented. Text in → audio out is a session with `output_modalities: ["audio"]`, a `conversation.item.create` user `input_text` item, and `response.create`; audio arrives as `response.output_audio.delta` (base64). The out-of-band form (`response.conversation: "none"`) appeared only in a summarised part of the guide: **verify before relying on it**.
- **Realtime output formats:** `audio/pcm` (24 kHz only), `audio/pcmu`, `audio/pcma`. **No MP3.**
- **Realtime voices:** alloy, ash, ballad, coral, echo, sage, shimmer, verse, marin, cedar. **fable, onyx and nova are not available** (today's `/v1/tts` default is nova). The session `instructions` field can steer accent and tone.
- **Transcription in a conversation session:** `session.audio.input.transcription.model` accepts (enum) `whisper-1`, `gpt-transcribe`, `gpt-live-transcribe`, `gpt-4o-mini-transcribe`, `gpt-4o-mini-transcribe-2025-12-15`, `gpt-4o-transcribe`, `gpt-4o-transcribe-diarize`, `gpt-realtime-whisper`. The docs state a `turn_detection: null` rule for `gpt-live-transcribe` and `gpt-realtime-whisper` in *transcription* sessions, and say nothing for conversation sessions. Our sessions use server VAD for turn-taking. The guide recommends `gpt-transcribe` "when you need transcription after a committed audio turn", which is our case.
- **Prices:** `gpt-transcribe` $0.0045/min; `gpt-live-transcribe` $0.017/min; `gpt-realtime-2.1-mini` audio $10 in / $20 out per 1M tokens, text $0.60 in (from the TTS guide's mini-tts row; confirm the 2.1-mini text rate on the pricing page when adding it).

### What the findings decide

1. **Transcription:** default `transcribe` to **`gpt-transcribe`**: it's documented for transcribing committed turns, which is what server VAD gives us, and it's the cheaper of the two. Don't use `gpt-live-transcribe` in VAD sessions without a staging call proving it works.
2. **Text to speech:** a new small module (`services/speech.py`) that opens a short Realtime WebSocket session with `gpt-realtime-2.1-mini` (GA shape, as `realtime_voice.py` uses), with `output_modalities: ["audio"]`, `audio/pcm` 24 kHz output, the chosen voice and optional `instructions`, sends the text and collects `response.output_audio.delta` until `response.done`. **Timeouts (amended 27 Nov by Claude Code, review 1 finding 1):** connecting and session setup 30 s each; the audio stream `min(300, 30 + 0.06 × characters)` seconds, so a 4,096-character read-aloud gets about 4 minutes and a short one 30 s. The **instructions tell the model to read the text exactly as given**, not to answer it (it's a conversational model). The tests check the request sequence, and a test proves a text that looks like a question ("What's 2+2?") is passed through as text to read.
3. **Format:** wrap the PCM as **WAV** on the server (standard library `wave`, no new dependency) and return `{"audio": base64, "format": "wav"}`. Every frontend caller of `/v1/tts` must play the `format` it's given (check and update them; today they may assume MP3).
4. **Voices:** a fixed mapping for the three that don't exist: `nova → shimmer` (Aria's realtime voice is already `shimmer`, `ARIA_REALTIME_VOICE`), `onyx → cedar`, `fable → ballad`. Valid voices pass through; anything else falls to `shimmer`.
5. **Voice previews:** the same module, with the receptionist's preset voice and accent as `instructions`. **Voices the receptionist uses on calls must exist in realtime** (they already do, since calls use `gpt-realtime-2`), so previews now sound like the real calls.
6. **Retirement table:** add `gpt-4o-transcribe`, `gpt-4o-mini-transcribe` (+ snapshot), `gpt-4o-transcribe-diarize` (26 Feb 2027) and `gpt-realtime`, `gpt-realtime-2025-08-28` (20 Jan 2027), so none can be chosen after their date.
7. **Budget band** is now **L** (a new Realtime client for speech, not a model rename).

## What it does

1. **Transcription (`transcribe`):** default to the confirmed replacement; `compatible` lists it (and keeps `whisper-1` only until its date, which the `RETIRING` table already enforces). Both realtime session builders keep the GA shape exactly, changing only the model name.
2. **Text to speech (`speak`, `/v1/tts`):** move to the confirmed replacement through its own API. `/v1/tts` keeps its contract (`{"audio": base64, "format": "wav"}` per decision 3), its auth, rate limit, `_assert_ai_access(... "aria_voice")` and 4,096-character cap. A voice the new model lacks maps to the nearest that exists (a fixed, tested mapping), never an error.
3. **Voice previews (`voice_preview`):** use the confirmed replacement. **Recommended:** generate previews with the same model and voice family the receptionist actually uses on calls (`gpt-realtime-2`), if Step 0 shows that's supported, so what an owner hears in the preview is what callers hear. Accent steering is kept where the new model supports instructions; if not, say so in the ticket.
4. **Fallback chains:** after 6 Jan no retiring model remains in any chain; each task falls to a working model or fails honestly with a logged reason (the HK-3 behaviour).
5. **Prices:** add each new model's published price to `ai_costs` / `profit_guard`, so every call is costed (the profit rule). A model with no price is refused before any spend (`require_priced`).
6. **Admin page:** the retiring-model warnings for speech disappear once the defaults move; choosing a retired speech model on the page is refused.
7. **HK-3 follow-ups that touch these files** (from `audits/HK-3-CODEX-CODE-REVIEW-2.md`): log "has been retired" once per model, not on every resolution; add routing tests at the 6 Jan and 26 Feb boundaries.

## Acceptance criteria

- [ ] On and after 6 Jan 2027 (tests on a fixed date), `speak` and `voice_preview` never send `tts-1`, `tts-1-hd` or `gpt-4o-mini-tts`; on and after 26 Feb 2027, `transcribe` never sends `whisper-1`, whatever is saved on the admin page or set by environment variable.
- [ ] `/v1/tts` returns `{"audio", "format"}` with WAV audio, every caller plays it, and every voice in today's list produces audio (nova, onyx and fable through the mapping).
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

Then, on staging after merge (Mike, with Claude's steps): play a short Aria
reply and a ~4,000-character reply aloud; record the long reply's character
count, elapsed time and whether playback completes. Preview every receptionist
preset, including `nova_american`; make one staging test call with that preset
and check its transcript. Read aloud "What's 2 + 2?" and confirm it is read,
not answered. These provider/audio behaviour checks are not proved by check.sh.

## Likely files

`backend/services/ai_models.py`, `backend/main.py` (`/v1/tts`), `backend/receptionist_api.py`, `backend/realtime_voice.py`, `backend/receptionist_call_handler.py`, `backend/services/ai_costs.py`, `backend/services/profit_guard.py`, `backend/tests/test_voice_mig.py` (new), `backend/tests/test_hk3_model_retirement.py`.

## Completion evidence (filled in by the builder)

**North Star:** P3 / Phase 2 (voice continuity), P7 (speech enters through
`ai_router.speech`, using the switchboard and a metered OpenAI adapter).
No new business data, provider, model client at an endpoint, or schema change.
Claude Code remains the independent reviewer; nothing is committed or pushed.

**Implementation (27 Nov 2026):**

- `transcribe` defaults to `gpt-transcribe`; the two live session builders and
  live voices are unchanged. Frozen JSON payload snapshots capture both old
  GA payloads with only their transcription model substituted. The receptionist
  snapshot evaluates its existing payload expression without starting a call.
- `speak` and `voice_preview` use `gpt-realtime-2.1-mini` via the shared router
  and `services/speech.py`. One text item is read verbatim, audio deltas become
  mono PCM16/24 kHz WAV. Connection and session setup each have a 30-second
  deadline; audio streaming gets `min(300, 30 + len(text) * 0.06)` seconds. Failed,
  incomplete, empty or malformed audio fails honestly. Connections close on
  success, failure, cancellation and timeout.
- Previews resolve presets with the same `resolve_preset` path as live call
  setup, preserve the exact voice (including Nova) and accent instructions,
  and retry once on a fresh session with the same supported model. There is
  no second confirmed compatible model in the chain and no Speech API fallback.
  `/v1/tts` alone maps Nova/Onyx/Fable; valid realtime voices pass through.
- `/v1/tts` retains auth, feature gate, rate limit and 4,096-character cap;
  returns base64 WAV and `format: "wav"`. Both preview routes return
  `audio/wav`. Source search found no frontend `/v1/tts` caller. The two preview
  UIs use Blob object URLs (`ReceptionistTab.tsx:292`,
  `AdminOnboardingWizard.tsx:245`); no frontend MIME assumption needed changing.
- Successful and failed speech attempts after sending the text item record modality-specific
  costs in the existing voice ledger. Missing usage uses a conservative
  estimate; cached tokens use the ordinary rate. Unpriced speech is refused
  before connecting. The transcription minute price is explicit and covered
  by the existing conservative live-call allowance, not double-counted.
- Retirement dates extended as requested; retirement logged once per model.
  Retired Speech API choices fall to the new default even before shutdown
  because their API is incompatible. Whisper remains selectable until its
  date. Neither speech task had a legacy environment variable; tests inject
  one to prove retirement and compatibility checks cannot be bypassed by it.
  Priced Realtime speech models are refused for text-only tasks.

**Official references rechecked by builder, 27 Nov 2026:**
[Realtime conversations](https://developers.openai.com/api/docs/guides/realtime-conversations),
[client events](https://developers.openai.com/api/reference/resources/realtime/client-events),
[server events](https://developers.openai.com/api/reference/resources/realtime/server-events),
[pricing](https://developers.openai.com/api/docs/pricing),
[mini model](https://developers.openai.com/api/docs/models/gpt-realtime-2.1-mini).
The approved Step 0 findings above remain the migration basis. The mini model
lists text $0.60/$2.40 and audio $10/$20 per million tokens, converted at the
ledger's £1=$1.27 convention. GA accepts an integer output cap only up to
4,096 or `"inf"`; the adapter uses `"inf"` (this model's finite 32,000-token
maximum) to accommodate longer text, and that maximum for unknown-usage
estimates. Memory is bounded to five minutes of PCM audio.

**Tests first:** before implementation, the required two test files yielded
`48 failed, 47 passed, 15 errors` (new defaults/prices/adapter absent), using
fake sockets only. Two additional regressions for text-task exclusion and
full output capacity failed before their fixes. New tests include every
preset, endpoint contracts/access/caps, all four routing dates, saved/env
choices, WAV decoding and chunk order, actual SQLite ledger writes, refused
unpriced calls, cancellation, and an actual short deadline against a silent
fake socket. No live OpenAI calls were made.

**Final verification (27 Nov 2026):**

- `.venv/bin/python -m pytest backend/tests/test_hk3_model_retirement.py backend/tests/test_voice_mig.py -v`:
  **127 passed**, 14 warnings, 2.51s. All provider traffic mocked.
- `./check.sh full` selected this worktree's executable `.venv/bin/python`:
  **5,746 passed, 399 skipped, 220 subtests passed**; all five gates green.
  The one gate skip is ESLint (no lint script), as on the baseline. Existing
  deprecation warnings remain. The complete command output follows.
- `git diff --check`: clean. Test-created root `data.db` removed after checks;
  no `data.db` remains in the worktree. No commit, push, deployment or live call.

```text
------------------------------------------------------------
  FRONTEND
------------------------------------------------------------
  PASS  tsc --noEmit
  SKIP  eslint  (no lint script in package.json)
------------------------------------------------------------
  BACKEND
------------------------------------------------------------
  PASS  python syntax (py_compile)
        All checks passed!
  PASS  ruff
            now = datetime.utcnow()

        backend/tests/test_plan_enforcement.py::test_admin_exception_requires_platform_admin_not_paid_plan[True-whatsapp_briefing_api-route1-PUT]
          /Users/michaelrickards/dev/bh2-VOICE-MIG/backend/whatsapp_briefing_api.py:678: DeprecationWarning: datetime.datetime.utcnow() is deprecated and scheduled for removal in a future version. Use timezone-aware objects to represent datetimes in UTC: datetime.datetime.now(datetime.UTC).
            now = datetime.utcnow().isoformat()

        backend/tests/test_stripe_webhook_correctness.py: 48 warnings
          /Users/michaelrickards/dev/bh2-VOICE-MIG/backend/main.py:1208: DeprecationWarning: datetime.datetime.utcnow() is deprecated and scheduled for removal in a future version. Use timezone-aware objects to represent datetimes in UTC: datetime.datetime.now(datetime.UTC).
            business.last_stripe_event_at = datetime.utcnow()

        backend/tests/test_stripe_webhook_correctness.py::TestCheckoutIsDeduplicatedToo::test_a_replayed_checkout_applies_once
        backend/tests/test_stripe_webhook_correctness.py::TestCheckoutIsDeduplicatedToo::test_a_checkout_is_recorded_in_the_audit_table
          /Users/michaelrickards/dev/bh2-VOICE-MIG/backend/main.py:1099: DeprecationWarning: datetime.datetime.utcnow() is deprecated and scheduled for removal in a future version. Use timezone-aware objects to represent datetimes in UTC: datetime.datetime.now(datetime.UTC).
            business.last_stripe_event_at = datetime.utcnow()

        backend/tests/test_tenant_isolation_backend_path.py: 55 warnings
          /Users/michaelrickards/dev/business-hero-2/.venv/lib/python3.12/site-packages/sqlalchemy/engine/cursor.py:1201: DeprecationWarning: The default date converter is deprecated as of Python 3.12; see the sqlite3 documentation for suggested replacement recipes
            rows = dbapi_cursor.fetchall()

        backend/tests/test_tenant_isolation_backend_path.py: 60 warnings
          /Users/michaelrickards/dev/business-hero-2/.venv/lib/python3.12/site-packages/sqlalchemy/engine/cursor.py:1201: DeprecationWarning: The default timestamp converter is deprecated as of Python 3.12; see the sqlite3 documentation for suggested replacement recipes
            rows = dbapi_cursor.fetchall()

        -- Docs: https://docs.pytest.org/en/stable/how-to/capture-warnings.html
        5746 passed, 399 skipped, 125844 warnings, 220 subtests passed in 172.75s (0:02:52)
  PASS  pytest
------------------------------------------------------------
  PREFLIGHT (deploy traps)
------------------------------------------------------------

        TRAP 1 — requirements.txt sync
          PASS  every backend dep is present in root requirements.txt

        TRAP 2 — trailing newline on requirements.txt
          PASS  trailing newline present

        TRAP 3 — repo location
          PASS  repo is outside CloudStorage/Dropbox

        TRAP 4 — create_all() RLS drift warning
          PASS  no models.py changes on this branch
                comparison base: origin/main

        TRAP 5 — secret scan on staged/changed files
          PASS  no secret patterns in changed files

        PREFLIGHT PASSED — safe to push.

  PASS  preflight
------------------------------------------------------------
  5 passed   0 failed   1 skipped
  Green. Safe to proceed.
------------------------------------------------------------
```

**Manual staging confirmation (not performed by automated checks):** in Aria,
play one voice reply and check its transcript; in receptionist settings and
admin onboarding, play the preset previews, specifically `nova_american`;
then make the ticket's staging receptionist test call on that preset and
check its transcript. Also confirm a question supplied to `/v1/tts` is read
rather than answered and WAV audio plays. The full check cannot prove browser
playback, verbatim model obedience, accent quality or provider support for
Nova. No staging or production call was triggered by the builder.

- Status: approved (Claude Code review 1, after fixes)

### Builder escalation — 27 Nov 2026 (AGENTS.md §8)

Stopped before writing tests or implementation: repository evidence conflicts
with decision 5's premise that all live receptionist voices already exist in
Realtime. This work serves North Star P3 / Phase 2 (voice), but cannot meet both
preview/call parity and the prohibition on changing live receptionist voices
for the Nova preset under the recorded Step 0 findings.

Evidence:

- `backend/services/voice_presets.py:163–171`: `nova_american` is an active,
  verified preset whose `base_voice` is `nova`. Nova is also listed in
  `KNOWN_STABLE_REALTIME_VOICES` at line 27.
- `backend/receptionist_api.py:1190–1191,1293`: live call setup resolves the
  preset and returns its base voice unchanged.
- `backend/receptionist_call_handler.py:776,866`: the handler takes that voice
  and sends it in `session.audio.output.voice`.
- Step 0 says Nova is unavailable in Realtime; decision 4 maps Nova to Shimmer
  in the new speech module. Consequently Nova's preview would use Shimmer
  while its live call would still request Nova.

Decision needed from Mike: explicitly accept the Nova preview/live-call mismatch
for this ticket and defer the live preset repair, or authorize a scoped change
to the live Nova preset/voice mapping and amend the session snapshot exception
and the live-voice non-goal accordingly. The builder has not selected either
option or changed the approved model names/session fields.

Read-only checks also found no `/v1/tts` caller in the current frontend source.
Both preview UIs (`ReceptionistTab.tsx:291–293` and
`AdminOnboardingWizard.tsx:244–246`) play the response Blob through an object
URL, so they already respect the returned MIME type.

The ticket's outstanding price confirmation was resolved: OpenAI's
[pricing page](https://developers.openai.com/api/docs/pricing), read 27 Nov
2026, lists `gpt-realtime-2.1-mini` text input/output at $0.60/$2.40 per million
tokens and audio input/output at $10/$20 per million. No provider call was made.

Only this ticket was edited. No implementation or required migration tests
have been written; this is not ready for review. No push or deployment.

### Verification of the documentation-only escalation

`./check.sh full` used the executable `.venv/bin/python` selected by the script.
This verifies the unchanged application baseline, not the unimplemented migration.
No behavioural click test applies to this documentation-only change.

```text
------------------------------------------------------------
  FRONTEND
------------------------------------------------------------
  PASS  tsc --noEmit
  SKIP  eslint  (no lint script in package.json)
------------------------------------------------------------
  BACKEND
------------------------------------------------------------
  PASS  python syntax (py_compile)
        All checks passed!
  PASS  ruff
            now = datetime.utcnow()

        backend/tests/test_plan_enforcement.py::test_admin_exception_requires_platform_admin_not_paid_plan[True-whatsapp_briefing_api-route1-PUT]
          /Users/michaelrickards/dev/bh2-VOICE-MIG/backend/whatsapp_briefing_api.py:678: DeprecationWarning: datetime.datetime.utcnow() is deprecated and scheduled for removal in a future version. Use timezone-aware objects to represent datetimes in UTC: datetime.datetime.now(datetime.UTC).
            now = datetime.utcnow().isoformat()

        backend/tests/test_stripe_webhook_correctness.py: 48 warnings
          /Users/michaelrickards/dev/bh2-VOICE-MIG/backend/main.py:1209: DeprecationWarning: datetime.datetime.utcnow() is deprecated and scheduled for removal in a future version. Use timezone-aware objects to represent datetimes in UTC: datetime.datetime.now(datetime.UTC).
            business.last_stripe_event_at = datetime.utcnow()

        backend/tests/test_stripe_webhook_correctness.py::TestCheckoutIsDeduplicatedToo::test_a_replayed_checkout_applies_once
        backend/tests/test_stripe_webhook_correctness.py::TestCheckoutIsDeduplicatedToo::test_a_checkout_is_recorded_in_the_audit_table
          /Users/michaelrickards/dev/bh2-VOICE-MIG/backend/main.py:1100: DeprecationWarning: datetime.datetime.utcnow() is deprecated and scheduled for removal in a future version. Use timezone-aware objects to represent datetimes in UTC: datetime.datetime.now(datetime.UTC).
            business.last_stripe_event_at = datetime.utcnow()

        backend/tests/test_tenant_isolation_backend_path.py: 55 warnings
          /Users/michaelrickards/dev/business-hero-2/.venv/lib/python3.12/site-packages/sqlalchemy/engine/cursor.py:1201: DeprecationWarning: The default date converter is deprecated as of Python 3.12; see the sqlite3 documentation for suggested replacement recipes
            rows = dbapi_cursor.fetchall()

        backend/tests/test_tenant_isolation_backend_path.py: 60 warnings
          /Users/michaelrickards/dev/business-hero-2/.venv/lib/python3.12/site-packages/sqlalchemy/engine/cursor.py:1201: DeprecationWarning: The default timestamp converter is deprecated as of Python 3.12; see the sqlite3 documentation for suggested replacement recipes
            rows = dbapi_cursor.fetchall()

        -- Docs: https://docs.pytest.org/en/stable/how-to/capture-warnings.html
        5668 passed, 399 skipped, 125833 warnings, 220 subtests passed in 173.66s (0:02:53)
  PASS  pytest
------------------------------------------------------------
  PREFLIGHT (deploy traps)
------------------------------------------------------------

        TRAP 1 — requirements.txt sync
          PASS  every backend dep is present in root requirements.txt

        TRAP 2 — trailing newline on requirements.txt
          PASS  trailing newline present

        TRAP 3 — repo location
          PASS  repo is outside CloudStorage/Dropbox

        TRAP 4 — create_all() RLS drift warning
          PASS  no models.py changes on this branch
                comparison base: origin/main

        TRAP 5 — secret scan on staged/changed files
          PASS  no secret patterns in changed files

        PREFLIGHT PASSED — safe to push.

  PASS  preflight
------------------------------------------------------------
  5 passed   0 failed   1 skipped
  Green. Safe to proceed.
------------------------------------------------------------
```

### Local commit blocked by workspace permissions

The requested local commit was attempted on `ticket/VOICE-MIG` with message
`docs(VOICE-MIG): record Nova preset escalation` and final trailer
`Co-Authored-By: Codex <noreply@openai.com>`. `git add` failed before staging:

```text
fatal: Unable to create '/Users/michaelrickards/dev/business-hero-2/.git/worktrees/bh2-VOICE-MIG/index.lock': Operation not permitted
```

The worktree Git metadata is outside this session's writable roots; approval
escalation is unavailable. A session with write access to that worktree metadata
is needed to commit. The ticket edit remains unstaged; no commit or push occurred.

### Escalation resolved (Claude Code, 27 Nov 2026), no change to live calls

- **Previews use exactly the voice the live call would use** (the preset's `base_voice`, resolved by the same code path as call setup, `receptionist_api` ~1190), through the same Realtime API. There is **no** voice mapping for previews. Preview/call parity is then by construction: if `nova` works on calls (the code records it as confirmed on the realtime path, `KNOWN_STABLE_REALTIME_VOICES`, even though OpenAI's reference list omits it), it works in the preview; if it ever stops, the preview fails the same way and shows it.
- **The nova→shimmer, onyx→cedar, fable→ballad mapping applies only to `/v1/tts`**, whose `voice` parameter came from the Speech API's list. (Codex found no current frontend caller of `/v1/tts`; keep its contract for other clients.)
- **Live calls are unchanged** apart from the transcription model name, as the ticket requires. The `nova_american` preset isn't touched.
- **Staging check added:** a `nova_american` preview, and one staging call on it. If either fails, that's a separate ticket to retire the preset (Mike's decision), not part of VOICE-MIG.
- Builder: write tests and code now. Don't commit (the sandbox can't write the shared Git metadata); leave changes in the worktree and Claude Code commits them.

### Review 1 fixes (27 Nov 2026)

All four findings in `audits/VOICE-MIG-CLAUDE-CODE-REVIEW-1.md` addressed under
the amended timeout decision. Serves North Star P3 / Phase 2, P7 and correctness.

1. Separate 30-second connection and session-setup deadlines; stream deadline
   `min(300, 30 + len(text) * 0.06)`. Regression tests observe 30.3 seconds for
   five characters, 275.76 for 4,096, and the 300-second cap. Staging checklist
   now requires timing a ~4,000-character read-aloud.
2. No ledger entry before the text item is sent. Session rejection, setup
   timeout and cancellation are uncharged; failures after sending the item
   retain conservative costing. Preview retry expectations updated accordingly.
3. `_assert_ai_access` returns the gated business (None for platform admins);
   `/v1/tts` passes its ID through the router. Tests exercise the real helper,
   endpoint and SQLite ledger, verifying business attribution and admin platform
   attribution without changing access enforcement.
4. Kept `max_output_tokens: "inf"` and corrected the comment, using the review's
   alternative: GA integer caps only reach 4,096; the model's finite 32,000-token
   limit justifies the unknown-usage cost bound. The existing full-output-capacity
   regression remains meaningful and passes.

**Tests first:** updated/new regression cases failed before implementation:
`10 failed, 69 passed` in `test_voice_mig.py` (2.64s). The full-output-capacity
regression already passed because finding 4 is a comment correction.

**Focused verification:** `.venv/bin/python -m pytest backend/tests/test_hk3_model_retirement.py backend/tests/test_voice_mig.py -q`:
`135 passed, 24 warnings in 2.60s`. All provider traffic mocked.

**Independent review:** a separate read-only Codex reviewer found no defects in
the code/test diff. Claude Code remains the ticket reviewer.

**Review 1 full verification:** `./check.sh full`, using the executable
worktree `.venv/bin/python` (Python 3.12.14), exited 0. Output (trailing whitespace removed):

```text
------------------------------------------------------------
  FRONTEND
------------------------------------------------------------
  PASS  tsc --noEmit
  SKIP  eslint  (no lint script in package.json)
------------------------------------------------------------
  BACKEND
------------------------------------------------------------
  PASS  python syntax (py_compile)
        All checks passed!
  PASS  ruff
            now = datetime.utcnow()

        backend/tests/test_plan_enforcement.py::test_admin_exception_requires_platform_admin_not_paid_plan[True-whatsapp_briefing_api-route1-PUT]
          /Users/michaelrickards/dev/bh2-VOICE-MIG/backend/whatsapp_briefing_api.py:678: DeprecationWarning: datetime.datetime.utcnow() is deprecated and scheduled for removal in a future version. Use timezone-aware objects to represent datetimes in UTC: datetime.datetime.now(datetime.UTC).
            now = datetime.utcnow().isoformat()

        backend/tests/test_stripe_webhook_correctness.py: 48 warnings
          /Users/michaelrickards/dev/bh2-VOICE-MIG/backend/main.py:1208: DeprecationWarning: datetime.datetime.utcnow() is deprecated and scheduled for removal in a future version. Use timezone-aware objects to represent datetimes in UTC: datetime.datetime.now(datetime.UTC).
            business.last_stripe_event_at = datetime.utcnow()

        backend/tests/test_stripe_webhook_correctness.py::TestCheckoutIsDeduplicatedToo::test_a_replayed_checkout_applies_once
        backend/tests/test_stripe_webhook_correctness.py::TestCheckoutIsDeduplicatedToo::test_a_checkout_is_recorded_in_the_audit_table
          /Users/michaelrickards/dev/bh2-VOICE-MIG/backend/main.py:1099: DeprecationWarning: datetime.datetime.utcnow() is deprecated and scheduled for removal in a future version. Use timezone-aware objects to represent datetimes in UTC: datetime.datetime.now(datetime.UTC).
            business.last_stripe_event_at = datetime.utcnow()

        backend/tests/test_tenant_isolation_backend_path.py: 55 warnings
          /Users/michaelrickards/dev/business-hero-2/.venv/lib/python3.12/site-packages/sqlalchemy/engine/cursor.py:1201: DeprecationWarning: The default date converter is deprecated as of Python 3.12; see the sqlite3 documentation for suggested replacement recipes
            rows = dbapi_cursor.fetchall()

        backend/tests/test_tenant_isolation_backend_path.py: 60 warnings
          /Users/michaelrickards/dev/business-hero-2/.venv/lib/python3.12/site-packages/sqlalchemy/engine/cursor.py:1201: DeprecationWarning: The default timestamp converter is deprecated as of Python 3.12; see the sqlite3 documentation for suggested replacement recipes
            rows = dbapi_cursor.fetchall()

        -- Docs: https://docs.pytest.org/en/stable/how-to/capture-warnings.html
        5754 passed, 399 skipped, 125854 warnings, 220 subtests passed in 172.02s (0:02:52)
  PASS  pytest
------------------------------------------------------------
  PREFLIGHT (deploy traps)
------------------------------------------------------------

        TRAP 1 — requirements.txt sync
          PASS  every backend dep is present in root requirements.txt

        TRAP 2 — trailing newline on requirements.txt
          PASS  trailing newline present

        TRAP 3 — repo location
          PASS  repo is outside CloudStorage/Dropbox

        TRAP 4 — create_all() RLS drift warning
          PASS  no models.py changes on this branch
                comparison base: origin/main

        TRAP 5 — secret scan on staged/changed files
          PASS  no secret patterns in changed files

        PREFLIGHT PASSED — safe to push.

  PASS  preflight
------------------------------------------------------------
  5 passed   0 failed   1 skipped
  Green. Safe to proceed.
------------------------------------------------------------
```

**Cleanup:** removed test-created `data.db`; no `data.db` remains in the
worktree. `git diff --check` is clean. No commit or push performed. Provider
playback and timing remain staging checks as specified under Verification.
