# VOICE-MIG — Claude Code CODE review 1

Reviewed the uncommitted Codex build in `~/dev/bh2-VOICE-MIG` (on 4980ff0), against `docs/VOICE-MIG-TICKET.md` including the Step 0 findings and the escalation resolution. Codex reports `./check.sh full` green (5,746 passed) and 127 focused tests.

**What's right:** no retiring model can be sent after its date, whatever is saved or set (`resolve` filters speech/transcribe by `_usable`); the realtime session payloads for live calls change only the transcription model (snapshots); previews use the call's own resolved preset voice and accent, with no mapping; `/v1/tts` maps nova/onyx/fable only; every WebSocket attempt is costed, including failed and cancelled ones, by modality, with missing usage at a conservative bound; an unpriced model is refused before connecting; "retired" is logged once per model.

**Verdict: REQUEST CHANGES** (one P1, three P2).

1. **P1 — The 30-second deadline covers the whole read-aloud, but `/v1/tts` accepts 4,096 characters.**
   Where: `services/speech.py` `TIMEOUT_SECONDS = 30` around connect, session, and the whole audio stream.
   4,096 characters is roughly 4–5 minutes of speech. Realtime generation speed isn't documented; if it's near real time, long read-alouds will time out every time, after being charged.
   Change: make the deadline scale with the text: `min(300, 30 + len(text) * 0.06)` seconds for the audio stream (connect and session setup keep their own 30 s). Add a test that a 4,096-character text gets the long deadline and a short one the short deadline. Add to the staging checks: read aloud a ~4,000-character reply and record how long it takes.

2. **P2 — A session rejected before any text is sent is charged a full worst-case response.**
   Where: `speech.py` `finally`: `if ws is not None or attempted:` → `speech_cost(..., output_bound=MAX_OUTPUT_TOKENS)`.
   If `session.update` errors, no item was created and no response requested, yet the ledger records 32,000 output tokens at the audio rate (about 50p). Repeated failures inflate spend and can trip the alarm and kill thresholds.
   Change: when `attempted` is False, record nothing (no response was requested; nothing is billable). Keep the conservative bound once the item has been sent. Test both.

3. **P2 — `/v1/tts` doesn't attribute its cost to the business.**
   Where: `main.py` `text_to_speech` calls `ai_router.speech("speak", text, voice=voice)` with no `business_id`; `record_realtime_speech` then falls back to the context attribution or PLATFORM.
   Change: have `_assert_ai_access` return the resolved business (None for platform admins) and pass `business_id` to `ai_router.speech`. Test the recorded row's business.

4. **P2 — The output cap's comment contradicts the code.**
   Where: `speech.py`: the comment says to use the model's finite maximum, but the session sends `'max_output_tokens': 'inf'`.
   Change: either send the finite `MAX_OUTPUT_TOKENS` (preferred: it matches the cost bound) or correct the comment and the cost bound's justification. Keep `test_long_text_can_use_the_models_full_output_capacity` meaningful.

Not blocking, for the staging checks after merge: an Aria reply read aloud (short and ~4,000 characters), each receptionist preset preview including `nova_american`, a staging test call with its transcript checked (gpt-transcribe in a server-VAD session), and a read-aloud of "What's 2 + 2?" that must be read, not answered.

## Re-review after the fixes (Claude Code, 27 Nov 2026): APPROVE

All four findings fixed as asked, tests first:
1. Connect and session setup keep 30 s each; the audio stream gets `min(300, 30 + 0.06 × characters)` (ticket amended to match).
2. Nothing is recorded unless the text item was sent (`if attempted:`); after that, the conservative bound stays.
3. `_assert_ai_access` returns the business and `/v1/tts` passes `business_id` (None for platform admins).
4. The comment now explains the `"inf"` session cap and why 32,000 tokens stays the cost bound.

`./check.sh full` run by the reviewer: green, 5,755 passed, 398 skipped. Remaining verification is on staging after merge (the ticket's staging checks).
