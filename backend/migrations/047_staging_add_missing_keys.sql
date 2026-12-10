-- 047 staging repair: give the tables 047 touches the primary keys production has (028 baseline), where
-- staging lacks them (AGENTS.md §3.9: staging lacked production's constraints). Run on STAGING only.
-- Safe anywhere: a table that already has a primary key is left alone, so on production it does nothing.
-- Refuses, changing nothing, if a table without one has a NULL or repeated id.

DO $keys$
DECLARE tbl text; nulls bigint; dupes bigint;
BEGIN
  FOREACH tbl IN ARRAY ARRAY['businesses', 'assistant_conversations', 'assistant_messages', 'aria_actions', 'tasks'] LOOP
    IF to_regclass('public.' || tbl) IS NULL THEN
      RAISE EXCEPTION '047 keys: table % is missing; nothing changed', tbl;
    END IF;
    IF EXISTS (SELECT 1 FROM pg_constraint WHERE conrelid = ('public.' || tbl)::regclass AND contype = 'p') THEN
      CONTINUE;
    END IF;
    EXECUTE format('SELECT count(*) FILTER (WHERE id IS NULL), count(id) - count(DISTINCT id) FROM public.%I', tbl)
      INTO nulls, dupes;
    IF nulls > 0 OR dupes > 0 THEN
      RAISE EXCEPTION '047 keys: % has % empty and % repeated ids; nothing changed', tbl, nulls, dupes;
    END IF;
    EXECUTE format('ALTER TABLE public.%I ADD CONSTRAINT %I PRIMARY KEY (id)', tbl, tbl || '_pkey');
    RAISE NOTICE '047 keys: added %_pkey', tbl;
  END LOOP;
END
$keys$;
