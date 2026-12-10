# 047 — staging rehearsal (MSG-1a)

**Project:** staging `gzcrsrqmygublveuzqyg`. **Run by:** Mike, 10 Dec 2026, from `audits/047-run/` (one file per step, pasted whole). **Checked by:** Claude, each result against the runbook's EXPECT.

## Result: complete, every step as expected

| # | Step | Result |
|---|---|---|
| 1 | STEP 0 | all five `ready`; fingerprints = 047's pre values (aria_actions `17f1f8ef…`, assistant_conversations `2682803e…`, assistant_messages `4404f01e…`, new_tables `9d91517e…`, tasks `75afd83c…`); PostgreSQL 17.6 |
| 2 | STEP 0b | `4cbb8821ed24d62ddd5f4b04eb1e5cce`. **Finding:** staging had no constraints at all on `assistant_conversations`, `assistant_messages` and `tasks` (no primary keys); only `aria_actions` had its own. Production's 028 baseline has them (AGENTS.md §3.9). |
| 3 | STEP 1 (first tries) | Failed atomically inside 047's DO block: `there is no unique constraint matching given keys for referenced table "assistant_conversations"`. Nothing changed. A hand-typed `` `COMMIT;` `` also failed (the backticks). Fixed in commits e04c518 and a7afef4: PRE now refuses by name, and every step is a ready file. Re-run: `047 PRE: assistant_conversations has no primary key on id; nothing changed`, as designed. |
| 4 | `staging-fix-keys.sql` | all five tables `ok` (added `assistant_conversations_pkey`, `assistant_messages_pkey`, `tasks_pkey`) |
| 5 | STEP 0b (new baseline B) | `03fc1982642daaf5aa01680ad1473916` (the first snapshot plus the three keys) |
| 6 | STEP 1 | Success |
| 7 | STEP 2 | `all_ok` true: tables_as_expected 5, client_privileges 0, backend_tables 5, maintain_recorded true, private_cards 0, messenger_conversations 0 |
| 8 | STEP 3 (re-run) | Success; STEP 0 all five `already applied`, fingerprints = 047's post values (`b1573fd7…`, `0cf55f45…`, `0d81d22d…`, `395fea6f…`, `63bee197…`) |
| 9 | R1 (full undo) | Success; STEP 0b `03fc1982642daaf5aa01680ad1473916` = B exactly |
| 10 | STEP 1 again | Success; STEP 2 `all_ok` true |
| 11 | R2 part 1 | `one_transaction` true |
| 12 | R2 rehearsal | `047 R2 REHEARSAL OK: owner sees 8 private cards; other member 0 (and 1 legacy); platform admin 0; proposed private card expired; 9 cards, turn, task, tombstone kept; messenger off everywhere; no client grants. Everything is now rolled back.` |
| 13 | STEP 0 | all five `already applied`: the rehearsal left nothing behind |

**Staging stays on 047.**

## For production

- Production's keys are expected (028 baseline). If they are missing, STEP 1 refuses by name and changes nothing; production then stops and comes back to Claude (no staging fix on production).
- Order: STEP 0, STEP 0b, STEP 1, STEP 2 only. A separate go-ahead from Mike.
- The API-level privacy check moves to the MSG-1b staging rehearsal (runbook, R2 section).
