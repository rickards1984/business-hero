-- 047 · PRODUCTION R2: only if Claude asks
-- One transaction: if anything fails, nothing changes.
-- HOW: select ALL of this file (Cmd+A), copy, paste into an EMPTY Supabase SQL editor, press Run once.
-- Type nothing else. Check the project name at the top of Supabase first.

BEGIN;
SET LOCAL lock_timeout = '5s';
SET LOCAL statement_timeout = '120s';

-- 047 rollback R2 — when messenger data exists (docs/MSG-1-TICKET.md §2). Switches the messenger off and
-- never re-exposes anything private: it drops nothing, keeps the narrowed card policy, the ownership
-- columns, every table holding private data and every revoked client privilege.
-- No transaction control here: the runbook wraps the whole file in one transaction.
-- A full rollback after R2 needs Mike's explicit decision to delete those cards (RED: deleting data).

DO $r2$
BEGIN
  IF to_regclass('public.assistant_turns') IS NULL THEN
    RAISE EXCEPTION '047 R2: 047 is not applied; nothing to roll back';
  END IF;
END
$r2$;

-- 1. The messenger off for every business.
UPDATE public.businesses
   SET feature_flags = feature_flags || '{"messenger": false}'::jsonb
 WHERE feature_flags ? 'messenger' AND feature_flags->'messenger' IS DISTINCT FROM 'false'::jsonb;

-- 2. No private card can still be approved: proposed ones expire. Other states are kept as they are.
UPDATE public.aria_actions
   SET status = 'expired', updated_at = now()
 WHERE owner_user_id IS NOT NULL AND status = 'proposed';

COMMIT;
