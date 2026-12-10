-- 047 · STAGING ONLY: R2 rehearsal, part 1
-- Read-only. Must show one_transaction = true.
-- HOW: select ALL of this file (Cmd+A), copy, paste into an EMPTY Supabase SQL editor, press Run once.
-- Type nothing else. Check the project name at the top of Supabase first.

SELECT set_config('bh047.tx', txid_current()::text, true);
SELECT current_setting('bh047.tx', true) = txid_current()::text AS one_transaction;
