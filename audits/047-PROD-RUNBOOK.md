# 047 — RUNBOOK: messenger core (Mike's steps)

**For:** Mike. **Ticket:** MSG-1a (`docs/MSG-1-TICKET.md` §2). **Migration:** `backend/migrations/047_messenger_core.sql`. **Rollbacks:** `047_messenger_core_rollback_r1.sql`, `047_messenger_core_rollback_r2.sql`.

**What it does:**
- Adds five **empty, backend-only** tables for the messenger: turns, rounds, charges, tool calls and daily usage. Row-level security is on, and no browser role can read or write them.
- Adds columns to `assistant_conversations` and `assistant_messages`: title, pinned, kind, origin, summary, the deletion marks, and message kind and payload. Existing rows take the defaults. `last_message_at` is filled in from each conversation's newest message.
- Adds ownership columns to `aria_actions` (cards) and `tasks`, empty on every existing row. **Existing cards and tasks behave exactly as today.**
- Makes a conversation card visible only to its owner. Platform admins keep seeing legacy cards only.
- **Closes an existing gap:**
  - Today any signed-in member, and even the anonymous key, holds every privilege on `assistant_conversations` and `assistant_messages`.
  - The policies let any member of a business read and write anyone's Aria chats through the browser client.
  - 047 removes all browser privileges on both tables. The app never used them: the backend reads them with its own connection.

**What changes for users:** nothing visible. No app code uses the new tables or columns until MSG-1b, and the messenger stays off.

**Rehearsed locally**, 8 Dec 2026, on the PostgreSQL harness (`scripts/rls-local.sh up` saves the pre-047 catalog, then applies 047):
- `test_047_schema_rls.py`: **212 passed**;
- every RLS and tenant suite: 647 passed;
- STEP 0 reads `ready` before, `already applied` after, and `DRIFT` on the right table when a grant is added;
- VERIFY returns `all_ok = true`;
- the R2 rehearsal returns `047 R2 REHEARSAL OK` and leaves nothing behind.

**Risk:** RED, as all production SQL is. Each step is one transaction: it waits at most **5 seconds** for a lock and stops at **2 minutes**. It briefly locks the four existing tables, for milliseconds at today's sizes. If anything fails, nothing changes.

**Safety built in:**
- **STEP 1 checks itself first.** It refuses with `047 PRE: drift on <table>`, and changes nothing, unless every touched table is exactly as expected: its grants, policies and row-level security, and none of 047's columns.
- **Running it twice is harmless.** The second run sees 047 already applied and does nothing.

**When:** any time before the MSG-1b PR is merged.

**Order (AGENTS.md §7): staging first, then production. Each is a separate go-ahead.**
1. **Staging (`gzcrsrqmygublveuzqyg`):** STEP 0, STEP 0b, STEP 1, STEP 2, STEP 3 (re-run), then the **R1 rehearsal**, then STEP 1 and STEP 2 again, then the **R2 rehearsal**.
2. **Production (`business-hero`, `oxblcmwhuwtobdhsfgyi`):** STEP 0, STEP 0b, STEP 1, STEP 2 **only**.

**Run each step ONE AT A TIME** in the Supabase SQL editor. **Copy each step's result and paste it to me**, and I'll check it against the EXPECT. If anything matches STOP IF, stop and send me the output.

---

## STEP 0 — Read-only check: is the database ready?

```sql
WITH f AS (
  SELECT c.relname AS table_name, md5(
    c.relrowsecurity::text || '/' || c.relforcerowsecurity::text || '#' ||
    coalesce((SELECT string_agg(r.rolname || ':' || x.privilege_type, ',' ORDER BY r.rolname, x.privilege_type)
                FROM aclexplode(c.relacl) x JOIN pg_roles r ON r.oid = x.grantee
               WHERE r.rolname IN ('anon', 'authenticated') AND x.privilege_type <> 'MAINTAIN'), '') || '#' ||
    (SELECT count(*) FROM pg_attribute a, aclexplode(a.attacl) x JOIN pg_roles r ON r.oid = x.grantee
      WHERE a.attrelid = c.oid AND r.rolname IN ('anon', 'authenticated'))::text || '#' ||
    coalesce((SELECT string_agg(p.policyname || '|' || p.permissive || '|' || p.cmd || '|' || p.roles::text || '|'
                     || coalesce(regexp_replace(p.qual, '\s+', '', 'g'), '-') || '|'
                     || coalesce(regexp_replace(p.with_check, '\s+', '', 'g'), '-'), ';' ORDER BY p.policyname)
                FROM pg_policies p WHERE p.schemaname = 'public' AND p.tablename = c.relname), '')) AS fp
  FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace AND n.nspname = 'public'
  WHERE c.relname IN ('assistant_conversations', 'assistant_messages', 'aria_actions', 'tasks') AND c.relkind = 'r'),
e(table_name, pre, post) AS (VALUES
  ('aria_actions', 'fad13656168900a19b209cc0bbe665ee', '3a22d111fae66b32d0073b397f06ab4a'),
  ('assistant_conversations', 'eaaa964c885e15fc380c08f3d9dd755a', 'f2761f6a8658aeba5ddcbedbe77e9fb3'),
  ('assistant_messages', '9acdef5cf0df4b879043b5c8d5f3cac4', '5e30cfca6af29f7f09b9354edbb0b704'),
  ('tasks', 'ecb9cd722ea92d2327252dde565a132b', 'ecb9cd722ea92d2327252dde565a132b'))
SELECT e.table_name,
       CASE WHEN to_regclass('public.assistant_turns') IS NULL AND f.fp = e.pre THEN 'ready'
            WHEN to_regclass('public.assistant_turns') IS NOT NULL AND f.fp = e.post THEN 'already applied'
            ELSE 'DRIFT' END AS state,
       (SELECT reltuples::bigint FROM pg_class WHERE oid = to_regclass('public.' || e.table_name)) AS approx_rows,
       f.fp
FROM e LEFT JOIN f USING (table_name) ORDER BY 1;
```

**EXPECT:** four rows. `state` is **ready** on every row.

**STOP IF:** any row says **DRIFT** or has an empty `fp`, or any row says `already applied` when you haven't run STEP 1. Send me the four rows: the `fp` column tells me exactly what differs.

---

## STEP 0b — Read-only before-snapshot

```sql
SELECT md5(snapshot::text) AS snapshot_md5 FROM (
WITH touched(t) AS (VALUES ('assistant_conversations'), ('assistant_messages'), ('aria_actions'), ('tasks'),
  ('assistant_turns'), ('assistant_turn_rounds'), ('assistant_turn_charges'), ('assistant_tool_calls'),
  ('messenger_daily_usage'))
SELECT jsonb_build_object(
  'columns', (SELECT jsonb_agg(jsonb_build_array(c.relname, a.attname, format_type(a.atttypid, a.atttypmod),
                                                 a.attnotnull, pg_get_expr(d.adbin, d.adrelid))
                               ORDER BY c.relname, a.attname)
                FROM pg_attribute a JOIN pg_class c ON c.oid = a.attrelid
                JOIN pg_namespace n ON n.oid = c.relnamespace AND n.nspname = 'public'
                LEFT JOIN pg_attrdef d ON d.adrelid = a.attrelid AND d.adnum = a.attnum
               WHERE c.relname IN (SELECT t FROM touched) AND a.attnum > 0 AND NOT a.attisdropped),
  'constraints', (SELECT jsonb_agg(jsonb_build_array(c.relname, k.conname, pg_get_constraintdef(k.oid))
                                   ORDER BY c.relname, k.conname)
                    FROM pg_constraint k JOIN pg_class c ON c.oid = k.conrelid
                    JOIN pg_namespace n ON n.oid = c.relnamespace AND n.nspname = 'public'
                   WHERE c.relname IN (SELECT t FROM touched)),
  'indexes', (SELECT jsonb_agg(jsonb_build_array(tablename, indexname, indexdef) ORDER BY tablename, indexname)
                FROM pg_indexes WHERE schemaname = 'public' AND tablename IN (SELECT t FROM touched)),
  'policies', (SELECT jsonb_agg(jsonb_build_array(tablename, policyname, permissive, cmd, roles::text, qual,
                                                  with_check) ORDER BY tablename, policyname)
                 FROM pg_policies WHERE schemaname = 'public' AND tablename IN (SELECT t FROM touched)),
  'table_grants', (SELECT jsonb_agg(jsonb_build_array(table_name, grantee, privilege_type)
                                    ORDER BY table_name, grantee, privilege_type)
                     FROM information_schema.role_table_grants
                    WHERE table_schema = 'public' AND table_name IN (SELECT t FROM touched)
                      AND grantee IN ('anon', 'authenticated', 'service_role')),
  'column_grants', (SELECT jsonb_agg(jsonb_build_array(table_name, column_name, grantee, privilege_type)
                                     ORDER BY table_name, column_name, grantee, privilege_type)
                      FROM information_schema.column_privileges
                     WHERE table_schema = 'public' AND table_name IN (SELECT t FROM touched)
                       AND grantee IN ('anon', 'authenticated')),
  'rls', (SELECT jsonb_agg(jsonb_build_array(c.relname, c.relrowsecurity, c.relforcerowsecurity) ORDER BY c.relname)
            FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace AND n.nspname = 'public'
           WHERE c.relname IN (SELECT t FROM touched)),
  'new_tables', (SELECT jsonb_agg(jsonb_build_array(t, to_regclass('public.' || t) IS NOT NULL) ORDER BY t)
                   FROM unnest(ARRAY['assistant_turns', 'assistant_turn_rounds', 'assistant_turn_charges',
                                     'assistant_tool_calls', 'messenger_daily_usage']) AS t)
) AS snapshot
) s;
```

**EXPECT:** one 32-character value. **Note it as B.** On staging, the R1 rehearsal must return exactly B again.

---

## STEP 1 — Apply (one transaction)

1. Type these three lines into an empty SQL editor:
   ```sql
   BEGIN;
   SET LOCAL lock_timeout = '5s';
   SET LOCAL statement_timeout = '120s';
   ```
2. Open **`backend/migrations/047_messenger_core.sql`**. Select all of it (about 290 lines), copy it, and paste it **under** those lines.
3. On a new line at the very end, type `COMMIT;`
4. Run it **once**.

**EXPECT:** *Success. No rows returned.*

**STOP IF:** any error. For example:
- `047 PRE: drift on …` means the check found a difference;
- `canceling statement due to lock timeout`.

It's one transaction, so nothing will have changed. Send me the whole error, including its DETAIL line.

---

## STEP 2 — VERIFY (read-only)

```sql
WITH new_t(t) AS (VALUES ('assistant_turns'), ('assistant_turn_rounds'), ('assistant_turn_charges'),
                         ('assistant_tool_calls'), ('messenger_daily_usage')),
     closed_t(t) AS (SELECT t FROM new_t UNION ALL VALUES ('assistant_conversations'), ('assistant_messages')),
     chk AS (SELECT
  (SELECT count(*) FROM new_t WHERE to_regclass('public.' || t) IS NOT NULL) AS new_tables,
  (SELECT count(*) FROM closed_t JOIN pg_class c ON c.oid = to_regclass('public.' || t) WHERE c.relrowsecurity) AS rls_on,
  (SELECT count(*) FROM information_schema.role_table_grants WHERE table_schema = 'public'
      AND table_name IN (SELECT t FROM closed_t) AND grantee IN ('anon', 'authenticated')) AS client_grants,
  (SELECT count(*) FROM information_schema.column_privileges WHERE table_schema = 'public'
      AND table_name IN (SELECT t FROM closed_t) AND grantee IN ('anon', 'authenticated')) AS client_column_grants,
  (SELECT count(*) FROM pg_policies WHERE schemaname = 'public' AND tablename IN (SELECT t FROM new_t)) AS new_table_policies,
  (SELECT string_agg(policyname || ' ' || cmd || ' ' || regexp_replace(qual, '\s+', '', 'g'), '; ' ORDER BY policyname)
     FROM pg_policies WHERE schemaname = 'public' AND tablename IN ('assistant_conversations', 'assistant_messages')) AS assistant_policies,
  (SELECT regexp_replace(qual, '\s+', '', 'g') FROM pg_policies WHERE schemaname = 'public'
      AND tablename = 'aria_actions' AND policyname = 'aria_actions_member_read') AS card_policy,
  (SELECT count(*) FROM pg_policies WHERE schemaname = 'public' AND tablename = 'aria_actions') AS card_policies,
  (SELECT count(*) FROM pg_policies WHERE schemaname = 'public' AND tablename = 'tasks') AS task_policies,
  (SELECT count(*) FROM pg_constraint WHERE conname IN (
     'assistant_conversations_kind_chk', 'assistant_conversations_origin_chk', 'assistant_conversations_title_len_chk',
     'assistant_conversations_summary_len_chk', 'assistant_messages_kind_chk', 'assistant_turns_state_chk',
     'assistant_turns_client_turn_id_len_chk', 'assistant_turns_reserved_credits_chk', 'assistant_turns_reserved_pence_chk',
     'assistant_turns_settled_credits_chk', 'assistant_turns_settled_chk', 'assistant_turn_rounds_outcome_chk',
     'assistant_turn_rounds_round_chk', 'assistant_turn_rounds_attempt_chk', 'assistant_turn_charges_kind_chk',
     'assistant_turn_charges_state_chk', 'assistant_turn_charges_worst_pence_chk', 'assistant_turn_charges_pence_chk',
     'assistant_turn_charges_tokens_chk', 'assistant_tool_calls_state_chk', 'assistant_tool_calls_owner_chk',
     'messenger_daily_usage_counters_chk', 'aria_actions_owner_chk') AND convalidated) AS named_checks,
  (SELECT count(*) FROM pg_indexes WHERE schemaname = 'public' AND indexname IN (
     'assistant_turns_client_uq', 'assistant_turns_one_active_uq', 'assistant_turn_rounds_attempt_uq',
     'assistant_turn_charges_seq_uq', 'assistant_tool_calls_operation_key_key', 'assistant_tool_calls_sequence_uq',
     'assistant_tool_calls_target_uq', 'messenger_daily_usage_pkey', 'aria_actions_operation_key_uq',
     'tasks_operation_key_uq')) AS named_uniques,
  (SELECT count(*) FROM public.aria_actions WHERE owner_user_id IS NOT NULL) AS private_cards,
  (SELECT count(*) FROM public.assistant_conversations WHERE origin <> 'legacy') AS messenger_conversations,
  (SELECT count(*) FROM public.assistant_conversations c WHERE last_message_at IS DISTINCT FROM
     (SELECT max(created_at) FROM public.assistant_messages m WHERE m.conversation_id = c.id)) AS backfill_mismatches)
SELECT *, (new_tables = 5 AND rls_on = 7 AND client_grants = 0 AND client_column_grants = 0 AND new_table_policies = 0
           AND assistant_policies = 'assistant_conversations_owner_read SELECT (user_id=auth.uid()); assistant_messages_owner_read SELECT (user_id=auth.uid())'
           AND card_policy = '((is_business_member(auth.uid(),business_id)AND((owner_user_idISNULL)OR(owner_user_id=auth.uid())))OR(is_platform_admin(auth.uid())AND(owner_user_idISNULL)))'
           AND card_policies = 1 AND task_policies = 5 AND named_checks = 23 AND named_uniques = 10
           AND private_cards = 0 AND messenger_conversations = 0 AND backfill_mismatches = 0) AS all_ok
FROM chk;
```

**EXPECT:** one row, with **`all_ok` = true**. In detail:
- `new_tables` 5, `rls_on` 7, `client_grants` 0, `client_column_grants` 0 and `new_table_policies` 0;
- `assistant_policies` lists the two `_owner_read` policies;
- `card_policies` 1, `task_policies` 5, `named_checks` 23 and `named_uniques` 10;
- `private_cards` 0, `messenger_conversations` 0 and `backfill_mismatches` 0.

**STOP IF:** `all_ok` is false. Send me the row.

---

## STEP 3 — Re-run (staging only): proves a second run is harmless

Repeat STEP 1 exactly, then STEP 0.

**EXPECT:** STEP 1 gives *Success* again. STEP 0 now says **already applied** on all four rows.

---

## R1 rehearsal (staging only): the full undo

1. Type `BEGIN;` and `SET LOCAL lock_timeout = '5s';` into an empty editor.
2. Paste **all of `backend/migrations/047_messenger_core_rollback_r1.sql`** under them.
3. Type `COMMIT;` at the end, and run it.
4. Run **STEP 0b** again.

**EXPECT:**
- *Success*;
- STEP 0b returns **exactly B**;
- STEP 0 says **ready** on all four rows.

**STOP IF:** any of these happens:
- the error `047 R1: messenger data exists`. That means R1 refused to remove messenger data. Nothing changed; tell me.
- any other error;
- STEP 0b doesn't return B.

**Then re-apply:** run STEP 1 and STEP 2 again. Staging stays on 047.

**On production:** run R1 only if I ask, and only before any messenger data exists. R1 checks this itself.

---

## R2 rehearsal (staging only): rolling back with messenger data

R2 is the rollback used **once messenger data exists**. It turns the messenger off and expires every proposed private card. It deletes nothing, re-exposes nothing, and keeps every revoked privilege.

1. **Check first that the editor runs a paste as one transaction.** Run this:
   ```sql
   SELECT set_config('bh047.tx', txid_current()::text, true);
   SELECT current_setting('bh047.tx', true) = txid_current()::text AS one_transaction;
   ```
   **EXPECT:** `one_transaction` = **true**. **STOP IF** false. Tell me, and don't run step 2.
2. Open **`audits/047-staging-r2-rehearsal.sql`**, paste **all** of it (no BEGIN or COMMIT), and run it once.

The script adds a test business on staging, with three test users, private cards in every state, a turn, a task and a deleted-conversation tombstone. It turns the messenger on for that business, runs R2 **exactly as in the file**, and then checks what each person can see through the database's own rules:
- the owner;
- another member;
- a platform admin.

**It always ends with an error, on purpose.** The error undoes everything, so nothing it added or changed survives.

**EXPECT:** an error that starts **`047 R2 REHEARSAL OK:`**.

**STOP IF:** the error starts `047 R2 REHEARSAL FAILED:`, or it's any other error. Send me the whole message.

**Then run STEP 0.** It must still say **already applied**: the rehearsal left nothing behind.

**What the rehearsal doesn't cover: the API.** Today the backend reads cards with its own connection and filters by business only, not by owner (`aria_actions.py` list and get). So **private cards need MSG-1b's owner filter on every card endpoint** (ticket §3.7) before any exist. Only MSG-1b creates them, so 1a alone is safe.

That's a change to the ticket's 1a completion evidence. The API check, as another member and as a platform admin, moves to the MSG-1b staging rehearsal, where the filter exists to be tested. It's recorded in the ticket's §2.

---

## Production

After staging is complete and saved in `audits/047-STAGING-REHEARSAL.md`, with your separate go-ahead, run **STEP 0, STEP 0b, STEP 1 and STEP 2** on production. Paste me each result, and I'll record them below.

### Production output

_(to be filled in)_
