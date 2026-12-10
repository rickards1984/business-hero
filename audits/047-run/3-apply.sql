-- 047 · STEP 1: apply 047
-- One transaction: if anything fails, nothing changes.
-- HOW: select ALL of this file (Cmd+A), copy, paste into an EMPTY Supabase SQL editor, press Run once.
-- Type nothing else. Check the project name at the top of Supabase first.

BEGIN;
SET LOCAL lock_timeout = '5s';
SET LOCAL statement_timeout = '120s';

-- 047 — MSG-1a: messenger core (docs/MSG-1-TICKET.md §2). Run by Mike from audits/047-PROD-RUNBOOK.md,
-- staging first. No transaction control here: the runbook wraps the whole file in one transaction.
--
-- What it does:
--   * five backend-only tables for the turn engine (turns, rounds, charges, tool calls, daily usage):
--     RLS on, no policies, no anon/authenticated privileges, service_role only;
--   * new columns on assistant_conversations and assistant_messages (defaults fill existing rows;
--     last_message_at is backfilled from each conversation's newest message);
--   * provenance columns on aria_actions and tasks (NULL on existing rows: legacy, business-wide, as today);
--   * conversation cards private to their owner (aria_actions_member_read narrowed);
--   * closes an existing gap: anon/authenticated lose every privilege on assistant_conversations and
--     assistant_messages, and the *_member_access policies become read-only owner policies.
--
-- It is ONE statement: a DO block that first checks the live state (the PRE check). Each touched table
-- must be exactly in the expected pre-047 state, or the whole database already in the post-047 state
-- (then nothing is done, so a second run is a no-op). Anything else raises '047 PRE: drift on <table>'
-- and changes nothing.
--
-- Rollbacks: 047_messenger_core_rollback_r1.sql (no messenger data yet: exact restore) and
-- 047_messenger_core_rollback_r2.sql (data exists: switch the messenger off, never re-expose).

DO $m047$
DECLARE
  -- Fingerprints (backend/tests/sql/fingerprint_047.sql) of the exact pre-047 and post-047 states: for each
  -- touched table its RLS flags, anon/authenticated/service_role/PUBLIC table privileges (grant options
  -- included), client column privileges, every policy, and the
  -- definition of every column, constraint and index 047 adds; for the five new tables, their complete
  -- definition and every non-owner privilege. MAINTAIN (PostgreSQL 17) is left out for named roles (recorded
  -- and restored apart), but counts for PUBLIC and whenever it carries a grant option.
  pre constant jsonb := '{"assistant_conversations": "2682803e76aae7b204a0b986387a3e36",
                          "assistant_messages": "4404f01ec6d2298ce80d1ad40af8eed0",
                          "aria_actions": "17f1f8efe55b3c96c453fd60ff1d48aa",
                          "tasks": "75afd83c43bac1539abdadc03026d5cc",
                          "new_tables": "9d91517e622ef2b31d5d68c8a6f07259"}';
  post constant jsonb := '{"assistant_conversations": "0cf55f45f13fb79a88cd0d9d9bc6ac08",
                           "assistant_messages": "0d81d22d4b12f031d8cc39c4c28a9f87",
                           "aria_actions": "b1573fd73c30cb126fd59fcd80d8ffdd",
                           "tasks": "63bee1979f077ece61876bdf8bb12501",
                           "new_tables": "395fea6f77bcf29c0195ded69d6f0bef"}';
  r record;
  seen int := 0;
  is_pre boolean := true;
  is_post boolean := true;
  bad text;
  fps text := '';
  tbl text;
  maint jsonb;
BEGIN
  -- Writes to the four existing tables wait from here to COMMIT (at most lock_timeout to get the locks),
  -- so the check, the backfill and its verification all see one state.
  LOCK TABLE public.assistant_conversations, public.assistant_messages, public.aria_actions, public.tasks
    IN ACCESS EXCLUSIVE MODE;

  -- ------------------------------------------------------------------------------------- PRE check ---
  -- 047's new foreign keys point at these tables' ids, so each needs its primary key on id. Production has
  -- them (028 baseline); staging once lacked such constraints (AGENTS.md §3.9).
  FOREACH tbl IN ARRAY ARRAY['businesses', 'assistant_conversations'] LOOP
    IF NOT EXISTS (SELECT 1 FROM pg_constraint k
                    WHERE k.conrelid = ('public.' || tbl)::regclass AND k.contype = 'p'
                      AND k.conkey = ARRAY[(SELECT a.attnum FROM pg_attribute a
                                             WHERE a.attrelid = k.conrelid AND a.attname = 'id')]) THEN
      RAISE EXCEPTION '047 PRE: % has no primary key on id; nothing changed', tbl
        USING HINT = 'Staging: run audits/047-run/staging-add-missing-keys.sql, then this step again. '
                     'Production: stop and send this to Claude.';
    END IF;
  END LOOP;

  FOR r IN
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
  LOOP
    seen := seen + 1;
    fps := fps || r.item || '=' || r.fp || ' ';
    IF r.fp IS DISTINCT FROM pre->>r.item THEN is_pre := false; END IF;
    IF r.fp IS DISTINCT FROM post->>r.item THEN is_post := false; END IF;
    IF r.fp IS DISTINCT FROM pre->>r.item AND r.fp IS DISTINCT FROM post->>r.item THEN bad := coalesce(bad, r.item); END IF;
  END LOOP;
  IF seen <> 5 THEN
    RAISE EXCEPTION '047 PRE: drift on a touched table (missing)' USING DETAIL = fps;
  END IF;
  IF is_post THEN
    -- Already applied: also no client privilege of any kind (MAINTAIN included) on the seven closed tables.
    IF EXISTS (SELECT 1 FROM pg_class c, aclexplode(c.relacl) x
                WHERE c.oid IN ('public.assistant_conversations'::regclass, 'public.assistant_messages'::regclass,
                                'public.assistant_turns'::regclass, 'public.assistant_turn_rounds'::regclass,
                                'public.assistant_turn_charges'::regclass, 'public.assistant_tool_calls'::regclass,
                                'public.messenger_daily_usage'::regclass)
                  AND (x.grantee = 0 OR pg_get_userbyid(x.grantee) IN ('anon', 'authenticated'))) THEN
      RAISE EXCEPTION '047 PRE: drift on the closed tables (a client privilege is back)';
    END IF;
    RAISE NOTICE '047: already applied; nothing changed';
    RETURN;
  END IF;
  IF NOT is_pre THEN
    -- A table in neither state, or a mix of pre- and post-047 tables (047 partly applied).
    SELECT coalesce(bad, (SELECT k FROM jsonb_each_text(pre) e(k, v)
                           WHERE fps NOT LIKE '%' || k || '=' || v || '%' ORDER BY k LIMIT 1)) INTO bad;
    RAISE EXCEPTION '047 PRE: drift on %', bad USING DETAIL = 'found: ' || fps;
  END IF;

  -- Record which client roles held MAINTAIN (PostgreSQL 17) on the two assistant tables, so R1 restores
  -- exactly those; information_schema cannot show it.
  SELECT jsonb_object_agg(c.relname, coalesce((SELECT jsonb_agg(pg_get_userbyid(x.grantee) ORDER BY 1)
                                                 FROM aclexplode(c.relacl) x
                                                WHERE x.privilege_type = 'MAINTAIN'
                                                  AND pg_get_userbyid(x.grantee) IN ('anon', 'authenticated')), '[]'))
    INTO maint
    FROM pg_class c WHERE c.oid IN ('public.assistant_conversations'::regclass, 'public.assistant_messages'::regclass);

  -- ----------------------------------------------------------------------- existing tables: columns ---
  ALTER TABLE public.assistant_conversations
    ADD COLUMN title text CONSTRAINT assistant_conversations_title_len_chk CHECK (char_length(title) <= 120),
    ADD COLUMN pinned boolean NOT NULL DEFAULT false,
    ADD COLUMN archived_at timestamptz,
    ADD COLUMN last_message_at timestamptz,
    ADD COLUMN kind text NOT NULL DEFAULT 'chat'
      CONSTRAINT assistant_conversations_kind_chk CHECK (kind IN ('chat', 'brief')),
    ADD COLUMN origin text NOT NULL DEFAULT 'legacy'
      CONSTRAINT assistant_conversations_origin_chk CHECK (origin IN ('legacy', 'messenger')),
    ADD COLUMN summary text CONSTRAINT assistant_conversations_summary_len_chk CHECK (char_length(summary) <= 4000),
    ADD COLUMN summary_sources jsonb NOT NULL DEFAULT '[]'::jsonb,
    ADD COLUMN summary_through uuid,                         -- last message folded into the summary; no FK
    ADD COLUMN deleting_at timestamptz,                      -- deletion barrier (§3.6)
    ADD COLUMN deleted_at timestamptz;                       -- tombstone (§3.6)

  -- The only backfill: each conversation's newest message.
  UPDATE public.assistant_conversations c
     SET last_message_at = m.newest
    FROM (SELECT conversation_id, max(created_at) AS newest FROM public.assistant_messages GROUP BY conversation_id) m
   WHERE m.conversation_id = c.id;
  IF EXISTS (SELECT 1 FROM public.assistant_conversations c
              WHERE c.last_message_at IS DISTINCT FROM (SELECT max(m.created_at) FROM public.assistant_messages m
                                                        WHERE m.conversation_id = c.id)) THEN
    RAISE EXCEPTION '047: last_message_at backfill does not match the newest message';
  END IF;

  -- -------------------------------------------------------------------------------- the new tables ---
  CREATE TABLE public.assistant_turns (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    business_id uuid NOT NULL REFERENCES public.businesses(id) ON DELETE CASCADE,
    user_id uuid NOT NULL REFERENCES auth.users(id) ON DELETE CASCADE,
    -- NO ACTION (checked at statement end): a conversation is never hard-deleted while a turn references
    -- it, but a business or user deletion removes both in the same statement.
    conversation_id uuid NOT NULL REFERENCES public.assistant_conversations(id),
    client_turn_id text NOT NULL CONSTRAINT assistant_turns_client_turn_id_len_chk
      CHECK (char_length(client_turn_id) BETWEEN 8 AND 64),
    fingerprint text NOT NULL,
    uk_date date NOT NULL,
    state text NOT NULL DEFAULT 'claimed' CONSTRAINT assistant_turns_state_chk
      CHECK (state IN ('claimed', 'running', 'done', 'failed', 'cancelled', 'unknown')),
    authorisation jsonb,
    lease_token uuid,
    lease_expires_at timestamptz,
    heartbeat_at timestamptz,
    deadline_at timestamptz,
    reserved_credits integer NOT NULL DEFAULT 0 CONSTRAINT assistant_turns_reserved_credits_chk CHECK (reserved_credits >= 0),
    reserved_pence numeric(10,2) NOT NULL DEFAULT 0 CONSTRAINT assistant_turns_reserved_pence_chk CHECK (reserved_pence >= 0),
    settled_credits integer CONSTRAINT assistant_turns_settled_credits_chk CHECK (settled_credits >= 0),
    settled_pence numeric(10,2),
    settled_at timestamptz,
    result_message_id uuid,                                  -- no FK
    error text,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT assistant_turns_settled_chk CHECK ((settled_at IS NULL) = (settled_credits IS NULL))
  );
  EXECUTE format('COMMENT ON TABLE public.assistant_turns IS %L',
                 '047 pre-047 client MAINTAIN holders (read by rollback R1): ' || maint::text);
  CREATE UNIQUE INDEX assistant_turns_client_uq ON public.assistant_turns (user_id, conversation_id, client_turn_id);
  CREATE UNIQUE INDEX assistant_turns_one_active_uq ON public.assistant_turns (conversation_id)
    WHERE state IN ('claimed', 'running');

  CREATE TABLE public.assistant_turn_rounds (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    turn_id uuid NOT NULL REFERENCES public.assistant_turns(id) ON DELETE CASCADE,
    business_id uuid NOT NULL REFERENCES public.businesses(id) ON DELETE CASCADE,
    round integer NOT NULL CONSTRAINT assistant_turn_rounds_round_chk CHECK (round >= 1),
    attempt integer NOT NULL CONSTRAINT assistant_turn_rounds_attempt_chk CHECK (attempt >= 1),
    provider text NOT NULL,
    model text NOT NULL,
    content text,
    tool_calls jsonb NOT NULL DEFAULT '[]'::jsonb,
    outcome text NOT NULL CONSTRAINT assistant_turn_rounds_outcome_chk CHECK (outcome IN ('completed', 'failed', 'cancelled')),
    created_at timestamptz NOT NULL DEFAULT now()
  );
  CREATE UNIQUE INDEX assistant_turn_rounds_attempt_uq ON public.assistant_turn_rounds (turn_id, round, attempt);

  CREATE TABLE public.assistant_turn_charges (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    turn_id uuid NOT NULL REFERENCES public.assistant_turns(id) ON DELETE CASCADE,
    business_id uuid NOT NULL REFERENCES public.businesses(id) ON DELETE CASCADE,
    kind text NOT NULL CONSTRAINT assistant_turn_charges_kind_chk
      CHECK (kind IN ('authorise', 'round', 'title', 'summary', 'nested')),
    seq integer NOT NULL,
    provider text NOT NULL,
    model text NOT NULL,
    input_tokens integer,
    output_tokens integer,
    estimated boolean,
    worst_pence numeric(10,4) NOT NULL CONSTRAINT assistant_turn_charges_worst_pence_chk CHECK (worst_pence >= 0),
    pence numeric(10,4) CONSTRAINT assistant_turn_charges_pence_chk CHECK (pence >= 0),   -- NULL while pending
    state text NOT NULL DEFAULT 'pending' CONSTRAINT assistant_turn_charges_state_chk
      CHECK (state IN ('pending', 'completed', 'failed')),
    created_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT assistant_turn_charges_tokens_chk CHECK (input_tokens >= 0 AND output_tokens >= 0)
  );
  CREATE UNIQUE INDEX assistant_turn_charges_seq_uq ON public.assistant_turn_charges (turn_id, seq);

  CREATE TABLE public.assistant_tool_calls (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    business_id uuid NOT NULL REFERENCES public.businesses(id) ON DELETE CASCADE,
    turn_id uuid REFERENCES public.assistant_turns(id) ON DELETE CASCADE,
    job_id uuid,                                             -- MSG-10; no FK
    round integer NOT NULL,
    sequence integer NOT NULL,
    provider_call_id text,
    tool text NOT NULL,
    operation text NOT NULL,
    target_key text,                                         -- operation + resolved target id (§3.4)
    arguments jsonb NOT NULL,
    argument_fingerprint text NOT NULL,
    operation_key text NOT NULL UNIQUE,                      -- assistant_tool_calls_operation_key_key
    state text NOT NULL CONSTRAINT assistant_tool_calls_state_chk CHECK (state IN ('committed', 'failed', 'refused')),
    result jsonb,
    result_ref text,
    created_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT assistant_tool_calls_owner_chk CHECK (num_nonnulls(turn_id, job_id) = 1)
  );
  CREATE UNIQUE INDEX assistant_tool_calls_sequence_uq ON public.assistant_tool_calls (turn_id, round, sequence);
  CREATE UNIQUE INDEX assistant_tool_calls_target_uq ON public.assistant_tool_calls (turn_id, target_key)
    WHERE state = 'committed' AND target_key IS NOT NULL;

  CREATE TABLE public.messenger_daily_usage (
    business_id uuid NOT NULL REFERENCES public.businesses(id) ON DELETE CASCADE,
    uk_date date NOT NULL,
    credits_reserved integer NOT NULL DEFAULT 0,
    credits_used integer NOT NULL DEFAULT 0,
    pence_reserved numeric(10,2) NOT NULL DEFAULT 0,
    pence_used numeric(10,2) NOT NULL DEFAULT 0,
    updated_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT messenger_daily_usage_pkey PRIMARY KEY (business_id, uk_date),
    CONSTRAINT messenger_daily_usage_counters_chk
      CHECK (credits_reserved >= 0 AND credits_used >= 0 AND pence_reserved >= 0 AND pence_used >= 0)
  );

  -- ------------------------------------------------------------------- messages, cards and tasks ---
  ALTER TABLE public.assistant_messages
    ADD COLUMN kind text NOT NULL DEFAULT 'text' CONSTRAINT assistant_messages_kind_chk
      CHECK (kind IN ('text', 'card', 'task', 'quote_draft', 'document', 'brief', 'job_update')),
    ADD COLUMN payload jsonb NOT NULL DEFAULT '{}'::jsonb,
    ADD COLUMN turn_id uuid REFERENCES public.assistant_turns(id) ON DELETE SET NULL;

  -- Provenance: nullable, no default; existing rows keep NULL (legacy, business-wide, as today).
  ALTER TABLE public.aria_actions
    ADD COLUMN owner_user_id uuid,                           -- set => private to that user; no FK
    ADD COLUMN conversation_id uuid REFERENCES public.assistant_conversations(id) ON DELETE SET NULL,
    ADD COLUMN operation_key text,
    ADD COLUMN created_via uuid;                             -- turn id; no FK
  ALTER TABLE public.aria_actions ADD CONSTRAINT aria_actions_owner_chk
    CHECK (conversation_id IS NULL OR owner_user_id IS NOT NULL) NOT VALID;
  ALTER TABLE public.aria_actions VALIDATE CONSTRAINT aria_actions_owner_chk;
  CREATE UNIQUE INDEX aria_actions_operation_key_uq ON public.aria_actions (operation_key) WHERE operation_key IS NOT NULL;

  -- tasks has no business FK in the baseline: SET NULL, so a conversation's deletion never blocks.
  ALTER TABLE public.tasks
    ADD COLUMN created_by_user_id uuid,                      -- no FK
    ADD COLUMN conversation_id uuid REFERENCES public.assistant_conversations(id) ON DELETE SET NULL,
    ADD COLUMN operation_key text,
    ADD COLUMN created_via uuid;                             -- turn id; no FK
  CREATE UNIQUE INDEX tasks_operation_key_uq ON public.tasks (operation_key) WHERE operation_key IS NOT NULL;

  -- ------------------------------------------------------------------------------ access control ---
  -- New tables: RLS on, no policies, backend (service_role) only.
  FOREACH tbl IN ARRAY ARRAY['assistant_turns', 'assistant_turn_rounds', 'assistant_turn_charges',
                           'assistant_tool_calls', 'messenger_daily_usage'] LOOP
    EXECUTE format('ALTER TABLE public.%I ENABLE ROW LEVEL SECURITY', tbl);
    EXECUTE format('REVOKE ALL ON public.%I FROM anon, authenticated', tbl);
    EXECUTE format('GRANT ALL ON public.%I TO service_role', tbl);
  END LOOP;

  -- Closing the existing gap: no client privileges on conversations or messages (the API is the only
  -- path); the read-write member policies become read-only owner policies (defence in depth).
  REVOKE ALL ON public.assistant_conversations FROM anon, authenticated;
  REVOKE ALL ON public.assistant_messages FROM anon, authenticated;
  DROP POLICY assistant_conversations_member_access ON public.assistant_conversations;
  DROP POLICY assistant_messages_member_access ON public.assistant_messages;
  CREATE POLICY assistant_conversations_owner_read ON public.assistant_conversations
    FOR SELECT TO authenticated USING (user_id = auth.uid());
  CREATE POLICY assistant_messages_owner_read ON public.assistant_messages
    FOR SELECT TO authenticated USING (user_id = auth.uid());

  -- Conversation cards are private to their owner; platform admins keep legacy cards only (design §5.1).
  ALTER POLICY aria_actions_member_read ON public.aria_actions
    USING ((is_business_member(auth.uid(), business_id) AND (owner_user_id IS NULL OR owner_user_id = auth.uid()))
           OR (is_platform_admin(auth.uid()) AND owner_user_id IS NULL));

  RAISE NOTICE '047: applied';
END
$m047$;

COMMIT;
