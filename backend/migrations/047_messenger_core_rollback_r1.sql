-- 047 rollback R1 — only while no messenger data exists (docs/MSG-1-TICKET.md §2). Restores the exact
-- pre-047 state: the 035 card policy, the census grants and *_member_access policies on the two assistant
-- tables, and drops every table, column, index and constraint 047 added.
-- No transaction control here: the runbook wraps the whole file in one transaction.
--
-- Its own guard comes first: if any private card, task made by the messenger, turn, messenger-origin
-- conversation or deletion-marked conversation exists, it raises '047 R1: messenger data exists' and
-- changes nothing. Use R2 then.

DO $r1$
BEGIN
  IF EXISTS (SELECT 1 FROM public.aria_actions WHERE owner_user_id IS NOT NULL)
     OR EXISTS (SELECT 1 FROM public.tasks WHERE created_by_user_id IS NOT NULL)
     OR EXISTS (SELECT 1 FROM public.assistant_turns)
     OR EXISTS (SELECT 1 FROM public.assistant_conversations
                 WHERE origin = 'messenger' OR deleting_at IS NOT NULL OR deleted_at IS NOT NULL)
  THEN
    RAISE EXCEPTION '047 R1: messenger data exists (use R2)';
  END IF;
END
$r1$;

-- Policies and grants back to the pre-047 state (035 text; census grants).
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
GRANT ALL ON public.assistant_conversations TO anon, authenticated;
GRANT ALL ON public.assistant_messages TO anon, authenticated;

-- Columns, indexes and constraints on the existing tables.
DROP INDEX public.tasks_operation_key_uq;
ALTER TABLE public.tasks
  DROP COLUMN created_by_user_id, DROP COLUMN conversation_id, DROP COLUMN operation_key, DROP COLUMN created_via;
DROP INDEX public.aria_actions_operation_key_uq;
ALTER TABLE public.aria_actions DROP CONSTRAINT aria_actions_owner_chk;
ALTER TABLE public.aria_actions
  DROP COLUMN owner_user_id, DROP COLUMN conversation_id, DROP COLUMN operation_key, DROP COLUMN created_via;
ALTER TABLE public.assistant_messages DROP COLUMN kind, DROP COLUMN payload, DROP COLUMN turn_id;

-- The new tables (all empty: the guard proved there are no turns).
DROP TABLE public.assistant_tool_calls;
DROP TABLE public.assistant_turn_charges;
DROP TABLE public.assistant_turn_rounds;
DROP TABLE public.assistant_turns;
DROP TABLE public.messenger_daily_usage;

ALTER TABLE public.assistant_conversations
  DROP COLUMN title, DROP COLUMN pinned, DROP COLUMN archived_at, DROP COLUMN last_message_at, DROP COLUMN kind,
  DROP COLUMN origin, DROP COLUMN summary, DROP COLUMN summary_sources, DROP COLUMN summary_through,
  DROP COLUMN deleting_at, DROP COLUMN deleted_at;
