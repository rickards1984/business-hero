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
  applied boolean := to_regclass('public.assistant_turns') IS NOT NULL;
  t text;
  got text;
  want text;
  -- The 035 read policy and its 047 replacement (whitespace removed, as pg_policies deparses them).
  q035 constant text := '(is_business_member(auth.uid(),business_id)ORis_platform_admin(auth.uid()))';
  q047 constant text := '((is_business_member(auth.uid(),business_id)AND((owner_user_id IS NULL)OR(owner_user_id=auth.uid())))'
                        'OR(is_platform_admin(auth.uid())AND(owner_user_id IS NULL)))';
  all_client constant text := 'anon:DELETE,anon:INSERT,anon:REFERENCES,anon:SELECT,anon:TRIGGER,anon:TRUNCATE,anon:UPDATE,'
                              'authenticated:DELETE,authenticated:INSERT,authenticated:REFERENCES,authenticated:SELECT,'
                              'authenticated:TRIGGER,authenticated:TRUNCATE,authenticated:UPDATE';
  tasks_policies constant text :=
    'Members can select tasks for their businesses|PERMISSIVE|SELECT|{authenticated}|(EXISTS(SELECT1FROMbusiness_membersbmWHERE((bm.business_id=tasks.business_id)AND(bm.user_id=auth.uid()))))|-;'
    'tasks_delete_if_owner|PERMISSIVE|DELETE|{authenticated}|(EXISTS(SELECT1FROMbusiness_membersbmWHERE((bm.business_id=tasks.business_id)AND(bm.user_id=auth.uid())AND(bm.role=''owner''::text)AND(bm.is_active=true))))|-;'
    'tasks_insert_if_member|PERMISSIVE|INSERT|{authenticated}|-|(EXISTS(SELECT1FROMbusiness_membersbmWHERE((bm.business_id=tasks.business_id)AND(bm.user_id=auth.uid())AND(bm.is_active=true))));'
    'tasks_select_if_member|PERMISSIVE|SELECT|{authenticated}|(EXISTS(SELECT1FROMbusiness_membersbmWHERE((bm.business_id=tasks.business_id)AND(bm.user_id=auth.uid())AND(bm.is_active=true))))|-;'
    'tasks_update_if_member|PERMISSIVE|UPDATE|{authenticated}|(EXISTS(SELECT1FROMbusiness_membersbmWHERE((bm.business_id=tasks.business_id)AND(bm.user_id=auth.uid())AND(bm.is_active=true))))|(EXISTS(SELECT1FROMbusiness_membersbmWHERE((bm.business_id=tasks.business_id)AND(bm.user_id=auth.uid())AND(bm.is_active=true))))';
  member_access constant text := '_member_access|PERMISSIVE|ALL|{authenticated}|' || q035 || '|' || q035;
BEGIN
  -- ------------------------------------------------------------------------------------- PRE check ---
  -- One line per table: RLS (enabled/forced) # anon+authenticated table privileges (MAINTAIN ignored:
  -- PostgreSQL 17 only) # explicit column privileges for those roles # every policy, whitespace removed.
  FOREACH t IN ARRAY ARRAY['assistant_conversations', 'assistant_messages', 'aria_actions', 'tasks'] LOOP
    SELECT c.relrowsecurity::text || '/' || c.relforcerowsecurity::text || '#'
           || coalesce((SELECT string_agg(r.rolname || ':' || x.privilege_type, ',' ORDER BY r.rolname, x.privilege_type)
                          FROM aclexplode(c.relacl) x JOIN pg_roles r ON r.oid = x.grantee
                         WHERE r.rolname IN ('anon', 'authenticated') AND x.privilege_type <> 'MAINTAIN'), '') || '#'
           || (SELECT count(*) FROM pg_attribute a, aclexplode(a.attacl) x JOIN pg_roles r ON r.oid = x.grantee
                WHERE a.attrelid = c.oid AND r.rolname IN ('anon', 'authenticated'))::text || '#'
           || coalesce((SELECT string_agg(p.policyname || '|' || p.permissive || '|' || p.cmd || '|' || p.roles::text || '|'
                                          || coalesce(regexp_replace(p.qual, '\s+', '', 'g'), '-') || '|'
                                          || coalesce(regexp_replace(p.with_check, '\s+', '', 'g'), '-'), ';' ORDER BY p.policyname)
                          FROM pg_policies p WHERE p.schemaname = 'public' AND p.tablename = c.relname), '')
      INTO got
      FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace AND n.nspname = 'public'
     WHERE c.relname = t AND c.relkind = 'r';

    want := CASE
      WHEN t IN ('assistant_conversations', 'assistant_messages') AND NOT applied
        THEN 'true/false#' || all_client || '#0#' || t || member_access
      WHEN t IN ('assistant_conversations', 'assistant_messages')
        THEN 'true/false##0#' || t || '_owner_read|PERMISSIVE|SELECT|{authenticated}|(user_id=auth.uid())|-'
      WHEN t = 'aria_actions'
        THEN 'true/false#authenticated:SELECT#0#aria_actions_member_read|PERMISSIVE|SELECT|{authenticated}|'
             || CASE WHEN applied THEN replace(q047, ' ', '') ELSE q035 END || '|-'
      ELSE 'true/false#' || all_client || '#0#' || tasks_policies
    END;
    -- Columns: before 047 none of the columns it adds to this table exist; after it, all of them do.
    IF (SELECT count(*) FROM information_schema.columns
         WHERE table_schema = 'public' AND table_name = t
           AND column_name = ANY (CASE t
             WHEN 'assistant_conversations' THEN ARRAY['title', 'pinned', 'archived_at', 'last_message_at', 'kind',
               'origin', 'summary', 'summary_sources', 'summary_through', 'deleting_at', 'deleted_at']
             WHEN 'assistant_messages' THEN ARRAY['kind', 'payload', 'turn_id']
             WHEN 'aria_actions' THEN ARRAY['owner_user_id', 'conversation_id', 'operation_key', 'created_via']
             ELSE ARRAY['created_by_user_id', 'conversation_id', 'operation_key', 'created_via'] END))
       <> (CASE WHEN NOT applied THEN 0 WHEN t = 'assistant_conversations' THEN 11
                WHEN t = 'assistant_messages' THEN 3 ELSE 4 END)
    THEN
      RAISE EXCEPTION '047 PRE: drift on % (columns)', t;
    END IF;
    IF got IS DISTINCT FROM want THEN
      RAISE EXCEPTION '047 PRE: drift on %', t USING DETAIL = 'expected: ' || want || E'\nfound:    ' || coalesce(got, '(table missing)');
    END IF;
  END LOOP;
  IF applied THEN
    FOREACH t IN ARRAY ARRAY['assistant_turn_rounds', 'assistant_turn_charges', 'assistant_tool_calls', 'messenger_daily_usage'] LOOP
      IF to_regclass('public.' || t) IS NULL THEN
        RAISE EXCEPTION '047 PRE: drift on % (missing; 047 partly applied)', t;
      END IF;
    END LOOP;
    RAISE NOTICE '047: already applied; nothing changed';
    RETURN;
  END IF;
  FOREACH t IN ARRAY ARRAY['assistant_turn_rounds', 'assistant_turn_charges', 'assistant_tool_calls', 'messenger_daily_usage'] LOOP
    IF to_regclass('public.' || t) IS NOT NULL THEN
      RAISE EXCEPTION '047 PRE: drift on % (exists before 047)', t;
    END IF;
  END LOOP;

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
  FOREACH t IN ARRAY ARRAY['assistant_turns', 'assistant_turn_rounds', 'assistant_turn_charges',
                           'assistant_tool_calls', 'messenger_daily_usage'] LOOP
    EXECUTE format('ALTER TABLE public.%I ENABLE ROW LEVEL SECURITY', t);
    EXECUTE format('REVOKE ALL ON public.%I FROM anon, authenticated', t);
    EXECUTE format('GRANT ALL ON public.%I TO service_role', t);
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
