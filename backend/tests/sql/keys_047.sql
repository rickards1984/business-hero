SELECT t.tbl AS "table",
       CASE WHEN to_regclass('public.' || t.tbl) IS NULL THEN 'MISSING TABLE'
            WHEN EXISTS (SELECT 1 FROM pg_constraint k WHERE k.conrelid = to_regclass('public.' || t.tbl)
                            AND k.contype = 'p') THEN 'ok'
            ELSE 'NO PRIMARY KEY' END AS primary_key
  FROM (VALUES ('businesses'), ('assistant_conversations'), ('assistant_messages'),
               ('aria_actions'), ('tasks')) AS t(tbl)
 ORDER BY t.tbl
