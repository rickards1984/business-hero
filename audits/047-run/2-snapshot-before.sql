-- 047 · STEP 0b: before-snapshot
-- Read-only. Changes nothing.
-- HOW: select ALL of this file (Cmd+A), copy, paste into an EMPTY Supabase SQL editor, press Run once.
-- Type nothing else. Check the project name at the top of Supabase first.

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
