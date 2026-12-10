-- 047 R2 rehearsal — STAGING ONLY (audits/047-PROD-RUNBOOK.md, R2 rehearsal). Paste ALL of it and run once,
-- with no BEGIN or COMMIT. It always ends in an error, by design: the error rolls everything back, so no
-- test row, no flag change and no expired card survives. Its message is the result:
--   047 R2 REHEARSAL OK: ...      everything as expected (send me the whole message)
--   047 R2 REHEARSAL FAILED: ...  send me the whole message
--   anything else                 send me the whole message
-- The first two statements refuse to seed anything unless all of this runs as ONE transaction.

SELECT set_config('bh047.tx', txid_current()::text, true), set_config('lock_timeout', '5s', true),
       set_config('statement_timeout', '120s', true);

DO $seed$
DECLARE a1 uuid := gen_random_uuid(); a2 uuid := gen_random_uuid(); admin uuid := gen_random_uuid();
        biz uuid; conv uuid; tomb uuid; t uuid;
BEGIN
  IF current_setting('bh047.tx', true) IS DISTINCT FROM txid_current()::text THEN
    RAISE EXCEPTION '047 R2 REHEARSAL: not running as one transaction; nothing was seeded. Send me this message.';
  END IF;
  INSERT INTO auth.users (id, email, aud, role) VALUES
    (a1, a1 || '@example.invalid', 'authenticated', 'authenticated'),
    (a2, a2 || '@example.invalid', 'authenticated', 'authenticated'),
    (admin, admin || '@example.invalid', 'authenticated', 'authenticated');
  INSERT INTO public.businesses (name, api_key, plan_tier, feature_flags)
    VALUES ('047 R2 rehearsal', gen_random_uuid()::text, 'starter', '{"messenger": true}') RETURNING id INTO biz;
  INSERT INTO public.business_members (business_id, user_id, role, is_active)
    VALUES (biz, a1, 'owner', true), (biz, a2, 'owner', true);
  INSERT INTO public.platform_admins (user_id) VALUES (admin);
  INSERT INTO public.assistant_conversations (user_id, business_id, origin) VALUES (a1, biz, 'messenger') RETURNING id INTO conv;
  INSERT INTO public.assistant_conversations (user_id, business_id, origin, deleted_at)
    VALUES (a1, biz, 'messenger', now()) RETURNING id INTO tomb;
  INSERT INTO public.aria_actions (business_id, action_type, status, payload, expires_at, owner_user_id, conversation_id)
    SELECT biz, 'send_email', s, '{"to": "c@example.invalid"}', now() + interval '7 days', a1, conv
      FROM unnest(ARRAY['proposed', 'executing', 'done', 'failed', 'dismissed', 'expired']) s;
  INSERT INTO public.aria_actions (business_id, action_type, payload, expires_at, owner_user_id, conversation_id)
    VALUES (biz, 'send_email', '{}', now() + interval '7 days', a1, NULL),
           (biz, 'send_email', '{}', now() + interval '7 days', a1, tomb);
  INSERT INTO public.aria_actions (business_id, action_type, payload, expires_at)
    VALUES (biz, 'send_email', '{}', now() + interval '7 days');                       -- a legacy card
  INSERT INTO public.assistant_turns (business_id, user_id, conversation_id, client_turn_id, fingerprint, uk_date, state)
    VALUES (biz, a1, conv, 'rehearsal-1', repeat('f', 64), current_date, 'done') RETURNING id INTO t;
  INSERT INTO public.assistant_messages (conversation_id, business_id, user_id, role, content, kind, turn_id)
    VALUES (conv, biz, a1, 'assistant', 'done', 'task', t);
  INSERT INTO public.tasks (business_id, title, conversation_id, created_by_user_id, operation_key, created_via)
    VALUES (biz, '047 rehearsal', conv, a1, 'rehearsal-' || t, t);
  PERFORM set_config('bh047.biz', biz::text, true);
  PERFORM set_config('bh047.a1', a1::text, true);
  PERFORM set_config('bh047.a2', a2::text, true);
  PERFORM set_config('bh047.admin', admin::text, true);
END
$seed$;

-- ===================== R2, verbatim from backend/migrations/047_messenger_core_rollback_r2.sql =====================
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
-- ======================================================================================== end of R2 ===

DO $check$
DECLARE biz uuid := current_setting('bh047.biz')::uuid;
        who text; n_owner int; n_member int; n_admin int; n_legacy_member int;
        n_proposed int; n_kept int; flags_on int; grants int; problems text := '';
BEGIN
  -- What each person can see through the client (RLS), as the database decides it.
  FOREACH who IN ARRAY ARRAY['a1', 'a2', 'admin'] LOOP
    PERFORM set_config('request.jwt.claim.sub', current_setting('bh047.' || who), true);
    PERFORM set_config('request.jwt.claims', json_build_object('sub', current_setting('bh047.' || who), 'role', 'authenticated')::text, true);
    EXECUTE 'SET LOCAL ROLE authenticated';
    IF who = 'a1' THEN
      SELECT count(*) INTO n_owner FROM public.aria_actions WHERE business_id = biz AND owner_user_id IS NOT NULL;
    ELSIF who = 'a2' THEN
      SELECT count(*) INTO n_member FROM public.aria_actions WHERE business_id = biz AND owner_user_id IS NOT NULL;
      SELECT count(*) INTO n_legacy_member FROM public.aria_actions WHERE business_id = biz AND owner_user_id IS NULL;
    ELSE
      SELECT count(*) INTO n_admin FROM public.aria_actions WHERE business_id = biz AND owner_user_id IS NOT NULL;
    END IF;
    EXECUTE 'RESET ROLE';
  END LOOP;
  SELECT count(*) INTO n_proposed FROM public.aria_actions WHERE business_id = biz AND status = 'proposed';
  SELECT count(*) INTO n_kept FROM public.aria_actions WHERE business_id = biz;
  SELECT count(*) INTO flags_on FROM public.businesses WHERE coalesce((feature_flags->>'messenger')::boolean, false);
  SELECT count(*) INTO grants FROM information_schema.role_table_grants
   WHERE table_schema = 'public' AND grantee IN ('anon', 'authenticated')
     AND table_name IN ('assistant_conversations', 'assistant_messages', 'assistant_turns', 'assistant_turn_rounds',
                        'assistant_turn_charges', 'assistant_tool_calls', 'messenger_daily_usage');
  IF n_owner <> 8 THEN problems := problems || ' owner sees ' || n_owner || ' private cards, not 8;'; END IF;
  IF n_member <> 0 THEN problems := problems || ' other member sees ' || n_member || ' private cards;'; END IF;
  IF n_admin <> 0 THEN problems := problems || ' platform admin sees ' || n_admin || ' private cards;'; END IF;
  IF n_legacy_member <> 1 THEN problems := problems || ' other member sees ' || n_legacy_member || ' legacy cards, not 1;'; END IF;
  IF n_proposed <> 1 THEN problems := problems || ' ' || n_proposed || ' proposed cards left, not 1 (the legacy one);'; END IF;
  IF n_kept <> 9 THEN problems := problems || ' ' || n_kept || ' cards kept, not 9;'; END IF;
  IF flags_on <> 0 THEN problems := problems || ' messenger still on for ' || flags_on || ' businesses;'; END IF;
  IF grants <> 0 THEN problems := problems || ' ' || grants || ' client grants;'; END IF;
  IF (SELECT count(*) FROM public.assistant_turns WHERE business_id = biz) <> 1
     OR (SELECT count(*) FROM public.tasks WHERE business_id = biz AND created_by_user_id IS NOT NULL) <> 1
     OR (SELECT count(*) FROM public.assistant_conversations WHERE business_id = biz AND deleted_at IS NOT NULL) <> 1
  THEN problems := problems || ' turn, task or tombstone not kept;'; END IF;
  IF problems = '' THEN
    RAISE EXCEPTION '047 R2 REHEARSAL OK: owner sees 8 private cards; other member 0 (and 1 legacy); platform admin 0; proposed private card expired; 9 cards, turn, task, tombstone kept; messenger off everywhere; no client grants. Everything is now rolled back.';
  ELSE
    RAISE EXCEPTION '047 R2 REHEARSAL FAILED:% Everything is now rolled back.', problems;
  END IF;
END
$check$;
