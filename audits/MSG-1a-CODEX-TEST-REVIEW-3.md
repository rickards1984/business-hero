# MSG-1a Codex test review 3

Reviewed commit cffa647, 2 Dec 2026. Verbatim. Its one P1 is fixed in the next commit (escape strings, line comments as separators, regression cases); escalated to Mike as the third repair cycle.

**CHANGES REQUESTED**

Review-2 findings 1 and 3–7 are resolved. Finding 2 remains:

1. **P1 — Transaction guard still misses valid transaction control.** `backend/tests/test_047_schema_rls.py:856–881`: independently reproduced `has_tx_control("SELECT E'it\\'s'; COMMIT;") == False` because escaped quotes are mishandled. `START-- comment\nTRANSACTION;` also passes because removing the comment joins the keywords. A missed COMMIT lets rehearsal changes escape fixture rollback. Handle PostgreSQL escape strings and replace line comments with whitespace; add regression cases for both examples.

Read-only review; PostgreSQL suite not rerun. As this is repair cycle 3, escalate the remaining defect to Mike.

