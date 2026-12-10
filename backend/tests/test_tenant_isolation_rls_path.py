"""BH-003 — tenant isolation on the RLS / anon-key path (RC1 P0-9, second half).

The frontend talks to Postgres through PostgREST with the public anon key, as
the `authenticated` role, and Row Level Security is the ONLY gate on that
path (`AGENTS.md` §3.8, §4). `test_tenant_isolation_backend_path.py` covers
the other path, where the backend bypasses RLS and the application's WHERE
clause is the gate. The two are opposite mechanisms and neither proves the
other.

WHAT THIS RUNS AGAINST
  A local Supabase Postgres built by `scripts/rls-local.sh up`: Supabase's
  own image (so `auth.uid()`, the roles and the default privileges are real),
  with this repository's migrations replayed and the pre-baseline ghost
  policies pruned against the 5 July 2026 production policy export
  (`audits/live-policies-2026-07-05.csv`). Read the script header before
  trusting a green run — it says what the replay assumes, including that
  `029_secure_rls_gaps.sql` was applied to production, which the repository
  does not record.

WHAT A GREEN RUN MEANS
  "The policies and grants AS THE MIGRATIONS AND THE JULY CAPTURE DESCRIBE
  THEM isolate the two synthetic tenants on the operations exercised here."
  Not "production isolates". `AGENTS.md` §3.4: migration files are not
  evidence of live state. BH-001's production census closes that gap by
  comparing `scripts/rls-local.sh census` with the six production CSVs.

HOW A TENANT IS IMPERSONATED
  The way PostgREST does it, as far as the policies here can tell:
  `SET LOCAL ROLE authenticated` and the JWT claims as transaction-local
  settings. Supabase's `auth.uid()` reads `request.jwt.claim.sub` (newer
  builds read `request.jwt.claims`), so both are set. Every test runs in a
  transaction that is rolled back. NOT reproduced: `session_user` is
  postgres rather than PostgREST's authenticator; request method, path and
  headers are unset; `acting_as("anon")` sets no claims. No replayed policy
  reads `auth.jwt()`, request metadata or `session_user`, so none of that
  changes what `auth.uid()` resolves to today — it would if one did.

REFUSES TO RUN against anything that is not loopback. This file writes rows.
"""

import csv
import os
import re
import uuid
from contextlib import contextmanager
from urllib.parse import urlparse

import psycopg2
import psycopg2.errors
import pytest

DATABASE_URL = os.getenv("RLS_LOCAL_DATABASE_URL", "")

pytestmark = pytest.mark.skipif(
    not DATABASE_URL,
    reason="RLS_LOCAL_DATABASE_URL is not set. This suite needs the local "
           "Supabase Postgres: `scripts/rls-local.sh up`, then "
           "`scripts/rls-local.sh test`. It is NOT part of ./check.sh, and a "
           "skip here is a skip, not a pass — see UNCOVERED in "
           "test_tenant_isolation_backend_path.py.",
)

if DATABASE_URL:
    _host = urlparse(DATABASE_URL).hostname
    if _host not in ("127.0.0.1", "localhost", "::1"):
        raise RuntimeError(
            f"REFUSING TO RUN: RLS_LOCAL_DATABASE_URL points at {_host!r}. "
            "This suite inserts and deletes rows and impersonates tenants. "
            "Loopback only. Never staging, never production."
        )

# Two users, two businesses, one membership each. UUIDs fixed so a leak is
# recognisable in an assertion message, and so teardown is exact.
USER_A = "aaaaaaaa-0000-4000-8000-00000000000a"
USER_B = "bbbbbbbb-0000-4000-8000-00000000000b"
BIZ_A = "aaaaaaaa-1111-4111-8111-11111111111a"
BIZ_B = "bbbbbbbb-1111-4111-8111-11111111111b"
EMAIL_A = "bh003-a@example.invalid"
EMAIL_B = "bh003-b@example.invalid"

# Everything below belongs to B. If any of it reaches A, that is the failure.
B_MARKERS = ["B-PRIVATE-BUSINESS", "B-PRIVATE-CATEGORY", "B-PRIVATE-TXN",
             "B-PRIVATE-QUOTE", "B-PRIVATE-TASK", "B-PRIVATE-CUSTOMER", BIZ_B,
             USER_B]


@pytest.fixture(scope="module")
def db():
    conn = psycopg2.connect(DATABASE_URL)
    conn.autocommit = True
    with conn.cursor() as cur:
        # `postgres` in the Supabase image is NOT a superuser; it is the
        # table owner with BYPASSRLS — the same posture as the backend's
        # elevated connection in production (AGENTS.md §4). That is what
        # seeding and the structural reads need.
        cur.execute("SELECT current_user, rolbypassrls FROM pg_roles "
                    "WHERE rolname = current_user")
        who, bypass = cur.fetchone()
        assert bypass, f"seeding needs a BYPASSRLS role; connected as {who}"
    _teardown(conn)
    seeded = _seed(conn)
    yield conn, seeded
    _teardown(conn)
    conn.close()


def _seed(conn):
    s = {}
    with conn.cursor() as cur:
        for uid, email in ((USER_A, EMAIL_A), (USER_B, EMAIL_B)):
            cur.execute("INSERT INTO auth.users (id, email, aud, role) "
                        "VALUES (%s, %s, 'authenticated', 'authenticated')",
                        (uid, email))
        cur.execute("INSERT INTO public.businesses (id, name, api_key, plan_tier) "
                    "VALUES (%s, 'A Ltd', %s, 'starter'), "
                    "       (%s, 'B-PRIVATE-BUSINESS', %s, 'pro')",
                    (BIZ_A, f"bh003-{uuid.uuid4()}", BIZ_B, f"bh003-{uuid.uuid4()}"))
        cur.execute("INSERT INTO public.business_members "
                    "(business_id, user_id, role, is_active) "
                    "VALUES (%s, %s, 'owner', true), (%s, %s, 'owner', true)",
                    (BIZ_A, USER_A, BIZ_B, USER_B))
        for key, biz, name in (("cat_a", BIZ_A, "A Office"),
                               ("cat_b", BIZ_B, "B-PRIVATE-CATEGORY")):
            cur.execute("INSERT INTO public.accounting_categories "
                        "(business_id, name, type) VALUES (%s, %s, 'expense') "
                        "RETURNING id", (biz, name))
            s[key] = str(cur.fetchone()[0])
        for key, biz, cat, desc in (("txn_a", BIZ_A, s["cat_a"], "A txn"),
                                    ("txn_b", BIZ_B, s["cat_b"], "B-PRIVATE-TXN")):
            cur.execute("INSERT INTO public.accounting_transactions "
                        "(business_id, category_id, transaction_date, "
                        " description, amount, type) "
                        "VALUES (%s, %s, '2026-09-01', %s, -10, 'expense') "
                        "RETURNING id", (biz, cat, desc))
            s[key] = str(cur.fetchone()[0])
        for key, biz, num, cust in (("quote_a", BIZ_A, "BH003-A-1", "A customer"),
                                    ("quote_b", BIZ_B, "BH003-B-1", "B-PRIVATE-CUSTOMER")):
            cur.execute("INSERT INTO public.quotes "
                        "(business_id, quote_number, customer_name, job_title) "
                        "VALUES (%s, %s, %s, %s) RETURNING id",
                        (biz, num, cust, "B-PRIVATE-QUOTE" if biz == BIZ_B else "A job"))
            s[key] = str(cur.fetchone()[0])
        for key, biz, title in (("task_a", BIZ_A, "A task"),
                                ("task_b", BIZ_B, "B-PRIVATE-TASK")):
            cur.execute("INSERT INTO public.tasks (business_id, title) "
                        "VALUES (%s, %s) RETURNING id", (biz, title))
            s[key] = str(cur.fetchone()[0])
    return s


def _teardown(conn):
    with conn.cursor() as cur:
        # businesses cascades to members, categories, transactions, quotes,
        # tasks where the FK says so; the rest are swept explicitly.
        for table in ("accounting_transactions", "accounting_categories",
                      "quotes", "tasks", "business_members"):
            cur.execute(f"DELETE FROM public.{table} WHERE business_id IN (%s, %s)",
                        (BIZ_A, BIZ_B))
        cur.execute("DELETE FROM public.businesses WHERE id IN (%s, %s)",
                    (BIZ_A, BIZ_B))
        cur.execute("DELETE FROM auth.users WHERE id IN (%s, %s)", (USER_A, USER_B))


@contextmanager
def acting_as(role, user_id=None, email=None):
    """One transaction as PostgREST would run it for this caller. Rolled back."""
    conn = psycopg2.connect(DATABASE_URL)
    conn.autocommit = False
    try:
        cur = conn.cursor()
        if user_id:
            claims = ('{"sub": "%s", "email": "%s", "role": "%s"}'
                      % (user_id, email or "", role))
            cur.execute("SELECT set_config('request.jwt.claim.sub', %s, true)", (user_id,))
            cur.execute("SELECT set_config('request.jwt.claim.email', %s, true)", (email or "",))
            cur.execute("SELECT set_config('request.jwt.claims', %s, true)", (claims,))
        cur.execute(f"SET LOCAL ROLE {role}")
        yield cur
    finally:
        conn.rollback()
        conn.close()


def as_member_of_a():
    return acting_as("authenticated", USER_A, EMAIL_A)


def as_member_of_b():
    return acting_as("authenticated", USER_B, EMAIL_B)


def rows(cur, sql, params=None):
    cur.execute(sql, params)
    return cur.fetchall()


def assert_write_did_not_happen(cur, sql, params, what):
    """A cross-tenant write must not happen. There are TWO ways it can be
    stopped, and after 030b Release 2 they are both in play on `businesses`:

      * **refused by the GRANT** — `permission denied for table …`. The
        privilege is absent, so the statement never runs. This is the stronger
        of the two: it does not depend on a policy being correct.
      * **filtered by the POLICY** — the statement runs and matches 0 rows.

    Before 030b, `authenticated` held UPDATE and DELETE on `businesses`, so a
    cross-tenant write was stopped by RLS filtering and these tests asserted
    `rowcount == 0`. Release 2 revoked the grants, so the same statements now
    raise instead — and a test that only understood the second route began
    failing on a security IMPROVEMENT. Accepting either is correct; asserting
    only one confuses "the rule changed" with "the rule broke".

    The transaction is left usable: a raised statement aborts it, so each
    attempt runs inside its own savepoint.
    """
    cur.execute("SAVEPOINT attempt")
    try:
        cur.execute(sql, params)
    except psycopg2.errors.InsufficientPrivilege:
        cur.execute("ROLLBACK TO SAVEPOINT attempt")
        return "refused by grant"
    assert cur.rowcount == 0, (
        f"{what}: the statement was permitted AND matched {cur.rowcount} row(s) — "
        "a cross-tenant write succeeded")
    cur.execute("RELEASE SAVEPOINT attempt")
    return "filtered by policy"


def assert_no_b_data(payload, what):
    blob = repr(payload)
    for marker in B_MARKERS:
        assert marker not in blob, (
            f"TENANT ISOLATION FAILURE on the RLS path in {what}: business B's "
            f"{marker!r} reached a caller authenticated as business A.\n"
            f"Rows: {blob[:600]}")


# ── 1. Structural invariants, read as the owner ─────────────────────────────

def test_the_harness_is_talking_to_the_expected_database(db):
    conn, _ = db
    with conn.cursor() as cur:
        cur.execute("SELECT count(*) FROM pg_roles WHERE rolname IN "
                    "('anon','authenticated','service_role')")
        assert cur.fetchone()[0] == 3, "not a Supabase image"
        cur.execute("SELECT auth.uid()")
        assert cur.fetchone()[0] is None
        cur.execute("SELECT to_regprocedure('public.is_business_member(uuid, uuid)')")
        assert cur.fetchone()[0] is not None, "is_business_member() is missing"


def test_every_public_table_is_either_rls_on_or_unreachable_by_client_roles(db):
    """The invariant behind `AGENTS.md` §3.3 and §3.8, stated precisely.

    Default privileges in this image grant anon and authenticated ALL on every
    new public table, so "RLS off" means "publicly reachable" UNLESS the
    grants were revoked. Both states are acceptable; RLS off WITH grants is
    the create_all() trap, live.
    """
    conn, _ = db
    with conn.cursor() as cur:
        # has_any_column_privilege() is the EFFECTIVE check: it sees table
        # grants, column grants, grants to PUBLIC and grants inherited through
        # role membership. role_table_grants sees only direct table grants.
        cur.execute("""
            SELECT c.relname
              FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
             WHERE n.nspname = 'public' AND c.relkind = 'r'
               AND NOT c.relrowsecurity
               AND (has_any_column_privilege('anon', c.oid,
                        'SELECT, INSERT, UPDATE, REFERENCES')
                    OR has_any_column_privilege('authenticated', c.oid,
                        'SELECT, INSERT, UPDATE, REFERENCES')
                    OR has_table_privilege('anon', c.oid, 'DELETE, TRUNCATE')
                    OR has_table_privilege('authenticated', c.oid, 'DELETE, TRUNCATE'))
             ORDER BY 1""")
        exposed = [r[0] for r in cur.fetchall()]
    assert exposed == [], (
        f"RLS OFF with client-role privileges — publicly reachable: {exposed}")


def test_every_rls_table_reachable_by_authenticated_has_a_policy(db):
    conn, _ = db
    with conn.cursor() as cur:
        cur.execute("""
            SELECT c.relname
              FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
             WHERE n.nspname = 'public' AND c.relkind = 'r' AND c.relrowsecurity
               AND NOT EXISTS (SELECT 1 FROM pg_policy p WHERE p.polrelid = c.oid
                                 AND (p.polroles = '{0}'::oid[]
                                      OR p.polroles && ARRAY(SELECT oid FROM pg_roles
                                                              WHERE rolname IN ('anon','authenticated'))))
               AND (has_any_column_privilege('authenticated', c.oid,
                        'SELECT, INSERT, UPDATE')
                    OR has_table_privilege('authenticated', c.oid, 'DELETE'))
             ORDER BY 1""")
        silent = [r[0] for r in cur.fetchall()]
    # RLS on + no policy FOR A CLIENT ROLE = deny-all on the client path. Not
    # a leak; an outage-in-waiting, since no frontend code can be relying on
    # the table. Listed rather than hidden. (A policy scoped to some other
    # role does not count — Codex's point on the first version.)
    assert silent == [], f"RLS on, no client-role policy, still privileged: {silent}"


# The only permissive policies allowed to be unconditionally true for a
# client role. Each is a catalogue table with no tenant column, or a
# published-only read. Anything else appearing here is a finding.
ALLOWED_UNSCOPED_POLICIES = {
    ("accounting_providers", "accounting_providers_public_read"),
    ("automation_rule_templates", "automation_rule_templates_member_read"),
    ("plan_definitions", "plan_definitions_public_read"),
}


def test_no_tenant_table_has_an_unscoped_permissive_policy(db):
    """A `USING (true)` on a table with a business_id column satisfies a
    policy count while isolating nothing, and one permissive `true` defeats
    every restrictive policy on the table. The July 2026 audit found two
    (SEC-02, SEC-03); the replay's prune step removes their ghosts, and
    this test is what notices if they ever come back."""
    conn, _ = db
    with conn.cursor() as cur:
        cur.execute("""
            SELECT c.relname, p.polname
              FROM pg_policy p
              JOIN pg_class c ON c.oid = p.polrelid
              JOIN pg_namespace n ON n.oid = c.relnamespace
             WHERE n.nspname = 'public' AND p.polpermissive
               AND pg_get_expr(p.polqual, p.polrelid) = 'true'
               AND (p.polroles = '{0}'::oid[]
                    OR p.polroles && ARRAY(SELECT oid FROM pg_roles
                                            WHERE rolname IN ('anon','authenticated')))
             ORDER BY 1, 2""")
        unscoped = set(cur.fetchall())
    assert unscoped == ALLOWED_UNSCOPED_POLICIES, (
        f"unexpected unconditional policies: {unscoped - ALLOWED_UNSCOPED_POLICIES}; "
        f"missing expected: {ALLOWED_UNSCOPED_POLICIES - unscoped}")
    # The allowlist is safe only while those tables carry no tenant column.
    with conn.cursor() as cur:
        cur.execute("""
            SELECT table_name FROM information_schema.columns
             WHERE table_schema = 'public' AND column_name = 'business_id'
               AND table_name = ANY(%s)""",
                    ([t for t, _ in ALLOWED_UNSCOPED_POLICIES],))
        tenant_scoped = [r[0] for r in cur.fetchall()]
    assert tenant_scoped == [], (
        f"an allowlisted catalogue table now has business_id: {tenant_scoped}")


# Policies the July capture had that later migrations DROPPED, by name and
# by the migration that did it. A July policy absent from the database
# must be one of these; a July policy present must match its definition.
DROPPED_SINCE_JULY = {
    # 030b Release 2, applied to production 27 Sep 2026. Dropped in the same
    # migration as the revoke (spec PART E, RULED): with the grant gone the
    # policy is unreachable, and a policy that reads as live protection while
    # enforcing nothing would mislead the next person to restore a grant.
    ("businesses", "biz_update_if_owner"):                      "030b Release 2",
    ("businesses", "Members can select their own businesses"):  "030a",
    ("businesses", "Members can view their business"):          "030a",
    ("businesses", "Users can view their businesses"):          "030a",
    ("businesses", "members can read their businesses"):        "030a",
    ("businesses", "Platform admins can view all businesses"):  "030a",
    ("businesses", "Platform admins full access to businesses"): "030a",
    ("stripe_events", "stripe_events_member_access"):           "030a",
    # 047 (MSG-1a): the read-write member policies on the assistant tables
    # become read-only owner policies, and every anon/authenticated grant on
    # both tables is revoked (docs/MSG-1-TICKET.md §2, "Closing an existing gap").
    ("assistant_conversations", "assistant_conversations_member_access"): "047",
    ("assistant_messages", "assistant_messages_member_access"):           "047",
}


def _policy_file(path):
    out = {}
    with open(path, newline="") as f:
        for r in csv.DictReader(l for l in f if not l.startswith("#")):
            out[(r["tablename"], r["policyname"])] = (
                r["cmd"], r["roles"],
                None if r["qual"] == "null" else r["qual"],
                None if r["with_check"] == "null" else r["with_check"])
    return out


def test_every_policy_matches_its_reviewed_definition(db):
    """The exact approved-policy-definition check.

    Codex's third review showed that "references is_business_member" as a
    substring is satisfied by `NOT is_business_member(...)` and by
    `is_business_member(...) OR true`, and that the prune step's match by
    NAME would let a weaker same-named policy through. So this compares
    every live policy's COMPLETE definition — command, roles, USING, WITH
    CHECK, rendered by pg_policies — against the two reviewed files:
    the 5 July 2026 production capture, and the post-July reference for
    what 029/031/033 added. A policy that is not byte-identical to one of
    those, or a reviewed policy that is missing, fails with the diff.
    """
    root = os.path.join(os.path.dirname(__file__), "..", "..")
    approved = _policy_file(os.path.join(root, "audits", "live-policies-2026-07-05.csv"))
    for key in DROPPED_SINCE_JULY:
        assert key in approved, f"{key} is listed as dropped but was never in the July capture"
        del approved[key]
    approved.update(_policy_file(os.path.join(root, "audits", "BH-003-rls-policies-post-july.csv")))

    conn, _ = db
    with conn.cursor() as cur:
        cur.execute("SELECT tablename, policyname, cmd, roles::text, qual, with_check "
                    "FROM pg_policies WHERE schemaname = 'public'")
        live = {(t, p): (cmd, roles, q, w) for t, p, cmd, roles, q, w in cur.fetchall()}

    unexpected = {k: live[k] for k in live if k not in approved}
    missing = {k: approved[k] for k in approved if k not in live}
    changed = {k: (approved[k], live[k]) for k in live if k in approved and live[k] != approved[k]}
    assert not (unexpected or missing or changed), (
        f"\nUNAPPROVED policies present: {sorted(unexpected)}"
        f"\nAPPROVED policies missing:   {sorted(missing)}"
        f"\nDEFINITION CHANGED:          {changed}")
    # 87 through 035; 037 adds six member-only SELECT policies.
    # 87 before 030b Release 2 dropped biz_update_if_owner; 87 again with 035's
    # aria_actions_member_read (each new migration's policies raise this on purpose).
    # 88 with 036's chase_replies_member_read.
    # 94 with 037's six outreach member reads.
    # 95 with 038's outreach_knowledge_member_read (OUT-7 draft, replayed locally).
    # 95 still with 047: two *_member_access dropped, two *_owner_read added.
    assert len(live) == len(approved) == 95


def test_no_policy_negates_membership_or_short_circuits_to_true(db):
    """Cheap semantic guard on top of the exact check, so the failure reads
    as what it is rather than as a definition diff."""
    conn, _ = db
    with conn.cursor() as cur:
        cur.execute("""
            SELECT tablename, policyname,
                   coalesce(qual, '') || ' ' || coalesce(with_check, '')
              FROM pg_policies WHERE schemaname = 'public'""")
        bad = [(t, p) for t, p, expr in cur.fetchall()
               if re.search(r"NOT\s+is_(business_member|platform_admin)|OR\s+true\b|IS NOT NULL\)?\s*$",
                            expr, re.I)]
    assert bad == [], f"policies that negate membership or short-circuit: {bad}"


def test_business_members_update_grant_is_exactly_the_two_030a_columns(db):
    """`users_link_self` is a self-scoped UPDATE policy on the membership
    table. It is safe ONLY together with 030a's column grant: an invitee may
    write `user_id` and `accepted_at` on their own pending row, and nothing
    else — never `role`, never `business_id`. Restore a table-wide UPDATE
    and the policy becomes a cross-tenant pivot while looking unchanged."""
    conn, _ = db
    with conn.cursor() as cur:
        cur.execute("""
            SELECT column_name FROM information_schema.column_privileges
             WHERE table_schema = 'public' AND table_name = 'business_members'
               AND grantee = 'authenticated' AND privilege_type = 'UPDATE'
             ORDER BY 1""")
        cols = [r[0] for r in cur.fetchall()]
        cur.execute("""
            SELECT count(*) FROM information_schema.role_table_grants
             WHERE table_schema = 'public' AND table_name = 'business_members'
               AND grantee = 'authenticated' AND privilege_type = 'UPDATE'""")
        table_level = cur.fetchone()[0]
    assert cols == ["accepted_at", "user_id"], cols
    assert table_level == 0, "table-level UPDATE on business_members is back"


def test_every_policy_on_a_tenant_table_references_the_membership(db):
    """Mike's question, answered for the migration-defined state: does every
    policy on a table carrying `business_id` gate on membership? The
    accepted forms are is_business_member(), a business_members subquery,
    or is_platform_admin() / platform_admins. The exceptions are listed by
    name so a new one cannot slip in as 'probably fine'."""
    conn, _ = db
    accepted = ("is_business_member", "business_members", "is_platform_admin",
                "platform_admins")
    # The membership table itself cannot be gated on membership without
    # recursion; its policies gate on the caller's own identity instead.
    # `users_view_own` also shows an invitee their pending row by email —
    # by design, and the disclosure is one business_id and a role.
    self_scoped = {("business_members", "users_view_own"),
                   ("business_members", "users_link_self"),
                   # 047: a conversation is its user's alone. Read-only, and
                   # defence in depth only: no client role holds any grant on
                   # either table, so the API is the only path.
                   ("assistant_conversations", "assistant_conversations_owner_read"),
                   ("assistant_messages", "assistant_messages_owner_read")}
    with conn.cursor() as cur:
        cur.execute("""
            SELECT c.relname, p.polname,
                   coalesce(pg_get_expr(p.polqual, p.polrelid), '') || ' ' ||
                   coalesce(pg_get_expr(p.polwithcheck, p.polrelid), '')
              FROM pg_policy p
              JOIN pg_class c ON c.oid = p.polrelid
              JOIN pg_namespace n ON n.oid = c.relnamespace
             WHERE n.nspname = 'public'
               AND EXISTS (SELECT 1 FROM information_schema.columns k
                            WHERE k.table_schema = 'public' AND k.table_name = c.relname
                              AND k.column_name = 'business_id')
             ORDER BY 1, 2""")
        offenders = {(t, p) for t, p, expr in cur.fetchall()
                     if not any(a in expr for a in accepted)}
    assert offenders == self_scoped, (
        f"policies on tenant tables not gated on membership: {offenders - self_scoped}; "
        f"expected self-scoped exceptions missing: {self_scoped - offenders}")


def test_no_view_bypasses_the_rls_of_its_base_tables(db):
    """A view runs with its OWNER's privileges unless `security_invoker` is
    on. A view owned by postgres over `calls`, granted SELECT to anon by the
    default ACL, hands cross-tenant aggregates to the anon key however good
    the policies on `calls` are. BH-001's Q1 (`relkind = 'r'`) cannot see
    views; the 3 Sep 2026 dump shows two in production that no migration
    creates (`receptionist_call_stats`, `support_stats`). Vacuous here —
    the replay makes no views — and that is the point: the query is ready
    for the production census."""
    conn, _ = db
    with conn.cursor() as cur:
        cur.execute("""
            SELECT c.relname
              FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
             WHERE n.nspname = 'public' AND c.relkind IN ('v', 'm')
               AND NOT coalesce('security_invoker=on' = ANY(c.reloptions)
                                OR 'security_invoker=true' = ANY(c.reloptions), false)
               AND (has_any_column_privilege('anon', c.oid, 'SELECT')
                    OR has_any_column_privilege('authenticated', c.oid, 'SELECT'))
             ORDER BY 1""")
        leaky = [r[0] for r in cur.fetchall()]
    assert leaky == [], f"views reachable by client roles that run as their owner: {leaky}"


# ── 2. Behaviour, as a member of business A ────────────────────────────────

def test_a_sees_exactly_its_own_business(db):
    _, s = db
    with as_member_of_a() as cur:
        got = rows(cur, "SELECT id::text, name FROM public.businesses ORDER BY name")
    assert got == [(BIZ_A, "A Ltd")]


@pytest.mark.parametrize("table,own_key,own_col", [
    ("accounting_categories", "cat_a", "name"),
    ("accounting_transactions", "txn_a", "description"),
    ("quotes", "quote_a", "customer_name"),
    ("tasks", "task_a", "title"),
])
def test_a_reads_exactly_its_own_rows(db, table, own_key, own_col):
    _, s = db
    with as_member_of_a() as cur:
        got = rows(cur, f"SELECT id::text, business_id::text, {own_col} "
                        f"FROM public.{table} WHERE business_id IN (%s, %s)",
                   (BIZ_A, BIZ_B))
    assert_no_b_data(got, f"SELECT FROM {table}")
    assert [(r[0], r[1]) for r in got] == [(s[own_key], BIZ_A)], (
        f"{table}: expected exactly A's row, got {got}")


def test_a_sees_only_its_own_membership(db):
    with as_member_of_a() as cur:
        got = rows(cur, "SELECT business_id::text, user_id::text "
                        "FROM public.business_members "
                        "WHERE business_id IN (%s, %s)", (BIZ_A, BIZ_B))
    assert got == [(BIZ_A, USER_A)]


def test_a_cannot_update_bs_rows(db):
    _, s = db
    with as_member_of_a() as cur:
        how = {}
        how["businesses"] = assert_write_did_not_happen(
            cur, "UPDATE public.businesses SET name = 'pwned' WHERE id = %s",
            (BIZ_B,), "A updating B's business row")
        how["accounting_transactions"] = assert_write_did_not_happen(
            cur, "UPDATE public.accounting_transactions SET description = 'pwned' "
                 "WHERE id = %s", (s["txn_b"],), "A updating B's transaction")
        how["quotes"] = assert_write_did_not_happen(
            cur, "UPDATE public.quotes SET customer_name = 'pwned' WHERE id = %s",
            (s["quote_b"],), "A updating B's quote")

    # After 030b Release 2, `businesses` is refused at the GRANT — the stronger
    # route, because it does not depend on a policy being right. The other two
    # tables still rely on their policies, which is the documented design: the
    # revoke was scoped to `businesses`, the table that carries entitlement.
    assert how["businesses"] == "refused by grant", (
        f"businesses was {how['businesses']} — 030b Release 2's revoke is not "
        "in effect on this database")
    assert how["accounting_transactions"] == "filtered by policy"
    assert how["quotes"] == "filtered by policy"


def test_a_cannot_delete_bs_rows(db):
    _, s = db
    with as_member_of_a() as cur:
        assert assert_write_did_not_happen(
            cur, "DELETE FROM public.accounting_transactions WHERE id = %s",
            (s["txn_b"],), "A deleting B's transaction") == "filtered by policy"
        assert assert_write_did_not_happen(
            cur, "DELETE FROM public.tasks WHERE id = %s",
            (s["task_b"],), "A deleting B's task") == "filtered by policy"
        # DELETE on `businesses` went with 030b Release 2's SECTION 2.
        assert assert_write_did_not_happen(
            cur, "DELETE FROM public.businesses WHERE id = %s",
            (BIZ_B,), "A deleting B's business") == "refused by grant"


@pytest.mark.parametrize("table,columns,values", [
    ("accounting_categories", "(business_id, name, type)", "(%s, 'x', 'expense')"),
    ("accounting_transactions",
     "(business_id, transaction_date, description, amount, type)",
     "(%s, '2026-09-01', 'x', -1, 'expense')"),
    ("quotes", "(business_id, quote_number, customer_name, job_title)",
     "(%s, 'BH003-X', 'x', 'x')"),
    ("tasks", "(business_id, title)", "(%s, 'x')"),
])
def test_a_cannot_insert_into_bs_scope(db, table, columns, values):
    """WITH CHECK is the write-side gate. A NULL with_check on a member
    policy would let A write a row it can never read back — into B."""
    with as_member_of_a() as cur:
        with pytest.raises(psycopg2.errors.InsufficientPrivilege):
            cur.execute(f"INSERT INTO public.{table} {columns} VALUES {values}", (BIZ_B,))


def test_a_can_still_write_into_its_own_scope(db):
    """The positive control: refusing everything is not isolation."""
    with as_member_of_a() as cur:
        cur.execute("INSERT INTO public.accounting_transactions "
                    "(business_id, transaction_date, description, amount, type) "
                    "VALUES (%s, '2026-09-02', 'A can write', -1, 'expense') "
                    "RETURNING id", (BIZ_A,))
        assert cur.fetchone() is not None
        cur.execute("UPDATE public.tasks SET title = 'A can edit' WHERE business_id = %s",
                    (BIZ_A,))
        assert cur.rowcount == 1


def test_the_reverse_direction_holds(db):
    _, s = db
    with as_member_of_b() as cur:
        got = rows(cur, "SELECT id::text FROM public.businesses")
        assert got == [(BIZ_B,)]
        got = rows(cur, "SELECT id::text FROM public.accounting_transactions "
                        "WHERE business_id IN (%s, %s)", (BIZ_A, BIZ_B))
        assert got == [(s["txn_b"],)]
        assert assert_write_did_not_happen(
            cur, "UPDATE public.businesses SET name = 'pwned' WHERE id = %s",
            (BIZ_A,), "B updating A's business row") == "refused by grant"


def test_a_member_of_no_business_sees_nothing(db):
    stranger = "cccccccc-0000-4000-8000-00000000000c"
    with acting_as("authenticated", stranger, "nobody@example.invalid") as cur:
        for table in ("businesses", "business_members", "accounting_transactions",
                      "quotes", "tasks"):
            assert rows(cur, f"SELECT 1 FROM public.{table} LIMIT 1") == [], table


def test_anon_sees_nothing(db):
    with acting_as("anon") as cur:
        for table in ("businesses", "business_members", "accounting_transactions",
                      "quotes", "tasks"):
            try:
                got = rows(cur, f"SELECT 1 FROM public.{table} LIMIT 1")
            except psycopg2.errors.InsufficientPrivilege:
                cur.connection.rollback()
                cur.execute("SET LOCAL ROLE anon")
                continue    # no grant at all is the stronger refusal
            assert got == [], f"anon read {table}"


# ── 3. The RED one: entitlement self-service through the client path ───────
#
# RC1 P0-3 / 030b Release 2. `033` narrowed `authenticated`'s UPDATE on
# `businesses` from table-level to a COLUMN LIST — and that list still
# contains plan_tier, is_active, feature_flags, limits and
# subscription_status. With `biz_update_if_owner` permitting an owner to
# update their own row, an owner can raise their own tier from the browser.
# Column grants do not appear in role_table_grants (BH-001 Q6), only in
# column_privileges (Q4).

ENTITLEMENT_COLUMNS = ("plan_tier", "is_active", "feature_flags", "limits",
                       "subscription_status")


ENTITLEMENT_COLUMNS_ONCE_WRITABLE = (
    "plan_tier", "is_active", "feature_flags", "limits", "subscription_status",
    "api_key",
)


def test_authenticated_may_update_no_column_of_businesses(db):
    """030b Release 2, applied to production 27 Sep 2026.

    This test used to assert the OPPOSITE — that the grant existed — and its
    failure message said: "no column grant at all … if that is 030b Release 2,
    update this test to assert emptiness". That is what happened, so this is
    that update.

    What was true until 27 Sep: `033` SECTION 5 had narrowed a table-level
    UPDATE to a 26-column list, and the list still contained `plan_tier`,
    `is_active`, `feature_flags`, `limits`, `subscription_status` and
    `api_key`. With `biz_update_if_owner` authorising the row, an owner could
    set their own tier from the browser with the public anon key. That was
    RC1 P0-3, and `audits/BH-001-Q4b-RESULT.md` is the production evidence
    that it was open.

    What is true now: no column, and no table-level grant either. Asserting
    emptiness rather than "not the six" is deliberate — a future partial
    re-grant for some ordinary column would be a decision someone should have
    to make against this test, not a change it waves through.
    """
    conn, _ = db
    with conn.cursor() as cur:
        cur.execute("""
            SELECT privilege_type, column_name
              FROM information_schema.column_privileges
             WHERE table_schema = 'public' AND table_name = 'businesses'
               AND grantee = 'authenticated'
               AND privilege_type IN ('UPDATE', 'INSERT')
             ORDER BY 1, 2""")
        writable = cur.fetchall()
        # EFFECTIVE privilege, not only the direct grant: has_column_privilege
        # also sees PUBLIC and grants inherited through role membership, which
        # a revoke naming `authenticated` would not have removed.
        cur.execute("""
            SELECT count(*) FILTER (WHERE has_column_privilege(
                       'authenticated','public.businesses',column_name,'UPDATE')),
                   count(*) FILTER (WHERE has_column_privilege(
                       'authenticated','public.businesses',column_name,'INSERT'))
              FROM information_schema.columns
             WHERE table_schema = 'public' AND table_name = 'businesses'""")
        effective_update, effective_insert = cur.fetchone()

    assert writable == [], (
        f"authenticated can still write columns of businesses: {writable}")
    assert (effective_update, effective_insert) == (0, 0), (
        f"EFFECTIVE privilege survives the revoke — UPDATE on "
        f"{effective_update} columns, INSERT on {effective_insert}. A grant to "
        "PUBLIC or one inherited through role membership would do this, and a "
        "REVOKE naming `authenticated` does not remove it.")


def test_the_entitlement_columns_are_specifically_unwritable(db):
    """The six that made P0-3 what it was, named individually so the failure
    says which one came back rather than only that something did."""
    conn, _ = db
    with conn.cursor() as cur:
        back = []
        for column in ENTITLEMENT_COLUMNS_ONCE_WRITABLE:
            cur.execute("""SELECT has_column_privilege(
                             'authenticated','public.businesses',%s,'UPDATE')""",
                        (column,))
            if cur.fetchone()[0]:
                back.append(column)
    assert back == [], (
        f"an owner can write these from the browser again: {back}. RC1 P0-3 was "
        "closed on 27 Sep 2026 by audits/030b-PROD-RUNBOOK.md; if this fails, "
        "either ROLLBACK 1 was run or a grant has been restored.")


@pytest.mark.parametrize("column,value", [
    ("plan_tier", "'business'"),
    ("is_active", "true"),
    ("feature_flags", "'{\"receptionist\": true}'::jsonb"),
    ("subscription_status", "'active'"),
])
def test_an_owner_cannot_raise_their_own_entitlement(db, column, value):
    """RC1 P0-3, CLOSED in production 27 Sep 2026.

    These four carried `xfail(strict=True)` until Release 2 ran: the defect was
    real, the tests documented it, and strict xfail meant the marker had to come
    off in the same change that fixed it. This is that change — the markers are
    gone and the tests now assert the closure.

    `subscription_status` is the one worth naming. After BH-006 it is the column
    `auth.resolve_access_level` reads, so writing `'active'` here was a way to
    restore full access without paying — the webhook work and the paywall hole
    met at this column.

    Refusal must come from the GRANT, not from the policy. Release 2 dropped
    `biz_update_if_owner` precisely so that protection lives in one place — the
    absence of the grant — rather than reading as if a policy enforced it.
    """
    with as_member_of_a() as cur:
        with pytest.raises(psycopg2.errors.InsufficientPrivilege):
            cur.execute(f"UPDATE public.businesses SET {column} = {value} "
                        f"WHERE id = %s", (BIZ_A,))


def test_an_owner_cannot_insert_a_business_from_the_client(db):
    """Was: refused by RLS while the table grant existed. Now: refused by the
    absence of the grant, since 030b Release 2 revoked INSERT too — which
    closes the business-creation hole the 030b spec's scope note 1 flagged
    (`AdminDashboard.tsx:380` was an INSERT, not an update, so `REVOKE UPDATE`
    alone would have left it open)."""
    with as_member_of_a() as cur:
        with pytest.raises(psycopg2.errors.InsufficientPrivilege):
            cur.execute("INSERT INTO public.businesses (name, api_key) "
                        "VALUES ('from-browser', %s)", (f"bh003-{uuid.uuid4()}",))
