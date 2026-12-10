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
- STEP 0 reads `ready` before, `already applied` after, and `DRIFT` on the right table when something differs;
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

**Every step is one ready-made file in `audits/047-run/`. Nothing to type.** For each step:
1. Open the file on GitHub (branch `ticket/MSG-1a-migration-047`).
2. Click **Copy raw file** (the copy icon at the top right of the file).
3. In Supabase, open an **empty** SQL editor, check the project name, paste, and press **Run** once.
4. Paste the result to me. I'll check it against the EXPECT. If anything matches STOP IF, stop and send me the output.

| Step | File |
|---|---|
| STEP 0 | `1-check-ready.sql` |
| STEP 0b | `2-snapshot-before.sql` |
| STEP 1 | `3-apply.sql` |
| STEP 2 | `4-verify.sql` |
| Staging key fix (only if STEP 1 says a table has no primary key) | `staging-fix-keys.sql` |
| R1 rehearsal | `staging-undo-R1.sql` |
| R2 rehearsal | `staging-R2-1-one-transaction.sql`, then `staging-R2-2-rehearsal.sql` |
| R2 on production (only if I ask) | `production-R2-only-if-Claude-asks.sql` |

The query blocks below are the same queries, for reference; the files are built from them and from the migration files (`scripts/build_047_run.py`), and a test fails if they ever differ.

---

## STEP 0 — Read-only check: is the database ready?

```sql
WITH f AS (
  WITH spec(t, cols) AS (VALUES
    ('assistant_conversations', ARRAY['title', 'pinned', 'archived_at', 'last_message_at', 'kind', 'origin', 'summary',
                                      'summary_sources', 'summary_through', 'deleting_at', 'deleted_at']),
    ('assistant_messages', ARRAY['kind', 'payload', 'turn_id']),
    ('aria_actions', ARRAY['owner_user_id', 'conversation_id', 'operation_key', 'created_via']),
    ('tasks', ARRAY['created_by_user_id', 'conversation_id', 'operation_key', 'created_via']),
    ('assistant_turns', NULL::text[]), ('assistant_turn_rounds', NULL), ('assistant_turn_charges', NULL),
    ('assistant_tool_calls', NULL), ('messenger_daily_usage', NULL)),
  rel AS (SELECT s.t, s.cols, c.oid, c.relowner, c.relrowsecurity, c.relforcerowsecurity, c.relacl
            FROM spec s LEFT JOIN pg_class c ON c.oid = to_regclass('public.' || s.t)),
  parts AS (SELECT rel.t, rel.cols IS NULL AS is_new, rel.oid IS NULL AS absent, concat_ws(' # ',
    rel.relrowsecurity::text || '/' || rel.relforcerowsecurity::text,
    (SELECT string_agg(g.who || ':' || g.privs, ',' ORDER BY g.who)
       FROM (SELECT CASE WHEN x.grantee = 0 THEN 'PUBLIC' ELSE pg_get_userbyid(x.grantee) END AS who,
                    string_agg(x.privilege_type || CASE WHEN x.is_grantable THEN '*' ELSE '' END, '/'
                               ORDER BY x.privilege_type) AS privs
               FROM aclexplode(rel.relacl) x
              WHERE (x.privilege_type <> 'MAINTAIN' OR x.grantee = 0 OR x.is_grantable) AND x.grantee <> rel.relowner
                AND (rel.cols IS NULL OR x.grantee = 0
                     OR pg_get_userbyid(x.grantee) IN ('anon', 'authenticated', 'service_role'))
              GROUP BY 1) g),
    (SELECT count(*) FROM pg_attribute a, aclexplode(a.attacl) x
      WHERE a.attrelid = rel.oid AND (rel.cols IS NULL OR x.grantee = 0 OR pg_get_userbyid(x.grantee) IN ('anon', 'authenticated')))::text,
    (SELECT string_agg(p.policyname || '|' || p.permissive || '|' || p.cmd || '|' || p.roles::text || '|'
                       || coalesce(regexp_replace(p.qual, '\s+', '', 'g'), '-') || '|'
                       || coalesce(regexp_replace(p.with_check, '\s+', '', 'g'), '-'), ';' ORDER BY p.policyname)
       FROM pg_policies p WHERE p.schemaname = 'public' AND p.tablename = rel.t),
    (SELECT string_agg(a.attname || ':' || format_type(a.atttypid, a.atttypmod) || ':' || a.attnotnull::text || ':'
                       || coalesce(pg_get_expr(d.adbin, d.adrelid), '-'), ',' ORDER BY a.attname)
       FROM pg_attribute a LEFT JOIN pg_attrdef d ON d.adrelid = a.attrelid AND d.adnum = a.attnum
      WHERE a.attrelid = rel.oid AND a.attnum > 0 AND NOT a.attisdropped
        AND (rel.cols IS NULL OR a.attname = ANY (rel.cols))),
    (SELECT string_agg(k.conname || ':' || pg_get_constraintdef(k.oid) || ':' || k.convalidated::text, ',' ORDER BY k.conname)
       FROM pg_constraint k
      WHERE k.conrelid = rel.oid
        AND (rel.cols IS NULL OR EXISTS (SELECT 1 FROM pg_attribute a WHERE a.attrelid = k.conrelid
                                            AND a.attnum = ANY (k.conkey) AND a.attname = ANY (rel.cols)))),
    (SELECT string_agg(i.relname || ':' || pg_get_indexdef(i.oid), ',' ORDER BY i.relname)
       FROM pg_index x JOIN pg_class i ON i.oid = x.indexrelid
      WHERE x.indrelid = rel.oid
        AND (rel.cols IS NULL OR EXISTS (SELECT 1 FROM pg_attribute a WHERE a.attrelid = x.indrelid
                                            AND a.attnum = ANY (x.indkey::int2[]) AND a.attname = ANY (rel.cols))))
    ) AS body FROM rel)
  SELECT t AS item, md5(body) AS fp FROM parts WHERE NOT is_new AND NOT absent
  UNION ALL
  SELECT 'new_tables', md5(string_agg(t || '=' || CASE WHEN absent THEN 'absent' ELSE body END, ' ; ' ORDER BY t))
    FROM parts WHERE is_new
), e(item, pre, post) AS (VALUES
  ('aria_actions', '17f1f8efe55b3c96c453fd60ff1d48aa', 'b1573fd73c30cb126fd59fcd80d8ffdd'),
  ('assistant_conversations', '2682803e76aae7b204a0b986387a3e36', '0cf55f45f13fb79a88cd0d9d9bc6ac08'),
  ('assistant_messages', '4404f01ec6d2298ce80d1ad40af8eed0', '0d81d22d4b12f031d8cc39c4c28a9f87'),
  ('new_tables', '9d91517e622ef2b31d5d68c8a6f07259', '395fea6f77bcf29c0195ded69d6f0bef'),
  ('tasks', '75afd83c43bac1539abdadc03026d5cc', '63bee1979f077ece61876bdf8bb12501'))
SELECT e.item,
       CASE WHEN f.fp = e.pre THEN 'ready' WHEN f.fp = e.post THEN 'already applied' ELSE 'DRIFT' END AS state,
       f.fp, current_setting('server_version') AS postgres
  FROM e LEFT JOIN f USING (item) ORDER BY 1;
```

**EXPECT:** five rows (the four tables 047 changes, and `new_tables`). `state` is **ready** on every row.

**STOP IF:** any row says **DRIFT** or has an empty `fp`, or any row says `already applied` when you haven't run STEP 1. Send me the five rows. Each `fp` is a fingerprint of that table's security settings, plus whatever 047 adds to it, so I can tell exactly where the difference is.

---

## STEP 0b — Read-only before-snapshot

```sql
SELECT md5(s.snapshot::text) AS snapshot_md5,
       (SELECT jsonb_object_agg(relname, relacl::text) FROM pg_class
         WHERE oid IN ('public.assistant_conversations'::regclass, 'public.assistant_messages'::regclass)) AS acl,
       s.snapshot
  FROM (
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

**EXPECT:** one row with three values:
- `snapshot_md5`: 32 characters. **Note it as B.**
- `acl`: the two chat tables' exact privileges. **Note it as A.**
- `snapshot`: the full before-picture of the nine tables. **Copy the whole row to me**, so it's kept with the record.

On staging, the R1 rehearsal must give back exactly B and A.

---

## STEP 1 — Apply (one transaction)

Run **`audits/047-run/3-apply.sql`** once. It already contains `BEGIN`, the time limits, the whole migration and `COMMIT`.

**EXPECT:** *Success. No rows returned.*

**STOP IF:** any error. For example:
- `047 PRE: drift on …` means the check found a difference;
- `047 PRE: assistant_conversations has no primary key on id` (or `businesses`): **on staging**, run **`staging-fix-keys.sql`** (its result must show `ok` for every table), then **STEP 0b again** and send me its result: that is the new before-snapshot (B) the R1 rehearsal must return to, because the repaired key stays. Then this step again. **On production**, stop and send it to me;
- `canceling statement due to lock timeout`.

It's one transaction, so nothing will have changed. Send me the whole error, including its DETAIL line.

---

## STEP 2 — VERIFY (read-only)

```sql
WITH f AS (
  WITH spec(t, cols) AS (VALUES
    ('assistant_conversations', ARRAY['title', 'pinned', 'archived_at', 'last_message_at', 'kind', 'origin', 'summary',
                                      'summary_sources', 'summary_through', 'deleting_at', 'deleted_at']),
    ('assistant_messages', ARRAY['kind', 'payload', 'turn_id']),
    ('aria_actions', ARRAY['owner_user_id', 'conversation_id', 'operation_key', 'created_via']),
    ('tasks', ARRAY['created_by_user_id', 'conversation_id', 'operation_key', 'created_via']),
    ('assistant_turns', NULL::text[]), ('assistant_turn_rounds', NULL), ('assistant_turn_charges', NULL),
    ('assistant_tool_calls', NULL), ('messenger_daily_usage', NULL)),
  rel AS (SELECT s.t, s.cols, c.oid, c.relowner, c.relrowsecurity, c.relforcerowsecurity, c.relacl
            FROM spec s LEFT JOIN pg_class c ON c.oid = to_regclass('public.' || s.t)),
  parts AS (SELECT rel.t, rel.cols IS NULL AS is_new, rel.oid IS NULL AS absent, concat_ws(' # ',
    rel.relrowsecurity::text || '/' || rel.relforcerowsecurity::text,
    (SELECT string_agg(g.who || ':' || g.privs, ',' ORDER BY g.who)
       FROM (SELECT CASE WHEN x.grantee = 0 THEN 'PUBLIC' ELSE pg_get_userbyid(x.grantee) END AS who,
                    string_agg(x.privilege_type || CASE WHEN x.is_grantable THEN '*' ELSE '' END, '/'
                               ORDER BY x.privilege_type) AS privs
               FROM aclexplode(rel.relacl) x
              WHERE (x.privilege_type <> 'MAINTAIN' OR x.grantee = 0 OR x.is_grantable) AND x.grantee <> rel.relowner
                AND (rel.cols IS NULL OR x.grantee = 0
                     OR pg_get_userbyid(x.grantee) IN ('anon', 'authenticated', 'service_role'))
              GROUP BY 1) g),
    (SELECT count(*) FROM pg_attribute a, aclexplode(a.attacl) x
      WHERE a.attrelid = rel.oid AND (rel.cols IS NULL OR x.grantee = 0 OR pg_get_userbyid(x.grantee) IN ('anon', 'authenticated')))::text,
    (SELECT string_agg(p.policyname || '|' || p.permissive || '|' || p.cmd || '|' || p.roles::text || '|'
                       || coalesce(regexp_replace(p.qual, '\s+', '', 'g'), '-') || '|'
                       || coalesce(regexp_replace(p.with_check, '\s+', '', 'g'), '-'), ';' ORDER BY p.policyname)
       FROM pg_policies p WHERE p.schemaname = 'public' AND p.tablename = rel.t),
    (SELECT string_agg(a.attname || ':' || format_type(a.atttypid, a.atttypmod) || ':' || a.attnotnull::text || ':'
                       || coalesce(pg_get_expr(d.adbin, d.adrelid), '-'), ',' ORDER BY a.attname)
       FROM pg_attribute a LEFT JOIN pg_attrdef d ON d.adrelid = a.attrelid AND d.adnum = a.attnum
      WHERE a.attrelid = rel.oid AND a.attnum > 0 AND NOT a.attisdropped
        AND (rel.cols IS NULL OR a.attname = ANY (rel.cols))),
    (SELECT string_agg(k.conname || ':' || pg_get_constraintdef(k.oid) || ':' || k.convalidated::text, ',' ORDER BY k.conname)
       FROM pg_constraint k
      WHERE k.conrelid = rel.oid
        AND (rel.cols IS NULL OR EXISTS (SELECT 1 FROM pg_attribute a WHERE a.attrelid = k.conrelid
                                            AND a.attnum = ANY (k.conkey) AND a.attname = ANY (rel.cols)))),
    (SELECT string_agg(i.relname || ':' || pg_get_indexdef(i.oid), ',' ORDER BY i.relname)
       FROM pg_index x JOIN pg_class i ON i.oid = x.indexrelid
      WHERE x.indrelid = rel.oid
        AND (rel.cols IS NULL OR EXISTS (SELECT 1 FROM pg_attribute a WHERE a.attrelid = x.indrelid
                                            AND a.attnum = ANY (x.indkey::int2[]) AND a.attname = ANY (rel.cols))))
    ) AS body FROM rel)
  SELECT t AS item, md5(body) AS fp FROM parts WHERE NOT is_new AND NOT absent
  UNION ALL
  SELECT 'new_tables', md5(string_agg(t || '=' || CASE WHEN absent THEN 'absent' ELSE body END, ' ; ' ORDER BY t))
    FROM parts WHERE is_new
), e(item, post) AS (VALUES
  ('aria_actions', 'b1573fd73c30cb126fd59fcd80d8ffdd'),
  ('assistant_conversations', '0cf55f45f13fb79a88cd0d9d9bc6ac08'),
  ('assistant_messages', '0d81d22d4b12f031d8cc39c4c28a9f87'),
  ('new_tables', '395fea6f77bcf29c0195ded69d6f0bef'),
  ('tasks', '63bee1979f077ece61876bdf8bb12501')),
chk AS (SELECT
  (SELECT count(*) FROM e JOIN f USING (item) WHERE f.fp = e.post) AS tables_as_expected,
  (SELECT count(*) FROM pg_class c, aclexplode(c.relacl) x
    WHERE c.oid IN ('public.assistant_conversations'::regclass, 'public.assistant_messages'::regclass, 'public.assistant_turns'::regclass, 'public.assistant_turn_rounds'::regclass, 'public.assistant_turn_charges'::regclass, 'public.assistant_tool_calls'::regclass, 'public.messenger_daily_usage'::regclass)
      AND (x.grantee = 0 OR pg_get_userbyid(x.grantee) IN ('anon', 'authenticated'))) AS client_privileges,
  (SELECT count(*) FROM unnest(ARRAY['assistant_turns', 'assistant_turn_rounds', 'assistant_turn_charges',
                                     'assistant_tool_calls', 'messenger_daily_usage']) t
    WHERE has_table_privilege('service_role', 'public.' || t, 'SELECT, INSERT, UPDATE, DELETE')) AS backend_tables,
  (obj_description('public.assistant_turns'::regclass, 'pg_class') LIKE '047 pre-047 client MAINTAIN holders%') AS maintain_recorded,
  (SELECT count(*) FROM public.aria_actions WHERE owner_user_id IS NOT NULL) AS private_cards,
  (SELECT count(*) FROM public.assistant_conversations WHERE origin <> 'legacy') AS messenger_conversations)
SELECT *, (tables_as_expected = 5 AND client_privileges = 0 AND backend_tables = 5 AND maintain_recorded
           AND private_cards = 0 AND messenger_conversations = 0) AS all_ok
  FROM chk;
```

**EXPECT:** one row, with **`all_ok` = true**. In detail:
- `tables_as_expected` 5: every touched table, and the five new ones, are exactly as 047 defines them. That covers every column, default, constraint, index, policy and privilege.
- `client_privileges` 0: no browser role, and no PUBLIC grant, holds anything on the seven closed tables.
- `backend_tables` 5;
- `maintain_recorded` true;
- `private_cards` 0 and `messenger_conversations` 0.

STEP 1 itself checks that `last_message_at` matches each conversation's newest message, while chat writes are paused, and refuses if not.

**STOP IF:** `all_ok` is false. Send me the row.

---

## STEP 3 — Re-run (staging only): proves a second run is harmless

Repeat STEP 1 exactly, then STEP 0.

**EXPECT:** STEP 1 gives *Success* again. STEP 0 now says **already applied** on all five rows.

---

## R1 rehearsal (staging only): the full undo

1. Run **`audits/047-run/staging-undo-R1.sql`** once (it carries its own `BEGIN` and `COMMIT`).
2. Run **STEP 0b** again.

**EXPECT:**
- *Success*;
- STEP 0b returns **exactly B and A**;
- STEP 0 says **ready** on all five rows.

**STOP IF:** any of these happens:
- the error `047 R1: messenger data exists`. That means R1 refused to remove messenger data. Nothing changed; tell me.
- any other error;
- STEP 0b doesn't return B and A.

**Then re-apply:** run STEP 1 and STEP 2 again. Staging stays on 047.

**On production:** run R1 only if I ask, and only before any messenger data exists. R1 checks this itself.

---

## R2 rehearsal (staging only): rolling back with messenger data

R2 is the rollback used **once messenger data exists**. It turns the messenger off and expires every proposed private card. It deletes nothing, re-exposes nothing, and keeps every revoked privilege.

1. **Check first that the editor runs a paste as one transaction.** Run **`audits/047-run/staging-R2-1-one-transaction.sql`** (the same as):
   ```sql
   SELECT set_config('bh047.tx', txid_current()::text, true);
   SELECT current_setting('bh047.tx', true) = txid_current()::text AS one_transaction;
   ```
   **EXPECT:** `one_transaction` = **true**. **STOP IF** false. Tell me, and don't run step 2.
2. Run **`audits/047-run/staging-R2-2-rehearsal.sql`** once (a copy of `audits/047-staging-r2-rehearsal.sql`).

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

## R2 on production: only if I ask

Use R2 only if messenger data exists and the messenger must be switched off. It deletes nothing and re-exposes nothing.

1. Run **`audits/047-run/production-R2-only-if-Claude-asks.sql`** once (it carries its own `BEGIN` and `COMMIT`).
2. Run STEP 2.

**EXPECT:**
- *Success*;
- STEP 2 still shows `client_privileges` 0 and `tables_as_expected` 5. `private_cards` may now be above 0: R2 keeps the cards.

**STOP IF:** any error. It's one transaction, so nothing will have changed.

---

## Production

After staging is complete and saved in `audits/047-STAGING-REHEARSAL.md`, with your separate go-ahead, run **STEP 0, STEP 0b, STEP 1 and STEP 2** on production. Paste me each result, and I'll record them below.

### Production output

Run by Mike on `business-hero` (`oxblcmwhuwtobdhsfgyi`), 10 Dec 2026, from `audits/047-run/`, with his separate go-ahead; each result checked by Claude.

| Step | Result |
|---|---|
| STEP 0 | all five `ready` |
| STEP 0b | `snapshot_md5` `d8954dac465c97acf6c19fa1651f4745` (production's pre-047 record, for R1) |
| STEP 1 | *Success. No rows returned.* (so production's primary keys were present: PRE checks them first) |
| STEP 2 | tables_as_expected 5, client_privileges 0, backend_tables 5, maintain_recorded true, private_cards 0, messenger_conversations 0, **all_ok true** |

**047 is applied on production.** The messenger stays off; no app code uses the new tables until MSG-1b.
