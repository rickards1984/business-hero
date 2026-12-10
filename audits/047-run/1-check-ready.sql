-- 047 · STEP 0: is the database ready?
-- Read-only. Changes nothing.
-- HOW: select ALL of this file (Cmd+A), copy, paste into an EMPTY Supabase SQL editor, press Run once.
-- Type nothing else. Check the project name at the top of Supabase first.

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
