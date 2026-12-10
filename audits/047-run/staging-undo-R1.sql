-- 047 · STAGING ONLY: R1 rehearsal, the full undo
-- One transaction: if anything fails, nothing changes.
-- HOW: select ALL of this file (Cmd+A), copy, paste into an EMPTY Supabase SQL editor, press Run once.
-- Type nothing else. Check the project name at the top of Supabase first.

BEGIN;
SET LOCAL lock_timeout = '5s';
SET LOCAL statement_timeout = '120s';

-- 047 rollback R1 — only while no messenger data exists (docs/MSG-1-TICKET.md §2). Restores the exact
-- pre-047 state: the 035 card policy, the census grants and *_member_access policies on the two assistant
-- tables (MAINTAIN exactly as 047 recorded it), and drops every table, column, index and constraint 047 added.
-- No transaction control here: the runbook wraps the whole file in one transaction (LOCK needs one).
--
-- Its own guard comes first, after locking every table it touches so nothing can be written meanwhile:
-- if any table it drops holds a row, or any column it drops holds anything but its default, it raises
-- '047 R1: messenger data exists' and changes nothing. Use R2 then.

LOCK TABLE public.assistant_conversations, public.assistant_messages, public.aria_actions, public.tasks,
           public.assistant_turns, public.assistant_turn_rounds, public.assistant_turn_charges,
           public.assistant_tool_calls, public.messenger_daily_usage
  IN ACCESS EXCLUSIVE MODE;

DO $r1$
DECLARE maint jsonb; t text; who text;
BEGIN
  IF EXISTS (SELECT 1 FROM public.assistant_turns) OR EXISTS (SELECT 1 FROM public.assistant_turn_rounds)
     OR EXISTS (SELECT 1 FROM public.assistant_turn_charges) OR EXISTS (SELECT 1 FROM public.assistant_tool_calls)
     OR EXISTS (SELECT 1 FROM public.messenger_daily_usage)
     OR EXISTS (SELECT 1 FROM public.aria_actions
                 WHERE owner_user_id IS NOT NULL OR conversation_id IS NOT NULL OR operation_key IS NOT NULL
                    OR created_via IS NOT NULL)
     OR EXISTS (SELECT 1 FROM public.tasks
                 WHERE created_by_user_id IS NOT NULL OR conversation_id IS NOT NULL OR operation_key IS NOT NULL
                    OR created_via IS NOT NULL)
     OR EXISTS (SELECT 1 FROM public.assistant_messages
                 WHERE kind <> 'text' OR payload <> '{}'::jsonb OR turn_id IS NOT NULL)
     OR EXISTS (SELECT 1 FROM public.assistant_conversations
                 WHERE origin <> 'legacy' OR kind <> 'chat' OR pinned OR summary_sources <> '[]'::jsonb
                    OR title IS NOT NULL OR summary IS NOT NULL OR summary_through IS NOT NULL
                    OR archived_at IS NOT NULL OR deleting_at IS NOT NULL OR deleted_at IS NOT NULL)
  THEN
    RAISE EXCEPTION '047 R1: messenger data exists (use R2)';
  END IF;

  -- Client privileges back exactly: the seven classic ones, and MAINTAIN only where 047 recorded it.
  maint := substring(obj_description('public.assistant_turns'::regclass, 'pg_class')
                     FROM '047 pre-047 client MAINTAIN holders \(read by rollback R1\): (.*)$')::jsonb;
  IF maint IS NULL THEN
    RAISE EXCEPTION '047 R1: the pre-047 MAINTAIN record is missing from assistant_turns; nothing changed';
  END IF;
  FOREACH t IN ARRAY ARRAY['assistant_conversations', 'assistant_messages'] LOOP
    EXECUTE format('GRANT SELECT, INSERT, UPDATE, DELETE, TRUNCATE, REFERENCES, TRIGGER ON public.%I TO anon, authenticated', t);
    FOR who IN SELECT jsonb_array_elements_text(maint->t) LOOP
      EXECUTE format('GRANT MAINTAIN ON public.%I TO %I', t, who);
    END LOOP;
  END LOOP;
END
$r1$;

-- Policies back to the pre-047 state (035 text; the census *_member_access policies).
ALTER POLICY aria_actions_member_read ON public.aria_actions
  USING (is_business_member(auth.uid(), business_id) OR is_platform_admin(auth.uid()));
DROP POLICY assistant_conversations_owner_read ON public.assistant_conversations;
DROP POLICY assistant_messages_owner_read ON public.assistant_messages;
CREATE POLICY assistant_conversations_member_access ON public.assistant_conversations TO authenticated
  USING (is_business_member(auth.uid(), business_id) OR is_platform_admin(auth.uid()))
  WITH CHECK (is_business_member(auth.uid(), business_id) OR is_platform_admin(auth.uid()));
CREATE POLICY assistant_messages_member_access ON public.assistant_messages TO authenticated
  USING (is_business_member(auth.uid(), business_id) OR is_platform_admin(auth.uid()))
  WITH CHECK (is_business_member(auth.uid(), business_id) OR is_platform_admin(auth.uid()));

-- Columns, indexes and constraints on the existing tables.
DROP INDEX public.tasks_operation_key_uq;
ALTER TABLE public.tasks
  DROP COLUMN created_by_user_id, DROP COLUMN conversation_id, DROP COLUMN operation_key, DROP COLUMN created_via;
DROP INDEX public.aria_actions_operation_key_uq;
ALTER TABLE public.aria_actions DROP CONSTRAINT aria_actions_owner_chk;
ALTER TABLE public.aria_actions
  DROP COLUMN owner_user_id, DROP COLUMN conversation_id, DROP COLUMN operation_key, DROP COLUMN created_via;
ALTER TABLE public.assistant_messages DROP COLUMN kind, DROP COLUMN payload, DROP COLUMN turn_id;

-- The new tables (the guard proved each is empty).
DROP TABLE public.assistant_tool_calls;
DROP TABLE public.assistant_turn_charges;
DROP TABLE public.assistant_turn_rounds;
DROP TABLE public.assistant_turns;
DROP TABLE public.messenger_daily_usage;

ALTER TABLE public.assistant_conversations
  DROP COLUMN title, DROP COLUMN pinned, DROP COLUMN archived_at, DROP COLUMN last_message_at, DROP COLUMN kind,
  DROP COLUMN origin, DROP COLUMN summary, DROP COLUMN summary_sources, DROP COLUMN summary_through,
  DROP COLUMN deleting_at, DROP COLUMN deleted_at;

COMMIT;
