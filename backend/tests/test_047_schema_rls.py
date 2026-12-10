"""MSG-1a: migration 047 (messenger core) on real PostgreSQL. Deliberately red until 047 exists.

Contract: docs/MSG-1-TICKET.md §2 (v4, Codex packet review 4 APPROVED; §2 amended after Codex test review 1:
contract names, deletion paths, harness). Loopback harness only (scripts/rls-local.sh up applies 047 after pruning,
saving the pre-047 catalog to harness.pre047 first); every row and every rollback rehearsal runs
inside a transaction that is rolled back. A skip is not Postgres verification: the completion evidence must be a
run with RLS_LOCAL_DATABASE_URL set.

Constraint and policy names below are part of the contract: a refusal must come from exactly the named rule.
The two rollback files are plain SQL with no transaction control (the runbook wraps them), so these tests can
rehearse them inside a transaction:
    backend/migrations/047_messenger_core_rollback_r1.sql   (no messenger data yet: full restore)
    backend/migrations/047_messenger_core_rollback_r2.sql   (data exists: switch off, never re-expose)
"""
import json
import os
import re
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import urlparse
from uuid import uuid4

import pytest

URL = os.getenv("RLS_LOCAL_DATABASE_URL", "")
pytestmark = pytest.mark.skipif(not URL, reason="RLS_LOCAL_DATABASE_URL is not set. A skip is not a pass.")
if URL and urlparse(URL).hostname not in ("127.0.0.1", "localhost", "::1"):
    raise RuntimeError("REFUSING TO RUN: loopback only")      # never staging or production

import psycopg2  # noqa: E402
from psycopg2 import errors, sql  # noqa: E402
from psycopg2.extras import Json  # noqa: E402

MIGRATIONS = Path(__file__).resolve().parents[1] / "migrations"
R1 = MIGRATIONS / "047_messenger_core_rollback_r1.sql"
R2 = MIGRATIONS / "047_messenger_core_rollback_r2.sql"
FORWARD = MIGRATIONS / "047_messenger_core.sql"
SNAPSHOT_SQL = (Path(__file__).resolve().parent / "sql" / "snapshot_047.sql").read_text()
LATER = "2030-01-01T00:00:00+00:00"

NEW_TABLES = ("assistant_turns", "assistant_turn_rounds", "assistant_turn_charges", "assistant_tool_calls",
              "messenger_daily_usage")
ASSISTANT_TABLES = ("assistant_conversations", "assistant_messages")
PRIVILEGES = ("SELECT", "INSERT", "UPDATE", "DELETE", "TRUNCATE", "REFERENCES", "TRIGGER")

# The 035 read policy, as replayed. R1 must restore exactly this expression.
POLICY_035 = ("(is_business_member(auth.uid(), business_id) OR is_platform_admin(auth.uid()))")

# ------------------------------------------------------------------------------------------------ harness ---


@pytest.fixture
def db():
    conn = psycopg2.connect(URL)
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT rolbypassrls FROM pg_roles WHERE rolname = current_user")
            assert cur.fetchone()[0], "the seed connection must bypass RLS, like the backend"
            yield cur
    finally:
        conn.rollback()
        conn.close()


def insert(cur, table, values):
    values = {"id": str(uuid4()), **values}
    cur.execute(sql.SQL("INSERT INTO public.{} ({}) VALUES ({}) RETURNING id").format(
        sql.Identifier(table), sql.SQL(", ").join(map(sql.Identifier, values)),
        sql.SQL(", ").join(sql.Placeholder() for _ in values)),
        [Json(v) if isinstance(v, (dict, list)) else v for v in values.values()])
    return str(cur.fetchone()[0])


@contextmanager
def savepoint(cur):
    cur.execute("SAVEPOINT attempt")
    try:
        yield
    finally:
        cur.execute("ROLLBACK TO SAVEPOINT attempt")
        cur.execute("RELEASE SAVEPOINT attempt")


def refused(cur, constraint, table, values, pgcode=None):
    """The insert is refused by exactly this constraint (its name), never some other error."""
    with savepoint(cur):
        with pytest.raises(psycopg2.Error) as exc:
            insert(cur, table, values)
    assert exc.value.diag.constraint_name == constraint, str(exc.value)
    if pgcode:
        assert exc.value.pgcode == pgcode


@contextmanager
def acting_as(cur, role, user=None):
    """Transaction-local role and JWT claims, as BH-003 and OUT-3 do."""
    cur.execute("SAVEPOINT caller")
    claims = {"sub": user, "role": role} if user else {}
    cur.execute("SELECT set_config('request.jwt.claim.sub', %s, true)", (user or "",))
    cur.execute("SELECT set_config('request.jwt.claims', %s, true)", (json.dumps(claims),))
    cur.execute(sql.SQL("SET LOCAL ROLE {}").format(sql.Identifier(role)))
    try:
        yield
    finally:
        cur.execute("ROLLBACK TO SAVEPOINT caller")
        cur.execute("RELEASE SAVEPOINT caller")


def user(cur):
    uid = str(uuid4())
    cur.execute("INSERT INTO auth.users (id, email, aud, role) VALUES (%s, %s, 'authenticated', 'authenticated')",
                (uid, f"{uid}@example.invalid"))
    return uid


def business(cur, *members):
    biz = insert(cur, "businesses", {"name": "047 test", "api_key": str(uuid4()), "plan_tier": "starter"})
    for m in members:
        insert(cur, "business_members", {"business_id": biz, "user_id": m, "role": "owner", "is_active": True})
    return biz


@pytest.fixture
def world(db):
    """Business A with owner `a1` and member `a2`; business B with `b1`; a platform admin in neither."""
    a1, a2, b1, admin = user(db), user(db), user(db), user(db)
    biz_a, biz_b = business(db, a1, a2), business(db, b1)
    db.execute("INSERT INTO public.platform_admins (user_id) VALUES (%s)", (admin,))
    conv = insert(db, "assistant_conversations", {"user_id": a1, "business_id": biz_a, "origin": "messenger"})
    return dict(a1=a1, a2=a2, b1=b1, admin=admin, biz_a=biz_a, biz_b=biz_b, conv=conv)


def card(cur, w, private=True, status="proposed"):
    values = {"business_id": w["biz_a"], "action_type": "send_email", "status": status,
              "payload": {"to": "c@example.invalid", "subject": "s", "body": "b"}, "expires_at": LATER}
    if private:
        values.update(conversation_id=w["conv"], owner_user_id=w["a1"])
    return insert(cur, "aria_actions", values)


def turn(cur, w, **over):
    values = {"business_id": w["biz_a"], "user_id": w["a1"], "conversation_id": w["conv"],
              "client_turn_id": "client-" + uuid4().hex[:12], "fingerprint": "f" * 64, "uk_date": "2026-12-02"}
    values.update(over)
    return insert(cur, "assistant_turns", values)


def columns(cur, table):
    cur.execute("""SELECT column_name, data_type, is_nullable, column_default FROM information_schema.columns
                   WHERE table_schema = 'public' AND table_name = %s""", (table,))
    return {r[0]: (r[1], r[2] == "YES", r[3]) for r in cur.fetchall()}


def visible(cur, table, row_id, role, uid):
    with acting_as(cur, role, uid):
        cur.execute(sql.SQL("SELECT count(*) FROM public.{} WHERE id = %s").format(sql.Identifier(table)), (row_id,))
        return cur.fetchone()[0] == 1


# ------------------------------------------------------------------------------------------- 1 · columns ---

EXPECTED_COLUMNS = {
    "assistant_conversations": {
        "title": ("text", True), "pinned": ("boolean", False), "archived_at": ("timestamp with time zone", True),
        "last_message_at": ("timestamp with time zone", True), "kind": ("text", False), "origin": ("text", False),
        "summary": ("text", True), "summary_sources": ("jsonb", False), "summary_through": ("uuid", True),
        "deleting_at": ("timestamp with time zone", True), "deleted_at": ("timestamp with time zone", True)},
    "assistant_messages": {"kind": ("text", False), "payload": ("jsonb", False), "turn_id": ("uuid", True)},
    "assistant_turns": {
        "id": ("uuid", False), "business_id": ("uuid", False), "user_id": ("uuid", False),
        "conversation_id": ("uuid", False), "client_turn_id": ("text", False), "fingerprint": ("text", False),
        "uk_date": ("date", False), "state": ("text", False), "authorisation": ("jsonb", True),
        "lease_token": ("uuid", True), "lease_expires_at": ("timestamp with time zone", True),
        "heartbeat_at": ("timestamp with time zone", True), "deadline_at": ("timestamp with time zone", True),
        "reserved_credits": ("integer", False), "reserved_pence": ("numeric", False),
        "settled_credits": ("integer", True), "settled_pence": ("numeric", True),
        "settled_at": ("timestamp with time zone", True), "result_message_id": ("uuid", True),
        "error": ("text", True), "created_at": ("timestamp with time zone", False),
        "updated_at": ("timestamp with time zone", False)},
    "assistant_turn_rounds": {
        "id": ("uuid", False), "turn_id": ("uuid", False), "business_id": ("uuid", False), "round": ("integer", False),
        "attempt": ("integer", False), "provider": ("text", False), "model": ("text", False),
        "content": ("text", True), "tool_calls": ("jsonb", False), "outcome": ("text", False),
        "created_at": ("timestamp with time zone", False)},
    "assistant_turn_charges": {
        "id": ("uuid", False), "turn_id": ("uuid", False), "business_id": ("uuid", False), "kind": ("text", False),
        "seq": ("integer", False), "provider": ("text", False), "model": ("text", False),
        "input_tokens": ("integer", True), "output_tokens": ("integer", True), "estimated": ("boolean", True),
        "worst_pence": ("numeric", False), "pence": ("numeric", True), "state": ("text", False),
        "created_at": ("timestamp with time zone", False)},
    "assistant_tool_calls": {
        "id": ("uuid", False), "business_id": ("uuid", False), "turn_id": ("uuid", True), "job_id": ("uuid", True),
        "round": ("integer", False), "sequence": ("integer", False), "provider_call_id": ("text", True),
        "tool": ("text", False), "operation": ("text", False), "target_key": ("text", True),
        "arguments": ("jsonb", False), "argument_fingerprint": ("text", False), "operation_key": ("text", False),
        "state": ("text", False), "result": ("jsonb", True), "result_ref": ("text", True),
        "created_at": ("timestamp with time zone", False)},
    "messenger_daily_usage": {
        "business_id": ("uuid", False), "uk_date": ("date", False), "credits_reserved": ("integer", False),
        "credits_used": ("integer", False), "pence_reserved": ("numeric", False), "pence_used": ("numeric", False),
        "updated_at": ("timestamp with time zone", False)},
    "aria_actions": {"owner_user_id": ("uuid", True), "conversation_id": ("uuid", True),
                     "operation_key": ("text", True), "created_via": ("uuid", True)},
    "tasks": {"created_by_user_id": ("uuid", True), "conversation_id": ("uuid", True),
              "operation_key": ("text", True), "created_via": ("uuid", True)},
}


@pytest.mark.parametrize("table", sorted(EXPECTED_COLUMNS))
def test_columns_types_and_nullability(db, table):
    got = columns(db, table)
    for name, (dtype, nullable) in EXPECTED_COLUMNS[table].items():
        assert name in got, f"{table}.{name} missing"
        assert got[name][:2] == (dtype, nullable), f"{table}.{name}: {got[name][:2]} != {(dtype, nullable)}"


@pytest.mark.parametrize("table", sorted(NEW_TABLES))
def test_new_tables_have_exactly_the_contract_columns(db, table):
    assert set(columns(db, table)) == set(EXPECTED_COLUMNS[table])


def test_existing_columns_are_untouched(db):
    conv, msg = columns(db, "assistant_conversations"), columns(db, "assistant_messages")
    for name in ("id", "user_id", "business_id", "created_at", "updated_at"):
        assert name in conv
    for name in ("id", "conversation_id", "business_id", "user_id", "role", "content", "created_at"):
        assert name in msg
    assert columns(db, "aria_actions")["status"][:2] == ("text", False)


def test_defaults_on_existing_rows(db, world):
    db.execute("SELECT pinned, kind, summary_sources FROM assistant_conversations WHERE id = %s", (world["conv"],))
    assert db.fetchone() == (False, "chat", [])
    legacy = insert(db, "assistant_conversations", {"user_id": world["a1"], "business_id": world["biz_a"]})
    db.execute("SELECT origin FROM assistant_conversations WHERE id = %s", (legacy,))
    assert db.fetchone()[0] == "legacy"
    m = insert(db, "assistant_messages", {"conversation_id": legacy, "business_id": world["biz_a"],
                                          "user_id": world["a1"], "role": "user", "content": "hi"})
    db.execute("SELECT kind, payload, turn_id FROM assistant_messages WHERE id = %s", (m,))
    assert db.fetchone() == ("text", {}, None)
    t = turn(db, world)
    db.execute("SELECT state, reserved_credits, reserved_pence FROM assistant_turns WHERE id = %s", (t,))
    assert db.fetchone() == ("claimed", 0, 0)


# ------------------------------------------------------------------------------- 2 · checks and uniques ---

@pytest.mark.parametrize("over, constraint", [
    ({"kind": "other"}, "assistant_conversations_kind_chk"),
    ({"origin": "api"}, "assistant_conversations_origin_chk"),
    ({"title": "x" * 121}, "assistant_conversations_title_len_chk"),
    ({"summary": "x" * 4001}, "assistant_conversations_summary_len_chk"),
])
def test_conversation_checks(db, world, over, constraint):
    refused(db, constraint, "assistant_conversations",
            {"user_id": world["a1"], "business_id": world["biz_a"], **over})


def test_conversation_limits_are_allowed(db, world):
    insert(db, "assistant_conversations", {"user_id": world["a1"], "business_id": world["biz_a"],
                                           "title": "x" * 120, "summary": "x" * 4000, "kind": "brief"})


@pytest.mark.parametrize("kind", ["text", "card", "task", "quote_draft", "document", "brief", "job_update"])
def test_message_kinds_allowed(db, world, kind):
    insert(db, "assistant_messages", {"conversation_id": world["conv"], "business_id": world["biz_a"],
                                      "user_id": world["a1"], "role": "assistant", "content": "x", "kind": kind})


def test_message_kind_check(db, world):
    refused(db, "assistant_messages_kind_chk", "assistant_messages",
            {"conversation_id": world["conv"], "business_id": world["biz_a"], "user_id": world["a1"],
             "role": "assistant", "content": "x", "kind": "html"})


@pytest.mark.parametrize("over, constraint", [
    ({"state": "paused"}, "assistant_turns_state_chk"),
    ({"client_turn_id": "short"}, "assistant_turns_client_turn_id_len_chk"),
    ({"client_turn_id": "x" * 65}, "assistant_turns_client_turn_id_len_chk"),
    ({"reserved_credits": -1}, "assistant_turns_reserved_credits_chk"),
    ({"reserved_pence": -0.01}, "assistant_turns_reserved_pence_chk"),
    ({"settled_credits": -1, "settled_at": "2026-12-02T10:00:00Z"}, "assistant_turns_settled_credits_chk"),
    ({"settled_credits": 1}, "assistant_turns_settled_chk"),                     # settled_at missing
    ({"settled_at": "2026-12-02T10:00:00Z"}, "assistant_turns_settled_chk"),     # settled_credits missing
])
def test_turn_checks(db, world, over, constraint):
    values = {"business_id": world["biz_a"], "user_id": world["a1"], "conversation_id": world["conv"],
              "client_turn_id": "client-" + uuid4().hex[:12], "fingerprint": "f" * 64, "uk_date": "2026-12-02"}
    values.update(over)
    refused(db, constraint, "assistant_turns", values)


def test_client_turn_id_is_unique_per_user_and_conversation(db, world):
    turn(db, world, client_turn_id="same-turn-id", state="done")
    refused(db, "assistant_turns_client_uq", "assistant_turns",
            {"business_id": world["biz_a"], "user_id": world["a1"], "conversation_id": world["conv"],
             "client_turn_id": "same-turn-id", "fingerprint": "g" * 64, "uk_date": "2026-12-02", "state": "done"})
    other = insert(db, "assistant_conversations", {"user_id": world["a1"], "business_id": world["biz_a"]})
    turn(db, world, conversation_id=other, client_turn_id="same-turn-id", state="done")   # another conversation


@pytest.mark.parametrize("first, second, allowed", [
    ("claimed", "running", False), ("running", "running", False), ("claimed", "claimed", False),
    ("done", "running", True), ("failed", "claimed", True), ("cancelled", "running", True),
    ("unknown", "running", True),
])
def test_one_active_turn_per_conversation(db, world, first, second, allowed):
    turn(db, world, state=first)
    if allowed:
        turn(db, world, state=second)
    else:
        refused(db, "assistant_turns_one_active_uq", "assistant_turns",
                {"business_id": world["biz_a"], "user_id": world["a1"], "conversation_id": world["conv"],
                 "client_turn_id": "client-" + uuid4().hex[:12], "fingerprint": "f" * 64,
                 "uk_date": "2026-12-02", "state": second})


def test_turn_conversation_cannot_be_deleted_while_referenced(db, world):
    turn(db, world, state="done")
    with savepoint(db):
        with pytest.raises(errors.ForeignKeyViolation):
            db.execute("DELETE FROM assistant_conversations WHERE id = %s", (world["conv"],))


def test_rounds_checks_and_uniqueness(db, world):
    t = turn(db, world)
    base = {"turn_id": t, "business_id": world["biz_a"], "round": 1, "attempt": 1, "provider": "openai",
            "model": "m", "outcome": "completed"}
    insert(db, "assistant_turn_rounds", base)
    refused(db, "assistant_turn_rounds_attempt_uq", "assistant_turn_rounds", base)
    refused(db, "assistant_turn_rounds_outcome_chk", "assistant_turn_rounds", {**base, "attempt": 2, "outcome": "x"})
    refused(db, "assistant_turn_rounds_round_chk", "assistant_turn_rounds", {**base, "round": 0, "attempt": 3})
    refused(db, "assistant_turn_rounds_attempt_chk", "assistant_turn_rounds", {**base, "round": 2, "attempt": 0})
    db.execute("SELECT tool_calls FROM assistant_turn_rounds WHERE turn_id = %s", (t,))
    assert db.fetchone()[0] == []


def test_charges_checks_and_uniqueness(db, world):
    t = turn(db, world)
    base = {"turn_id": t, "business_id": world["biz_a"], "kind": "authorise", "seq": 1, "provider": "openai",
            "model": "m", "worst_pence": 1.5}
    insert(db, "assistant_turn_charges", base)
    db.execute("SELECT state, pence FROM assistant_turn_charges WHERE turn_id = %s", (t,))
    assert db.fetchone() == ("pending", None)
    refused(db, "assistant_turn_charges_seq_uq", "assistant_turn_charges", base)
    for seq, kind in enumerate(("round", "title", "summary", "nested"), start=20):
        insert(db, "assistant_turn_charges", {**base, "seq": seq, "kind": kind})
    insert(db, "assistant_turn_charges", {**base, "seq": 30, "state": "completed", "pence": 0,
                                          "input_tokens": 0, "output_tokens": 0, "estimated": False})
    insert(db, "assistant_turn_charges", {**base, "seq": 31, "state": "failed", "worst_pence": 0})
    refused(db, "assistant_turn_charges_kind_chk", "assistant_turn_charges", {**base, "seq": 2, "kind": "other"})
    refused(db, "assistant_turn_charges_state_chk", "assistant_turn_charges", {**base, "seq": 3, "state": "lost"})
    refused(db, "assistant_turn_charges_worst_pence_chk", "assistant_turn_charges",
            {**base, "seq": 4, "worst_pence": -1})
    refused(db, "assistant_turn_charges_pence_chk", "assistant_turn_charges", {**base, "seq": 5, "pence": -1})
    refused(db, "assistant_turn_charges_tokens_chk", "assistant_turn_charges",
            {**base, "seq": 6, "input_tokens": -1})
    refused(db, "assistant_turn_charges_tokens_chk", "assistant_turn_charges",
            {**base, "seq": 7, "output_tokens": -1})


def tool_call(w, t, **over):
    values = {"business_id": w["biz_a"], "turn_id": t, "round": 1, "sequence": 1, "tool": "create_task",
              "operation": "create_task", "arguments": {"title": "Order the skip"}, "argument_fingerprint": "a" * 64,
              "operation_key": "k-" + uuid4().hex, "state": "committed"}
    values.update(over)
    return values


def test_tool_call_checks_and_uniqueness(db, world):
    t = turn(db, world)
    first = tool_call(world, t, target_key="create_task:Order the skip")
    insert(db, "assistant_tool_calls", first)
    refused(db, "assistant_tool_calls_operation_key_key", "assistant_tool_calls",
            tool_call(world, t, sequence=2, operation_key=first["operation_key"]))
    refused(db, "assistant_tool_calls_sequence_uq", "assistant_tool_calls", tool_call(world, t))
    refused(db, "assistant_tool_calls_state_chk", "assistant_tool_calls", tool_call(world, t, sequence=3,
                                                                                    state="started"))
    refused(db, "assistant_tool_calls_owner_chk", "assistant_tool_calls",
            tool_call(world, None, sequence=4))                                   # neither turn nor job
    refused(db, "assistant_tool_calls_owner_chk", "assistant_tool_calls",
            tool_call(world, t, sequence=5, job_id=str(uuid4())))                 # both


def test_one_committed_write_per_target(db, world):
    t = turn(db, world)
    insert(db, "assistant_tool_calls", tool_call(world, t, target_key="chase:inv-1"))
    refused(db, "assistant_tool_calls_target_uq", "assistant_tool_calls",
            tool_call(world, t, sequence=2, target_key="chase:inv-1"))
    # refused and failed rows don't hold the target; reads have no target
    insert(db, "assistant_tool_calls", tool_call(world, t, sequence=3, target_key="chase:inv-1", state="refused"))
    insert(db, "assistant_tool_calls", tool_call(world, t, sequence=4, target_key="chase:inv-1", state="failed"))
    insert(db, "assistant_tool_calls", tool_call(world, t, sequence=5, target_key=None, tool="list_invoices",
                                                 operation="read"))
    insert(db, "assistant_tool_calls", tool_call(world, t, sequence=6, target_key=None, tool="list_invoices",
                                                 operation="read"))
    t2 = turn(db, world, state="done", client_turn_id="client-second-1")
    insert(db, "assistant_tool_calls", tool_call(world, t2, target_key="chase:inv-1"))  # another turn


def test_daily_usage_key_and_counters(db, world):
    base = {"business_id": world["biz_a"], "uk_date": "2026-12-02"}
    db.execute("INSERT INTO messenger_daily_usage (business_id, uk_date) VALUES (%s, %s)",
               (base["business_id"], base["uk_date"]))
    db.execute("SELECT credits_reserved, credits_used, pence_reserved, pence_used FROM messenger_daily_usage "
               "WHERE business_id = %s", (base["business_id"],))
    assert db.fetchone() == (0, 0, 0, 0)
    with savepoint(db):
        with pytest.raises(errors.UniqueViolation) as exc:
            db.execute("INSERT INTO messenger_daily_usage (business_id, uk_date) VALUES (%s, %s)",
                       (base["business_id"], base["uk_date"]))
        assert exc.value.diag.constraint_name == "messenger_daily_usage_pkey"
    for column in ("credits_reserved", "credits_used", "pence_reserved", "pence_used"):
        with savepoint(db):
            with pytest.raises(errors.CheckViolation) as exc:
                db.execute(sql.SQL("UPDATE messenger_daily_usage SET {} = -1 WHERE business_id = %s").format(
                    sql.Identifier(column)), (base["business_id"],))
            assert exc.value.diag.constraint_name == "messenger_daily_usage_counters_chk"


def test_card_owner_check_and_operation_key(db, world):
    card(db, world, private=False)                                               # legacy: both NULL
    insert(db, "aria_actions", {"business_id": world["biz_a"], "action_type": "send_email",
                                "payload": {"to": "c@example.invalid"}, "expires_at": LATER,
                                "owner_user_id": world["a1"]})                     # private, no conversation (allowed)
    refused(db, "aria_actions_owner_chk", "aria_actions",
            {"business_id": world["biz_a"], "action_type": "send_email", "payload": {"to": "c@example.invalid"},
             "expires_at": LATER, "conversation_id": world["conv"]})             # conversation without owner
    insert(db, "aria_actions", {"business_id": world["biz_a"], "action_type": "send_email",
                                "payload": {"to": "c@example.invalid"}, "expires_at": LATER, "operation_key": "op-1"})
    refused(db, "aria_actions_operation_key_uq", "aria_actions",
            {"business_id": world["biz_a"], "action_type": "send_email", "payload": {"to": "c@example.invalid"},
             "expires_at": LATER, "operation_key": "op-1"})


@pytest.mark.parametrize("action_type", ["send_email", "send_invoice_chase", "create_calendar_event",
                                         "create_task", "send_outreach", "reply_outreach"])
def test_037_action_types_are_preserved(db, world, action_type):
    insert(db, "aria_actions", {"business_id": world["biz_a"], "action_type": action_type, "payload": {},
                                "expires_at": LATER})


def test_deleting_a_conversation_clears_card_and_task_links_and_keeps_privacy(db, world):
    """Cards and tasks: SET NULL (§2). The card keeps owner_user_id, so it stays private."""
    c = card(db, world)
    t = insert(db, "tasks", {"business_id": world["biz_a"], "title": "a", "conversation_id": world["conv"],
                             "created_by_user_id": world["a1"]})
    db.execute("DELETE FROM assistant_conversations WHERE id = %s", (world["conv"],))
    db.execute("SELECT owner_user_id, conversation_id, status FROM aria_actions WHERE id = %s", (c,))
    assert db.fetchone() == (world["a1"], None, "proposed")
    db.execute("SELECT created_by_user_id, conversation_id, title FROM tasks WHERE id = %s", (t,))
    assert db.fetchone() == (world["a1"], None, "a")
    assert visible(db, "aria_actions", c, "authenticated", world["a1"])
    assert not visible(db, "aria_actions", c, "authenticated", world["a2"])


def test_task_operation_key_unique(db, world):
    insert(db, "tasks", {"business_id": world["biz_a"], "title": "a", "operation_key": "op-t",
                         "conversation_id": world["conv"], "created_by_user_id": world["a1"]})
    refused(db, "tasks_operation_key_uq", "tasks", {"business_id": world["biz_a"], "title": "b",
                                                     "operation_key": "op-t"})
    insert(db, "tasks", {"business_id": world["biz_a"], "title": "c"})            # legacy NULLs, many allowed
    insert(db, "tasks", {"business_id": world["biz_a"], "title": "d"})


def test_message_turn_link_is_cleared_not_cascaded(db, world):
    t = turn(db, world, state="done")
    m = insert(db, "assistant_messages", {"conversation_id": world["conv"], "business_id": world["biz_a"],
                                          "user_id": world["a1"], "role": "user", "content": "x", "turn_id": t})
    db.execute("DELETE FROM assistant_turns WHERE id = %s", (t,))
    db.execute("SELECT turn_id FROM assistant_messages WHERE id = %s", (m,))
    assert db.fetchone()[0] is None

# --------------------------------------------------------------------------------- 3 · grants and RLS ---

@pytest.mark.parametrize("table", NEW_TABLES + ASSISTANT_TABLES)
@pytest.mark.parametrize("role", ["anon", "authenticated"])
def test_no_client_privilege(db, table, role):
    for privilege in PRIVILEGES:
        db.execute("SELECT has_table_privilege(%s, %s, %s)", (role, f"public.{table}", privilege))
        assert db.fetchone()[0] is False, f"{role} has {privilege} on {table}"


@pytest.mark.parametrize("table", NEW_TABLES + ASSISTANT_TABLES)
def test_rls_enabled(db, table):
    db.execute("SELECT relrowsecurity FROM pg_class WHERE oid = %s::regclass", (f"public.{table}",))
    assert db.fetchone()[0] is True


@pytest.mark.parametrize("table", NEW_TABLES)
def test_new_tables_have_no_policies(db, table):
    db.execute("SELECT to_regclass(%s)", (f"public.{table}",))
    assert db.fetchone()[0] is not None, f"{table} does not exist"
    db.execute("SELECT count(*) FROM pg_policies WHERE schemaname = 'public' AND tablename = %s", (table,))
    assert db.fetchone()[0] == 0


@pytest.mark.parametrize("table", NEW_TABLES)
def test_service_role_has_full_access(db, table):
    for privilege in ("SELECT", "INSERT", "UPDATE", "DELETE"):
        db.execute("SELECT has_table_privilege('service_role', %s, %s)", (f"public.{table}", privilege))
        assert db.fetchone()[0] is True


@pytest.mark.parametrize("table", ASSISTANT_TABLES)
def test_member_access_policy_is_replaced_by_owner_read(db, table):
    db.execute("SELECT policyname, cmd, roles::text, qual, with_check FROM pg_policies "
               "WHERE schemaname = 'public' AND tablename = %s", (table,))
    rows = db.fetchall()
    assert [r[0] for r in rows] == [f"{table}_owner_read"]
    name, cmd, roles, qual, with_check = rows[0]
    assert cmd == "SELECT" and roles == "{authenticated}" and with_check is None
    assert qual.replace(" ", "") == "(user_id=auth.uid())"


def test_assistant_tables_unreachable_by_the_owner_too(db, world):
    """The API is the only path: even the conversation's own user can't read it with the client."""
    for role in ("authenticated", "anon"):
        with acting_as(db, role, world["a1"] if role == "authenticated" else None):
            with savepoint(db):
                with pytest.raises(errors.InsufficientPrivilege):
                    db.execute("SELECT 1 FROM public.assistant_conversations LIMIT 1")
            with savepoint(db):
                with pytest.raises(errors.InsufficientPrivilege):
                    db.execute("INSERT INTO public.assistant_messages (conversation_id, business_id, user_id, role, "
                               "content) VALUES (%s, %s, %s, 'user', 'x')",
                               (world["conv"], world["biz_a"], world["a1"]))


@pytest.mark.parametrize("status", ["proposed", "executing", "done", "failed", "dismissed", "expired"])
def test_private_card_is_visible_only_to_its_owner(db, world, status):
    c = card(db, world, status=status)
    assert visible(db, "aria_actions", c, "authenticated", world["a1"])
    assert not visible(db, "aria_actions", c, "authenticated", world["a2"])       # same business
    assert not visible(db, "aria_actions", c, "authenticated", world["b1"])       # other business
    assert not visible(db, "aria_actions", c, "authenticated", world["admin"])    # platform admin


@pytest.mark.parametrize("status", ["proposed", "done"])
def test_legacy_card_behaviour_is_unchanged(db, world, status):
    c = card(db, world, private=False, status=status)
    assert visible(db, "aria_actions", c, "authenticated", world["a1"])
    assert visible(db, "aria_actions", c, "authenticated", world["a2"])
    assert visible(db, "aria_actions", c, "authenticated", world["admin"])
    assert not visible(db, "aria_actions", c, "authenticated", world["b1"])


def test_private_card_stays_private_after_its_conversation_is_tombstoned(db, world):
    c = card(db, world)
    db.execute("UPDATE assistant_conversations SET deleting_at = now(), deleted_at = now(), title = NULL, "
               "summary = NULL WHERE id = %s", (world["conv"],))
    assert visible(db, "aria_actions", c, "authenticated", world["a1"])
    assert not visible(db, "aria_actions", c, "authenticated", world["a2"])


def test_anon_sees_no_card(db, world):
    c = card(db, world, private=False)
    with acting_as(db, "anon"):
        with savepoint(db):
            with pytest.raises(errors.InsufficientPrivilege):
                db.execute("SELECT 1 FROM public.aria_actions WHERE id = %s", (c,))

# ----------------------------------------------------------------- 2b · keys, defaults, precision, FKs ---

@pytest.mark.parametrize("table", [t for t in NEW_TABLES if t != "messenger_daily_usage"])
def test_new_tables_uuid_primary_key_and_created_at_default(db, table):
    cols = columns(db, table)
    assert cols["id"][2] == "gen_random_uuid()"
    assert cols["created_at"][2] == "now()"
    db.execute("""SELECT a.attname FROM pg_index i JOIN pg_attribute a ON a.attrelid = i.indrelid
                  AND a.attnum = ANY(i.indkey) WHERE i.indrelid = %s::regclass AND i.indisprimary""",
               (f"public.{table}",))
    assert [r[0] for r in db.fetchall()] == ["id"]


def test_daily_usage_primary_key_is_business_and_day(db):
    db.execute("""SELECT array_agg(a.attname ORDER BY array_position(i.indkey, a.attnum)) FROM pg_index i
                  JOIN pg_attribute a ON a.attrelid = i.indrelid AND a.attnum = ANY(i.indkey)
                  WHERE i.indrelid = 'public.messenger_daily_usage'::regclass AND i.indisprimary""")
    assert db.fetchone()[0] == ["business_id", "uk_date"]


@pytest.mark.parametrize("table, column, default", [
    ("assistant_turns", "state", "'claimed'::text"), ("assistant_turns", "updated_at", "now()"),
    ("assistant_turns", "reserved_credits", "0"), ("assistant_turns", "reserved_pence", "0"),
    ("assistant_turn_rounds", "tool_calls", "'[]'::jsonb"), ("assistant_turn_charges", "state", "'pending'::text"),
    ("assistant_conversations", "summary_sources", "'[]'::jsonb"), ("assistant_messages", "payload", "'{}'::jsonb"),
    ("messenger_daily_usage", "updated_at", "now()"),
])
def test_column_defaults(db, table, column, default):
    assert columns(db, table)[column][2] == default


@pytest.mark.parametrize("table, column", [
    ("aria_actions", "owner_user_id"), ("aria_actions", "conversation_id"), ("aria_actions", "operation_key"),
    ("aria_actions", "created_via"), ("tasks", "created_by_user_id"), ("tasks", "conversation_id"),
    ("tasks", "operation_key"), ("tasks", "created_via"), ("assistant_messages", "turn_id"),
])
def test_provenance_columns_have_no_default(db, table, column):
    assert columns(db, table)[column][2] is None


@pytest.mark.parametrize("table, column, precision, scale", [
    ("assistant_turns", "reserved_pence", 10, 2), ("assistant_turns", "settled_pence", 10, 2),
    ("assistant_turn_charges", "worst_pence", 10, 4), ("assistant_turn_charges", "pence", 10, 4),
    ("messenger_daily_usage", "pence_reserved", 10, 2), ("messenger_daily_usage", "pence_used", 10, 2),
])
def test_numeric_precision(db, table, column, precision, scale):
    db.execute("""SELECT numeric_precision, numeric_scale FROM information_schema.columns
                  WHERE table_schema = 'public' AND table_name = %s AND column_name = %s""", (table, column))
    assert db.fetchone() == (precision, scale)


# (table, column) -> (referenced table, ON DELETE): a = NO ACTION, c = CASCADE, n = SET NULL
EXPECTED_FKS = {
    ("assistant_messages", "turn_id"): ("assistant_turns", "n"),
    ("assistant_turns", "business_id"): ("businesses", "c"),
    ("assistant_turns", "user_id"): ("users", "c"),
    ("assistant_turns", "conversation_id"): ("assistant_conversations", "a"),
    ("assistant_turn_rounds", "turn_id"): ("assistant_turns", "c"),
    ("assistant_turn_rounds", "business_id"): ("businesses", "c"),
    ("assistant_turn_charges", "turn_id"): ("assistant_turns", "c"),
    ("assistant_turn_charges", "business_id"): ("businesses", "c"),
    ("assistant_tool_calls", "turn_id"): ("assistant_turns", "c"),
    ("assistant_tool_calls", "business_id"): ("businesses", "c"),
    ("messenger_daily_usage", "business_id"): ("businesses", "c"),
    ("aria_actions", "conversation_id"): ("assistant_conversations", "n"),
    ("tasks", "conversation_id"): ("assistant_conversations", "n"),
}
FK_FREE = [("assistant_turns", "result_message_id"), ("assistant_tool_calls", "job_id"),
           ("assistant_conversations", "summary_through"), ("aria_actions", "owner_user_id"),
           ("aria_actions", "created_via"), ("tasks", "created_by_user_id"), ("tasks", "created_via")]


REF_SCHEMA = {"users": "auth"}


def fks(cur):
    """Every FK on the nine tables: (table, local columns) -> (ref schema, ref table, ref columns, ON DELETE)."""
    cur.execute("""SELECT c.relname,
                          (SELECT array_agg(a.attname ORDER BY x.ord) FROM unnest(k.conkey) WITH ORDINALITY x(n, ord)
                             JOIN pg_attribute a ON a.attrelid = k.conrelid AND a.attnum = x.n),
                          rn.nspname, r.relname,
                          (SELECT array_agg(a.attname ORDER BY x.ord) FROM unnest(k.confkey) WITH ORDINALITY x(n, ord)
                             JOIN pg_attribute a ON a.attrelid = k.confrelid AND a.attnum = x.n),
                          k.confdeltype
                     FROM pg_constraint k JOIN pg_class c ON c.oid = k.conrelid
                     JOIN pg_namespace n ON n.oid = c.relnamespace AND n.nspname = 'public'
                     JOIN pg_class r ON r.oid = k.confrelid JOIN pg_namespace rn ON rn.oid = r.relnamespace
                    WHERE k.contype = 'f'""")
    return {(t, tuple(cols)): (sch, ref, tuple(rcols), act) for t, cols, sch, ref, rcols, act in cur.fetchall()}


def test_foreign_keys_and_delete_actions(db):
    live = fks(db)
    for (table, column), (ref, act) in EXPECTED_FKS.items():
        want = (REF_SCHEMA.get(ref, "public"), ref, ("id",), act)
        assert live.get((table, (column,))) == want, f"{table}.{column}: {live.get((table, (column,)))} != {want}"
    for table, column in FK_FREE:
        assert not [k for k in live if k[0] == table and column in k[1]], f"{table}.{column} must have no FK"
    new = {k: v for k, v in live.items() if k[0] in NEW_TABLES}
    assert set(new) == {(t, (c,)) for t, c in EXPECTED_FKS if t in NEW_TABLES}, "unexpected FK on a new table"


# name -> exact index definition (pg_indexes.indexdef, whitespace-normalised)
EXPECTED_UNIQUE = {
    "assistant_turns_client_uq":
        "CREATE UNIQUE INDEX assistant_turns_client_uq ON public.assistant_turns USING btree (user_id, conversation_id, client_turn_id)",
    "assistant_turns_one_active_uq":
        "CREATE UNIQUE INDEX assistant_turns_one_active_uq ON public.assistant_turns USING btree (conversation_id) "
        "WHERE (state = ANY (ARRAY['claimed'::text, 'running'::text]))",
    "assistant_turn_rounds_attempt_uq":
        "CREATE UNIQUE INDEX assistant_turn_rounds_attempt_uq ON public.assistant_turn_rounds USING btree (turn_id, round, attempt)",
    "assistant_turn_charges_seq_uq":
        "CREATE UNIQUE INDEX assistant_turn_charges_seq_uq ON public.assistant_turn_charges USING btree (turn_id, seq)",
    "assistant_tool_calls_operation_key_key":
        "CREATE UNIQUE INDEX assistant_tool_calls_operation_key_key ON public.assistant_tool_calls USING btree (operation_key)",
    "assistant_tool_calls_sequence_uq":
        "CREATE UNIQUE INDEX assistant_tool_calls_sequence_uq ON public.assistant_tool_calls USING btree (turn_id, round, sequence)",
    "assistant_tool_calls_target_uq":
        "CREATE UNIQUE INDEX assistant_tool_calls_target_uq ON public.assistant_tool_calls USING btree (turn_id, target_key) "
        "WHERE ((state = 'committed'::text) AND (target_key IS NOT NULL))",
    "messenger_daily_usage_pkey":
        "CREATE UNIQUE INDEX messenger_daily_usage_pkey ON public.messenger_daily_usage USING btree (business_id, uk_date)",
    "aria_actions_operation_key_uq":
        "CREATE UNIQUE INDEX aria_actions_operation_key_uq ON public.aria_actions USING btree (operation_key) "
        "WHERE (operation_key IS NOT NULL)",
    "tasks_operation_key_uq":
        "CREATE UNIQUE INDEX tasks_operation_key_uq ON public.tasks USING btree (operation_key) "
        "WHERE (operation_key IS NOT NULL)",
}


@pytest.mark.parametrize("name", sorted(EXPECTED_UNIQUE))
def test_unique_index_is_exactly_as_specified(db, name):
    db.execute("SELECT indexdef FROM pg_indexes WHERE schemaname = 'public' AND indexname = %s", (name,))
    row = db.fetchone()
    assert row, f"{name} missing"
    assert " ".join(row[0].split()) == EXPECTED_UNIQUE[name]


def test_no_other_unique_indexes_on_new_tables(db):
    db.execute("""SELECT indexname FROM pg_indexes WHERE schemaname = 'public' AND tablename = ANY(%s)
                  AND indexdef LIKE 'CREATE UNIQUE%%'""", (list(NEW_TABLES),))
    names = {r[0] for r in db.fetchall()} - {f"{t}_pkey" for t in NEW_TABLES}
    assert names == {n for n in EXPECTED_UNIQUE if not n.startswith(("aria_", "tasks_"))} - {"messenger_daily_usage_pkey"}


def test_unique_scopes_allow_each_varied_component(db, world):
    """Positive controls: varying any one key component is allowed (the keys are not over-restrictive)."""
    t1, t2 = turn(db, world, state="done"), turn(db, world, state="done", client_turn_id="client-other-1")
    r = {"business_id": world["biz_a"], "provider": "p", "model": "m", "outcome": "completed"}
    insert(db, "assistant_turn_rounds", {**r, "turn_id": t1, "round": 1, "attempt": 1})
    insert(db, "assistant_turn_rounds", {**r, "turn_id": t2, "round": 1, "attempt": 1})     # other turn
    insert(db, "assistant_turn_rounds", {**r, "turn_id": t1, "round": 2, "attempt": 1})     # other round
    insert(db, "assistant_turn_rounds", {**r, "turn_id": t1, "round": 1, "attempt": 2})     # other attempt
    ch = {"business_id": world["biz_a"], "kind": "round", "provider": "p", "model": "m", "worst_pence": 1}
    insert(db, "assistant_turn_charges", {**ch, "turn_id": t1, "seq": 1})
    insert(db, "assistant_turn_charges", {**ch, "turn_id": t2, "seq": 1})                   # same seq, other turn
    insert(db, "assistant_tool_calls", tool_call(world, t1, round=1, sequence=1))
    insert(db, "assistant_tool_calls", tool_call(world, t2, round=1, sequence=1))           # other turn
    insert(db, "assistant_tool_calls", tool_call(world, t1, round=2, sequence=1))           # other round
    insert(db, "assistant_tool_calls", tool_call(world, t1, round=1, sequence=2))           # other sequence
    other_conv = insert(db, "assistant_conversations", {"user_id": world["a1"], "business_id": world["biz_a"]})
    turn(db, world, conversation_id=other_conv, client_turn_id="client-shared-1", state="done")
    turn(db, world, client_turn_id="client-shared-1", state="done")                         # other conversation
    turn(db, world, user_id=world["a2"], client_turn_id="client-shared-1", state="done",
         conversation_id=insert(db, "assistant_conversations", {"user_id": world["a2"], "business_id": world["biz_a"]}))
    db.execute("INSERT INTO messenger_daily_usage (business_id, uk_date) VALUES (%s, '2026-12-02'), "
               "(%s, '2026-12-03'), (%s, '2026-12-02')", (world["biz_a"], world["biz_a"], world["biz_b"]))


def test_deleting_a_populated_business_succeeds(db, world):
    """Every messenger row type for business A, including a task and a card linked to the conversation
    (tasks have no business FK in the baseline: their conversation link must clear, not block)."""
    t = turn(db, world, state="done")
    insert(db, "assistant_turn_rounds", {"turn_id": t, "business_id": world["biz_a"], "round": 1, "attempt": 1,
                                         "provider": "p", "model": "m", "outcome": "completed"})
    insert(db, "assistant_turn_charges", {"turn_id": t, "business_id": world["biz_a"], "kind": "round", "seq": 1,
                                          "provider": "p", "model": "m", "worst_pence": 1})
    insert(db, "assistant_tool_calls", tool_call(world, t))
    insert(db, "assistant_messages", {"conversation_id": world["conv"], "business_id": world["biz_a"],
                                      "user_id": world["a1"], "role": "user", "content": "x", "turn_id": t})
    c = card(db, world)
    task_id = insert(db, "tasks", {"business_id": world["biz_a"], "title": "t", "conversation_id": world["conv"],
                                   "created_by_user_id": world["a1"]})
    db.execute("INSERT INTO messenger_daily_usage (business_id, uk_date) VALUES (%s, '2026-12-02')",
               (world["biz_a"],))
    db.execute("DELETE FROM businesses WHERE id = %s", (world["biz_a"],))
    for table in NEW_TABLES + ("assistant_conversations", "assistant_messages", "aria_actions"):
        db.execute(sql.SQL("SELECT count(*) FROM public.{} WHERE business_id = %s").format(sql.Identifier(table)),
                   (world["biz_a"],))
        assert db.fetchone()[0] == 0, table
    db.execute("SELECT count(*) FROM aria_actions WHERE id = %s", (c,))
    assert db.fetchone()[0] == 0
    db.execute("SELECT conversation_id FROM tasks WHERE id = %s", (task_id,))
    assert db.fetchone()[0] is None                                  # baseline: tasks outlive (no business FK)


def test_deleting_a_user_succeeds_and_their_cards_stay_private(db, world):
    turn(db, world, state="done")
    c = card(db, world)
    db.execute("DELETE FROM auth.users WHERE id = %s", (world["a1"],))
    db.execute("SELECT owner_user_id, conversation_id FROM aria_actions WHERE id = %s", (c,))
    assert db.fetchone() == (world["a1"], None)                      # still private, link cleared
    assert not visible(db, "aria_actions", c, "authenticated", world["a2"])
    assert not visible(db, "aria_actions", c, "authenticated", world["admin"])
    db.execute("SELECT count(*) FROM assistant_turns WHERE user_id = %s", (world["a1"],))
    assert db.fetchone()[0] == 0


def test_valid_enum_values_are_accepted(db, world):
    for state in ("claimed", "running", "done", "failed", "cancelled", "unknown"):
        other = insert(db, "assistant_conversations", {"user_id": world["a1"], "business_id": world["biz_a"]})
        turn(db, world, conversation_id=other, state=state)
    t = turn(db, world, state="done")
    for i, outcome in enumerate(("completed", "failed", "cancelled"), start=1):
        insert(db, "assistant_turn_rounds", {"turn_id": t, "business_id": world["biz_a"], "round": 1,
                                             "attempt": i, "provider": "p", "model": "m", "outcome": outcome})
    for i, state in enumerate(("committed", "failed", "refused"), start=1):
        insert(db, "assistant_tool_calls", tool_call(world, t, sequence=i, state=state))
    insert(db, "assistant_tool_calls", {**tool_call(world, None, sequence=1), "job_id": str(uuid4())})
    turn(db, world, state="done", client_turn_id="x" * 8)            # boundary lengths
    turn(db, world, state="done", client_turn_id="y" * 64)
    turn(db, world, state="done", client_turn_id="z" * 10, settled_credits=0,
         settled_at="2026-12-02T10:00:00Z", reserved_credits=0, reserved_pence=0)


def no_column_privileges(cur, table, role):
    """Effective column privileges, not only explicit grants."""
    cur.execute("""SELECT bool_or(has_column_privilege(%s, %s::regclass, attname, p))
                     FROM pg_attribute, unnest(ARRAY['SELECT', 'INSERT', 'UPDATE', 'REFERENCES']) p
                    WHERE attrelid = %s::regclass AND attnum > 0 AND NOT attisdropped""",
                (role, f"public.{table}", f"public.{table}"))
    return cur.fetchone()[0] is False


@pytest.mark.parametrize("table", ASSISTANT_TABLES + NEW_TABLES)
@pytest.mark.parametrize("role", ["anon", "authenticated"])
def test_no_client_column_privileges(db, table, role):
    assert no_column_privileges(db, table, role)


def _part(snap, key, table):
    return [row for row in (snap[key] or []) if row[0] == table]


PROVENANCE = ("owner_user_id", "conversation_id", "operation_key", "created_via", "created_by_user_id")


def _existing(snap, key, table):
    """information_schema.column_privileges lists table-level grants once per column, so the new provenance
    columns appear there by inheritance; compare the pre-existing columns exactly and check the new ones apart."""
    rows = _part(snap, key, table)
    return [r for r in rows if r[1] not in PROVENANCE] if key == "column_grants" else rows


def no_explicit_column_grants(cur, table, cols):
    cur.execute("""SELECT attname FROM pg_attribute WHERE attrelid = %s::regclass AND attname = ANY(%s)
                   AND attacl IS NOT NULL""", (f"public.{table}", list(cols)))
    return cur.fetchall() == []


@pytest.mark.parametrize("key", ["policies", "table_grants", "column_grants", "rls"])
def test_tasks_security_is_unchanged(db, key):
    db.execute("SELECT snapshot FROM harness.pre047")
    before = db.fetchone()[0]
    assert _existing(snapshot(db), key, "tasks") == _part(before, key, "tasks")
    assert no_explicit_column_grants(db, "tasks", PROVENANCE)        # new columns: inherited table grants only


@pytest.mark.parametrize("key", ["table_grants", "column_grants", "rls"])
def test_aria_actions_grants_and_rls_unchanged(db, key):
    db.execute("SELECT snapshot FROM harness.pre047")
    before = db.fetchone()[0]
    assert _existing(snapshot(db), key, "aria_actions") == _part(before, key, "aria_actions")
    assert no_explicit_column_grants(db, "aria_actions", PROVENANCE)


def test_aria_actions_policy_full_definition(db):
    db.execute("SELECT permissive, cmd, roles::text, qual, with_check FROM pg_policies "
               "WHERE schemaname = 'public' AND tablename = 'aria_actions'")
    rows = db.fetchall()
    assert len(rows) == 1
    permissive, cmd, roles, qual, with_check = rows[0]
    assert (permissive, cmd, roles, with_check) == ("PERMISSIVE", "SELECT", "{authenticated}", None)
    assert qual.replace(" ", "").replace("(", "").replace(")", "") == (
        "is_business_memberauth.uid,business_idANDowner_user_idISNULLORowner_user_id=auth.uid"
        "ORis_platform_adminauth.uidANDowner_user_idISNULL")


def test_private_owner_who_is_no_longer_a_member_cannot_read(db, world):
    c = card(db, world)
    db.execute("DELETE FROM business_members WHERE user_id = %s AND business_id = %s", (world["a1"], world["biz_a"]))
    assert not visible(db, "aria_actions", c, "authenticated", world["a1"])


def test_private_card_without_conversation_is_owner_only(db, world):
    c = insert(db, "aria_actions", {"business_id": world["biz_a"], "action_type": "send_email", "payload": {},
                                    "expires_at": LATER, "owner_user_id": world["a1"]})
    assert visible(db, "aria_actions", c, "authenticated", world["a1"])
    assert not visible(db, "aria_actions", c, "authenticated", world["a2"])
    assert not visible(db, "aria_actions", c, "authenticated", world["admin"])


# ------------------------------------------------------------------------------------------ 4 · rollbacks ---

def top_level_statements(text_):
    """Split SQL into top-level statements, ignoring comments, quoted strings, quoted identifiers and
    dollar-quoted bodies (so a DO block's BEGIN … END is never mistaken for transaction control)."""
    out, buf, i, n = [], [], 0, len(text_)
    while i < n:
        ch = text_[i]
        if text_.startswith("--", i):
            j = text_.find("\n", i)
            buf.append(" ")                  # a comment separates tokens: START--x\nTRANSACTION is two words
            i = n if j < 0 else j + 1
            continue
        if text_.startswith("/*", i):
            depth, i = 1, i + 2
            while i < n and depth:
                if text_.startswith("/*", i):
                    depth, i = depth + 1, i + 2
                elif text_.startswith("*/", i):
                    depth, i = depth - 1, i + 2
                else:
                    i += 1
            buf.append(" ")
            continue
        if ch in ("'", '"'):
            escape = ch == "'" and i > 0 and text_[i - 1] in "eE" and (i < 2 or not (text_[i - 2].isalnum()
                                                                                   or text_[i - 2] == "_"))
            j = i + 1
            while j < n:
                if escape and text_[j] == "\\":
                    j += 2                           # E'...\'...': a backslash escapes the next character
                elif text_[j] == ch and text_[j + 1:j + 2] == ch:
                    j += 2
                elif text_[j] == ch:
                    break
                else:
                    j += 1
            buf.append(" ")
            i = j + 1
            continue
        m = re.match(r"\$([A-Za-z_][A-Za-z0-9_]*)?\$", text_[i:])
        if m:
            tag = m.group(0)
            j = text_.find(tag, i + len(tag))
            buf.append(" ")
            i = n if j < 0 else j + len(tag)
            continue
        if ch == ";":
            out.append("".join(buf).strip())
            buf = []
        else:
            buf.append(ch)
        i += 1
    if "".join(buf).strip():
        out.append("".join(buf).strip())
    return [st for st in out if st]


TX_WORDS = re.compile(r"^(BEGIN|START\s+TRANSACTION|COMMIT|END|ROLLBACK|ABORT|SAVEPOINT|RELEASE|PREPARE\s+TRANSACTION"
                      r"|SET\s+TRANSACTION|SET\s+SESSION\s+CHARACTERISTICS)\b", re.I)


def has_tx_control(text_):
    return any(TX_WORDS.match(st) for st in top_level_statements(text_))


def run_file(cur, path):
    """Top-level transaction control is forbidden; procedural BEGIN … END inside DO blocks is fine."""
    text_ = path.read_text()
    assert not has_tx_control(text_), f"{path.name} must not control the transaction"
    cur.execute(text_)


@pytest.mark.parametrize("text_", [
    "DO $$\nBEGIN\n  RAISE NOTICE 'x';\nEND\n$$;\nSELECT 1;",
    "DO $body$ BEGIN PERFORM 1; END; $body$ LANGUAGE plpgsql;",
    "SELECT 'BEGIN; COMMIT;';",
    "-- COMMIT;\nSELECT 1;",
    "/* BEGIN; */ SELECT 1;",
    'CREATE TABLE "commit" (id int);',
    "SELECT E'a\\'; COMMIT;';",
    "SELECT 'a\\'; SELECT 1;",
])
def test_tx_guard_allows(text_):
    assert not has_tx_control(text_)


@pytest.mark.parametrize("text_", [
    "BEGIN;\nSELECT 1;", "SELECT 1; COMMIT;", "select 1;\ncommit", "COMMIT AND CHAIN;", "START TRANSACTION;",
    "END;", "ROLLBACK;", "SAVEPOINT a;", "PREPARE TRANSACTION 'x';", "SET TRANSACTION ISOLATION LEVEL SERIALIZABLE;",
    "DO $$ BEGIN NULL; END $$; COMMIT;",
    "SELECT E'it\\'s'; COMMIT;",
    "START-- comment\nTRANSACTION;",
])
def test_tx_guard_refuses(text_):
    assert has_tx_control(text_)


def populate(cur, w):
    """One of every messenger row type, plus legacy rows, for retention checks."""
    cur.execute("UPDATE businesses SET feature_flags = coalesce(feature_flags, '{}'::jsonb) || "
                "'{\"messenger\": true}'::jsonb WHERE id IN (%s, %s)", (w["biz_a"], w["biz_b"]))
    ids = {"cards": {s_: card(cur, w, status=s_) for s_ in ("proposed", "executing", "done", "failed",
                                                           "dismissed", "expired")}}
    ids["card_no_conv"] = insert(cur, "aria_actions", {"business_id": w["biz_a"], "action_type": "send_email",
                                                       "payload": {"to": "c@example.invalid"}, "expires_at": LATER,
                                                       "owner_user_id": w["a1"]})
    ids["legacy_card"] = card(cur, w, private=False)
    t = turn(cur, w, state="done")
    ids["turn"] = t
    cur.execute("UPDATE assistant_turns SET authorisation = '{\"operations\": []}', settled_credits = 1, "
                "settled_pence = 0.42, settled_at = now() WHERE id = %s", (t,))
    insert(cur, "assistant_turn_rounds", {"turn_id": t, "business_id": w["biz_a"], "round": 1, "attempt": 1,
                                          "provider": "p", "model": "m", "content": "hi", "outcome": "completed",
                                          "tool_calls": [{"provider_call_id": "c1", "tool": "create_task",
                                                          "arguments": {"title": "x"}}]})
    insert(cur, "assistant_turn_charges", {"turn_id": t, "business_id": w["biz_a"], "kind": "round", "seq": 1,
                                           "provider": "p", "model": "m", "worst_pence": 2, "pence": 0.42,
                                           "state": "completed", "input_tokens": 10, "output_tokens": 5,
                                           "estimated": False})
    insert(cur, "assistant_tool_calls", tool_call(w, t, target_key="create_task:x", result={"task_id": "t"}))
    insert(cur, "assistant_messages", {"conversation_id": w["conv"], "business_id": w["biz_a"], "user_id": w["a1"],
                                       "role": "assistant", "content": "done", "kind": "task", "turn_id": t,
                                       "payload": {"task_id": "t", "sources": []}})
    ids["task"] = insert(cur, "tasks", {"business_id": w["biz_a"], "title": "x", "conversation_id": w["conv"],
                                        "created_by_user_id": w["a1"], "operation_key": "op-x", "created_via": t})
    ids["legacy_task"] = insert(cur, "tasks", {"business_id": w["biz_a"], "title": "legacy"})
    cur.execute("INSERT INTO messenger_daily_usage (business_id, uk_date, credits_used, pence_used) "
                "VALUES (%s, '2026-12-02', 1, 0.42)", (w["biz_a"],))
    ids["tomb"] = insert(cur, "assistant_conversations", {"user_id": w["a1"], "business_id": w["biz_a"],
                                                          "origin": "messenger", "deleted_at": "2026-12-01T00:00:00Z"})
    ids["tomb_card"] = insert(cur, "aria_actions", {"business_id": w["biz_a"], "action_type": "send_email",
                                                    "payload": {"to": "c@example.invalid"}, "expires_at": LATER,
                                                    "conversation_id": ids["tomb"], "owner_user_id": w["a1"]})
    return ids


def clear_messenger_rows(cur):
    """Inside the test's transaction only: make the database eligible for R1."""
    cur.execute("DELETE FROM aria_actions WHERE owner_user_id IS NOT NULL")
    cur.execute("DELETE FROM assistant_turns")
    cur.execute("UPDATE tasks SET created_by_user_id = NULL WHERE created_by_user_id IS NOT NULL")
    cur.execute("UPDATE assistant_conversations SET origin = 'legacy', deleting_at = NULL, deleted_at = NULL")


def snapshot(cur):
    cur.execute(SNAPSHOT_SQL)
    return cur.fetchone()[0]





@pytest.mark.parametrize("seed", ["private_card", "private_card_without_conversation", "task", "turn",
                                  "messenger_conversation", "deleting_conversation", "deleted_conversation"])
def test_r1_refuses_on_each_blocker_alone(db, world, seed):
    """Each blocker on its own, starting from an otherwise R1-eligible database."""
    clear_messenger_rows(db)
    legacy = world["conv"]                                  # now origin 'legacy', no deletion marks
    if seed == "private_card":
        insert(db, "aria_actions", {"business_id": world["biz_a"], "action_type": "send_email", "payload": {},
                                    "expires_at": LATER, "conversation_id": legacy, "owner_user_id": world["a1"]})
    elif seed == "private_card_without_conversation":
        insert(db, "aria_actions", {"business_id": world["biz_a"], "action_type": "send_email", "payload": {},
                                    "expires_at": LATER, "owner_user_id": world["a1"]})
    elif seed == "task":
        insert(db, "tasks", {"business_id": world["biz_a"], "title": "t", "created_by_user_id": world["a1"]})
    elif seed == "turn":
        turn(db, world, conversation_id=legacy, state="done")
    elif seed == "messenger_conversation":
        db.execute("UPDATE assistant_conversations SET origin = 'messenger' WHERE id = %s", (legacy,))
    elif seed == "deleting_conversation":
        db.execute("UPDATE assistant_conversations SET deleting_at = now() WHERE id = %s", (legacy,))
    else:
        db.execute("UPDATE assistant_conversations SET deleted_at = now() WHERE id = %s", (legacy,))
    with savepoint(db):
        with pytest.raises(psycopg2.errors.RaiseException) as exc:
            run_file(db, R1)
        assert "047 R1: messenger data exists" in str(exc.value)


def test_r1_runs_when_no_blocker_exists(db, world):
    clear_messenger_rows(db)
    run_file(db, R1)


def test_r1_restores_the_pre_047_state_exactly(db):
    """Compared with harness.pre047, the catalog saved by scripts/rls-local.sh just before 047 was applied:
    columns, defaults, constraints, indexes, policies (roles, command, USING, WITH CHECK), table and column
    grants, RLS flags and the absence of the new tables."""
    db.execute("SELECT snapshot FROM harness.pre047")
    before = db.fetchone()[0]
    db.execute("SELECT count(*) FROM aria_actions WHERE owner_user_id IS NOT NULL")
    assert db.fetchone()[0] == 0, "the harness must start with no private cards"
    run_file(db, R1)
    assert snapshot(db) == before
    db.execute("SELECT qual FROM pg_policies WHERE tablename = 'aria_actions' AND policyname = 'aria_actions_member_read'")
    assert db.fetchone()[0].replace(" ", "") == POLICY_035.replace(" ", "")


def all_rows(cur):
    out = {}
    for table in ASSISTANT_TABLES + NEW_TABLES + ("aria_actions", "tasks"):
        key = "business_id, uk_date" if table == "messenger_daily_usage" else "id"
        cur.execute(sql.SQL("SELECT coalesce(jsonb_agg(to_jsonb(t) ORDER BY {}), '[]') FROM public.{} t").format(
            sql.SQL(key), sql.Identifier(table)))
        out[table] = cur.fetchone()[0]
    return out


def test_forward_is_a_no_op_when_reapplied_to_populated_data(db, world):
    populate(db, world)
    meta, rows = snapshot(db), all_rows(db)
    run_file(db, FORWARD)
    assert snapshot(db) == meta
    assert all_rows(db) == rows


def test_r1_then_forward_round_trip_preserves_legacy_data_and_backfills(db, world):
    """Legacy rows written in the pre-047 state survive 047 unchanged, take the column defaults, and
    last_message_at is backfilled from the newest message; R1 then returns them to their exact pre-047 text."""
    clear_messenger_rows(db)
    run_file(db, R1)
    pre = snapshot(db)
    conv = insert(db, "assistant_conversations", {"user_id": world["a1"], "business_id": world["biz_a"]})
    empty = insert(db, "assistant_conversations", {"user_id": world["a1"], "business_id": world["biz_a"]})
    for ts in ("2026-11-01T09:00:00Z", "2026-11-03T09:00:00Z", "2026-11-02T09:00:00Z"):
        insert(db, "assistant_messages", {"conversation_id": conv, "business_id": world["biz_a"],
                                          "user_id": world["a1"], "role": "user", "content": ts, "created_at": ts})
    legacy_card = insert(db, "aria_actions", {"business_id": world["biz_a"], "action_type": "send_email",
                                              "payload": {"to": "c@example.invalid"}, "expires_at": LATER})
    legacy_task = insert(db, "tasks", {"business_id": world["biz_a"], "title": "legacy"})

    def rows():
        out = {}
        for table, key in (("assistant_conversations", conv), ("assistant_conversations", empty),
                           ("aria_actions", legacy_card), ("tasks", legacy_task)):
            db.execute(sql.SQL("SELECT to_jsonb(t) FROM public.{} t WHERE id = %s").format(sql.Identifier(table)),
                       (key,))
            out[(table, key)] = db.fetchone()[0]
        db.execute("SELECT jsonb_agg(to_jsonb(m) ORDER BY m.created_at) FROM assistant_messages m "
                   "WHERE conversation_id = %s", (conv,))
        out["messages"] = db.fetchone()[0]
        return out

    legacy = rows()
    run_file(db, FORWARD)
    migrated = rows()
    for k, old in legacy.items():
        if k == "messages":
            for o, n in zip(old, migrated[k]):
                assert {c: n[c] for c in o} == o
                assert (n["kind"], n["payload"], n["turn_id"]) == ("text", {}, None)
            continue
        new = migrated[k]
        assert {c: new[c] for c in old} == old, k                       # every original column unchanged
    c_new = migrated[("assistant_conversations", conv)]
    assert c_new["last_message_at"].startswith("2026-11-03")
    assert (c_new["pinned"], c_new["kind"], c_new["origin"], c_new["summary_sources"]) == (False, "chat", "legacy", [])
    assert migrated[("assistant_conversations", empty)]["last_message_at"] is None
    card_new = migrated[("aria_actions", legacy_card)]
    assert all(card_new[c] is None for c in ("owner_user_id", "conversation_id", "operation_key", "created_via"))
    task_new = migrated[("tasks", legacy_task)]
    assert all(task_new[c] is None for c in ("created_by_user_id", "conversation_id", "operation_key", "created_via"))
    run_file(db, R1)
    assert snapshot(db) == pre
    assert rows() == legacy


@pytest.mark.parametrize("drift", [
    "REVOKE SELECT ON public.assistant_messages FROM anon",
    "DROP POLICY assistant_conversations_member_access ON public.assistant_conversations",
    "ALTER TABLE public.tasks DISABLE ROW LEVEL SECURITY",
    "DROP POLICY aria_actions_member_read ON public.aria_actions",
    "GRANT INSERT ON public.aria_actions TO authenticated",
])
def test_pre_check_refuses_drift(db, drift):
    clear_messenger_rows(db)
    run_file(db, R1)
    db.execute(drift)
    with savepoint(db):
        with pytest.raises(psycopg2.errors.RaiseException) as exc:
            run_file(db, FORWARD)
        assert "047 PRE: drift on" in str(exc.value)


def test_r2_never_reexposes_private_cards(db, world):
    """Populated rehearsal (messenger enabled, every row type). R2 may change only: proposed private cards →
    expired (with updated_at), and the messenger flag → off. Every other row is kept exactly, and no client
    path remains. (API privacy after R2 is checked in the runbook rehearsal, not here.)"""
    ids = populate(db, world)
    before = all_rows(db)
    run_file(db, R2)
    after = all_rows(db)
    open_private = {ids["cards"]["proposed"], ids["card_no_conv"], ids["tomb_card"]}
    for table in before:
        if table != "aria_actions":
            assert after[table] == before[table], f"R2 changed {table}"
            continue
        b, a = {r["id"]: r for r in before[table]}, {r["id"]: r for r in after[table]}
        assert set(a) == set(b), "R2 must not delete cards"
        for cid, row in b.items():
            if cid in open_private:
                assert a[cid]["status"] == "expired"
                assert {k: v for k, v in a[cid].items() if k not in ("status", "updated_at")} == \
                    {k: v for k, v in row.items() if k not in ("status", "updated_at")}
            else:
                assert a[cid] == row, f"R2 changed card {cid}"
    assert after["aria_actions"] and ids["legacy_card"] in {r["id"] for r in after["aria_actions"]}
    private = list(ids["cards"].values()) + [ids["card_no_conv"], ids["tomb_card"]]
    for cid in private:
        assert visible(db, "aria_actions", cid, "authenticated", world["a1"])
        assert not visible(db, "aria_actions", cid, "authenticated", world["a2"])
        assert not visible(db, "aria_actions", cid, "authenticated", world["admin"])
    assert visible(db, "aria_actions", ids["legacy_card"], "authenticated", world["a2"])
    for table in ASSISTANT_TABLES + NEW_TABLES:
        for role in ("anon", "authenticated"):
            for privilege in PRIVILEGES:
                db.execute("SELECT has_table_privilege(%s, %s, %s)", (role, f"public.{table}", privilege))
                assert db.fetchone()[0] is False, (table, role, privilege)
            assert no_column_privileges(db, table, role)
    db.execute("SELECT count(*) FROM businesses WHERE coalesce((feature_flags->>'messenger')::boolean, false)")
    assert db.fetchone()[0] == 0                               # switched off everywhere


# --------------------------------------------------- 5 · the runbook's own SQL, and Codex code review 1 ---

ROOT = Path(__file__).resolve().parents[2]
RUNBOOK = ROOT / "audits" / "047-PROD-RUNBOOK.md"
REHEARSAL = ROOT / "audits" / "047-staging-r2-rehearsal.sql"
FINGERPRINT = (Path(__file__).resolve().parent / "sql" / "fingerprint_047.sql").read_text().rstrip("\n")


def runbook_block(heading):
    text_ = RUNBOOK.read_text()
    start = text_.index(heading)
    a = text_.index("```sql\n", start) + len("```sql\n")
    return text_[a:text_.index("\n```", a)]


def indented(text_, n):
    return "\n".join((" " * n + line) if line else line for line in text_.splitlines())


def test_one_fingerprint_everywhere():
    """The migration's PRE check, STEP 0 and VERIFY all use the same canonical fingerprint query."""
    assert indented(FINGERPRINT, 4) in FORWARD.read_text()
    for heading in ("## STEP 0 — Read-only check", "## STEP 2 — VERIFY"):
        assert indented(FINGERPRINT, 2) in runbook_block(heading), heading


def step0(cur):
    cur.execute(runbook_block("## STEP 0 — Read-only check"))
    return {item: state for item, state, _fp, _version in cur.fetchall()}


def test_runbook_step0_and_verify_on_the_applied_database(db):
    assert set(step0(db).values()) == {"already applied"} and len(step0(db)) == 5
    db.execute(runbook_block("## STEP 2 — VERIFY"))
    row = dict(zip([d[0] for d in db.description], db.fetchone()))
    assert row["all_ok"] is True, row


def test_runbook_step0_and_snapshot_after_r1(db, world):
    clear_messenger_rows(db)
    run_file(db, R1)
    assert set(step0(db).values()) == {"ready"}
    db.execute(runbook_block("## STEP 0b — Read-only before-snapshot"))
    snapshot_md5 = db.fetchone()[0]
    db.execute("SELECT md5(snapshot::text) FROM harness.pre047")
    assert snapshot_md5 == db.fetchone()[0]


def acls(cur):
    cur.execute("SELECT relname, relacl::text FROM pg_class WHERE oid IN "
                "('public.assistant_conversations'::regclass, 'public.assistant_messages'::regclass) ORDER BY 1")
    return cur.fetchall()


@pytest.mark.parametrize("baseline", ["as_replayed", "anon_without_maintain", "no_client_maintain"])
def test_r1_restores_privileges_exactly_including_maintain(db, world, baseline):
    """information_schema hides MAINTAIN (PostgreSQL 17): 047 records its holders and R1 restores exactly them."""
    db.execute("SELECT current_setting('server_version_num')::int >= 170000")
    if not db.fetchone()[0]:
        pytest.skip("MAINTAIN exists from PostgreSQL 17")
    clear_messenger_rows(db)
    run_file(db, R1)
    if baseline == "anon_without_maintain":
        db.execute("REVOKE MAINTAIN ON public.assistant_messages FROM anon")
    elif baseline == "no_client_maintain":
        db.execute("REVOKE MAINTAIN ON public.assistant_conversations, public.assistant_messages FROM anon, authenticated")
    before = acls(db)
    run_file(db, FORWARD)
    run_file(db, R1)
    assert acls(db) == before


@pytest.mark.parametrize("drift", [
    "ALTER TABLE public.assistant_turns DISABLE ROW LEVEL SECURITY",
    "GRANT SELECT ON public.assistant_turns TO authenticated",
    "GRANT SELECT ON public.assistant_turn_rounds TO PUBLIC",
    "DROP INDEX public.assistant_tool_calls_target_uq",
    "ALTER TABLE public.assistant_turn_charges ALTER COLUMN state SET DEFAULT 'completed'",
    "ALTER TABLE public.aria_actions DROP CONSTRAINT aria_actions_owner_chk",
    "DROP TABLE public.messenger_daily_usage",
    "GRANT SELECT ON public.assistant_messages TO PUBLIC",
    "GRANT MAINTAIN ON public.assistant_turns TO anon",
    "CREATE POLICY extra ON public.assistant_turns FOR SELECT TO authenticated USING (true)",
])
def test_pre_check_refuses_post_047_drift(db, drift):
    """'Already applied' means exactly the post-047 state, not merely that the tables exist."""
    if "MAINTAIN" in drift:
        db.execute("SELECT current_setting('server_version_num')::int >= 170000")
        if not db.fetchone()[0]:
            pytest.skip("MAINTAIN exists from PostgreSQL 17")
    db.execute(drift)
    with savepoint(db):
        with pytest.raises(psycopg2.errors.RaiseException) as exc:
            run_file(db, FORWARD)
        assert "047 PRE: drift on" in str(exc.value)


def test_pre_check_refuses_a_public_grant_before_047(db):
    clear_messenger_rows(db)
    run_file(db, R1)
    db.execute("GRANT SELECT ON public.aria_actions TO PUBLIC")
    with savepoint(db):
        with pytest.raises(psycopg2.errors.RaiseException) as exc:
            run_file(db, FORWARD)
        assert "047 PRE: drift on aria_actions" in str(exc.value)


@pytest.mark.parametrize("seed", ["daily_usage", "job_tool_call", "conversation_title", "message_payload",
                                  "card_operation_key", "task_conversation"])
def test_r1_refuses_any_surviving_messenger_data(db, world, seed):
    """No turn is not enough: every table R1 drops must be empty and every column it drops at its default."""
    clear_messenger_rows(db)
    if seed == "daily_usage":
        db.execute("INSERT INTO messenger_daily_usage (business_id, uk_date) VALUES (%s, '2026-12-02')",
                   (world["biz_a"],))
    elif seed == "job_tool_call":
        insert(db, "assistant_tool_calls", {**tool_call(world, None), "job_id": str(uuid4())})
    elif seed == "conversation_title":
        db.execute("UPDATE assistant_conversations SET title = 'x' WHERE id = %s", (world["conv"],))
    elif seed == "message_payload":
        insert(db, "assistant_messages", {"conversation_id": world["conv"], "business_id": world["biz_a"],
                                          "user_id": world["a1"], "role": "user", "content": "x", "payload": {"a": 1}})
    elif seed == "card_operation_key":
        insert(db, "aria_actions", {"business_id": world["biz_a"], "action_type": "send_email", "payload": {},
                                    "expires_at": LATER, "operation_key": "op-r1"})
    else:
        insert(db, "tasks", {"business_id": world["biz_a"], "title": "t", "conversation_id": world["conv"]})
    with savepoint(db):
        with pytest.raises(psycopg2.errors.RaiseException) as exc:
            run_file(db, R1)
        assert "047 R1: messenger data exists" in str(exc.value)


def test_r2_rehearsal_script_runs_r2_verbatim_and_reports_ok(db):
    script = REHEARSAL.read_text()
    assert R2.read_text() in script
    assert not has_tx_control(script)
    with savepoint(db):
        with pytest.raises(psycopg2.errors.RaiseException) as exc:
            db.execute(script)
        assert "047 R2 REHEARSAL OK:" in str(exc.value), str(exc.value)


# ------------------------------------------------------------------------------- Codex code review 2 ---

def pg17(cur):
    cur.execute("SELECT current_setting('server_version_num')::int >= 170000")
    return cur.fetchone()[0]


def test_backend_grants_on_existing_tables_are_part_of_the_post_state(db):
    db.execute("REVOKE DELETE ON public.aria_actions FROM service_role")
    db.execute(runbook_block("## STEP 2 — VERIFY"))
    row = dict(zip([d[0] for d in db.description], db.fetchone()))
    assert row["all_ok"] is False and row["tables_as_expected"] == 4
    with savepoint(db):
        with pytest.raises(psycopg2.errors.RaiseException) as exc:
            run_file(db, FORWARD)
        assert "047 PRE: drift on aria_actions" in str(exc.value)


@pytest.mark.parametrize("baseline, table", [
    ("GRANT MAINTAIN ON public.assistant_messages TO PUBLIC", "assistant_messages"),
    ("GRANT SELECT ON public.assistant_conversations TO anon WITH GRANT OPTION", "assistant_conversations"),
    ("GRANT MAINTAIN ON public.assistant_messages TO authenticated WITH GRANT OPTION", "assistant_messages"),
    ("REVOKE INSERT ON public.tasks FROM service_role", "tasks"),
])
def test_pre_check_refuses_baselines_r1_could_not_restore(db, world, baseline, table):
    """PUBLIC MAINTAIN, grant options and changed backend grants are refused before 047 changes anything."""
    if "MAINTAIN" in baseline and not pg17(db):
        pytest.skip("MAINTAIN exists from PostgreSQL 17")
    clear_messenger_rows(db)
    run_file(db, R1)
    db.execute(baseline)
    with savepoint(db):
        with pytest.raises(psycopg2.errors.RaiseException) as exc:
            run_file(db, FORWARD)
        assert f"047 PRE: drift on {table}" in str(exc.value)


# ---------------------------------------------- staging's missing keys (Mike's staging run, 10 Dec 2026) ---

STAGING_KEYS = MIGRATIONS / "047_staging_add_missing_keys.sql"


@pytest.mark.parametrize("table", ["assistant_conversations", "businesses"])
def test_pre_check_names_a_missing_primary_key_and_changes_nothing(db, table):
    """Staging's assistant_conversations had no primary key, so 047 failed half way into its DO block with a
    raw 'no unique constraint matching given keys'. The PRE check now refuses first, by name."""
    clear_messenger_rows(db)
    run_file(db, R1)
    pre = snapshot(db)
    with savepoint(db):
        db.execute(sql.SQL("ALTER TABLE public.{} DROP CONSTRAINT {} CASCADE").format(
            sql.Identifier(table), sql.Identifier(table + "_pkey")))
        with pytest.raises(psycopg2.errors.RaiseException) as exc:
            run_file(db, FORWARD)
        assert f"047 PRE: {table} has no primary key on id" in str(exc.value)
    assert snapshot(db) == pre


def test_the_staging_key_fix_restores_the_key_and_047_then_applies(db):
    clear_messenger_rows(db)
    run_file(db, R1)
    db.execute("ALTER TABLE public.assistant_conversations DROP CONSTRAINT assistant_conversations_pkey CASCADE")
    run_file(db, STAGING_KEYS)
    db.execute("SELECT pg_get_constraintdef(oid) FROM pg_constraint WHERE conname = 'assistant_conversations_pkey'")
    assert db.fetchone()[0] == "PRIMARY KEY (id)"
    run_file(db, FORWARD)
    assert set(step0(db).values()) == {"already applied"}


def test_the_staging_key_fix_does_nothing_where_the_keys_exist(db):
    def keys():
        db.execute("SELECT conrelid::regclass::text, conname FROM pg_constraint WHERE contype = 'p' "
                   "AND conrelid::regclass::text IN ('businesses', 'assistant_conversations', "
                   "'assistant_messages', 'aria_actions', 'tasks') ORDER BY 1")
        return db.fetchall()
    before = keys()
    run_file(db, STAGING_KEYS)
    assert keys() == before and len(before) == 5


def test_the_staging_key_fix_refuses_repeated_ids(db, world):
    clear_messenger_rows(db)
    run_file(db, R1)
    db.execute("ALTER TABLE public.assistant_conversations DROP CONSTRAINT assistant_conversations_pkey CASCADE")
    db.execute("INSERT INTO assistant_conversations SELECT * FROM assistant_conversations LIMIT 1")
    with savepoint(db):
        with pytest.raises(psycopg2.errors.RaiseException) as exc:
            run_file(db, STAGING_KEYS)
        assert "repeated ids" in str(exc.value)
