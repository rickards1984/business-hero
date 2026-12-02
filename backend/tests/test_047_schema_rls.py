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


def test_card_conversation_cannot_be_deleted_while_referenced(db, world):
    card(db, world)
    with savepoint(db):
        with pytest.raises(errors.ForeignKeyViolation):
            db.execute("DELETE FROM assistant_conversations WHERE id = %s", (world["conv"],))


def test_task_operation_key_unique_and_conversation_restricted(db, world):
    insert(db, "tasks", {"business_id": world["biz_a"], "title": "a", "operation_key": "op-t",
                         "conversation_id": world["conv"], "created_by_user_id": world["a1"]})
    refused(db, "tasks_operation_key_uq", "tasks", {"business_id": world["biz_a"], "title": "b",
                                                     "operation_key": "op-t"})
    insert(db, "tasks", {"business_id": world["biz_a"], "title": "c"})            # legacy NULLs, many allowed
    insert(db, "tasks", {"business_id": world["biz_a"], "title": "d"})
    with savepoint(db):
        with pytest.raises(errors.ForeignKeyViolation):
            db.execute("DELETE FROM assistant_conversations WHERE id = %s", (world["conv"],))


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


def fks(cur):
    cur.execute("""SELECT c.relname, a.attname, r.relname, k.confdeltype FROM pg_constraint k
                   JOIN pg_class c ON c.oid = k.conrelid JOIN pg_namespace n ON n.oid = c.relnamespace
                   JOIN pg_class r ON r.oid = k.confrelid
                   JOIN pg_attribute a ON a.attrelid = k.conrelid AND a.attnum = k.conkey[1]
                   WHERE k.contype = 'f' AND n.nspname = 'public' AND array_length(k.conkey, 1) = 1""")
    return {(t, col): (ref, act) for t, col, ref, act in cur.fetchall()}


def test_foreign_keys_and_delete_actions(db):
    live = fks(db)
    for key, want in EXPECTED_FKS.items():
        assert live.get(key) == want, f"{key}: {live.get(key)} != {want}"
    for key in FK_FREE:
        assert key not in live, f"{key} must have no FK"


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


@pytest.mark.parametrize("table", ASSISTANT_TABLES)
def test_no_client_column_privileges(db, table):
    db.execute("""SELECT count(*) FROM information_schema.column_privileges WHERE table_schema = 'public'
                  AND table_name = %s AND grantee IN ('anon', 'authenticated')""", (table,))
    assert db.fetchone()[0] == 0


def _part(snap, key, table):
    return [row for row in (snap[key] or []) if row[0] == table]


@pytest.mark.parametrize("key", ["policies", "table_grants", "column_grants", "rls"])
def test_tasks_security_is_unchanged(db, key):
    db.execute("SELECT snapshot FROM harness.pre047")
    before = db.fetchone()[0]
    assert _part(snapshot(db), key, "tasks") == _part(before, key, "tasks")


@pytest.mark.parametrize("key", ["table_grants", "column_grants", "rls"])
def test_aria_actions_grants_and_rls_unchanged(db, key):
    db.execute("SELECT snapshot FROM harness.pre047")
    before = db.fetchone()[0]
    assert _part(snapshot(db), key, "aria_actions") == _part(before, key, "aria_actions")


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

TX_CONTROL = re.compile(r"^\s*(BEGIN|START\s+TRANSACTION|COMMIT|ROLLBACK|END)\s*(TRANSACTION|WORK)?\s*;",
                        re.I | re.M)


def run_file(cur, path):
    """Top-level transaction control is forbidden; procedural BEGIN … END inside DO blocks is fine."""
    text_ = path.read_text()
    assert not TX_CONTROL.search(text_), f"{path.name} must not control the transaction"
    cur.execute(text_)


def clear_messenger_rows(cur):
    """Inside the test's transaction only: make the database eligible for R1."""
    cur.execute("DELETE FROM aria_actions WHERE owner_user_id IS NOT NULL")
    cur.execute("DELETE FROM assistant_turns")
    cur.execute("UPDATE tasks SET created_by_user_id = NULL WHERE created_by_user_id IS NOT NULL")
    cur.execute("UPDATE assistant_conversations SET origin = 'legacy', deleting_at = NULL, deleted_at = NULL")


def snapshot(cur):
    cur.execute(SNAPSHOT_SQL)
    return cur.fetchone()[0]


def test_tx_control_guard_allows_do_blocks():
    assert not TX_CONTROL.search("DO $$\nBEGIN\n  RAISE NOTICE 'x';\nEND\n$$;")
    assert TX_CONTROL.search("BEGIN;\nSELECT 1;") and TX_CONTROL.search("select 1;\ncommit;")


def test_r1_refuses_when_messenger_data_exists(db, world):
    card(db, world)
    with savepoint(db):
        with pytest.raises(psycopg2.errors.RaiseException) as exc:
            run_file(db, R1)
        assert "047 R1: messenger data exists" in str(exc.value)


@pytest.mark.parametrize("seed", ["task", "turn", "private_card_without_conversation", "messenger_conversation"])
def test_r1_refuses_on_any_messenger_row(db, world, seed):
    if seed == "task":
        insert(db, "tasks", {"business_id": world["biz_a"], "title": "t", "created_by_user_id": world["a1"]})
    elif seed == "turn":
        turn(db, world, state="done")
    elif seed == "messenger_conversation":
        pass                                         # the world fixture's conversation has origin 'messenger'
    else:
        insert(db, "aria_actions", {"business_id": world["biz_a"], "action_type": "send_email", "payload": {},
                                    "expires_at": LATER, "owner_user_id": world["a1"]})
    with savepoint(db):
        with pytest.raises(psycopg2.errors.RaiseException) as exc:
            run_file(db, R1)
        assert "047 R1: messenger data exists" in str(exc.value)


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


def test_forward_is_a_no_op_when_reapplied(db):
    after = snapshot(db)
    run_file(db, FORWARD)
    assert snapshot(db) == after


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
    """Populated rehearsal: messenger enabled, every card state, tasks, turns, a tombstoned conversation.
    R2 switches the messenger off, expires open private cards, keeps every row and its ownership, and leaves
    no client path. (API privacy after R2 is verified separately in the runbook rehearsal, not here.)"""
    db.execute("UPDATE businesses SET feature_flags = coalesce(feature_flags, '{}'::jsonb) || "
               "'{\"messenger\": true}'::jsonb WHERE id IN (%s, %s)", (world["biz_a"], world["biz_b"]))
    states = ("proposed", "executing", "done", "failed", "dismissed", "expired")
    cards = {s_: card(db, world, status=s_) for s_ in states}
    task_id = insert(db, "tasks", {"business_id": world["biz_a"], "title": "t", "created_by_user_id": world["a1"],
                                   "conversation_id": world["conv"]})
    turn_id = turn(db, world, state="done")
    tomb = insert(db, "assistant_conversations", {"user_id": world["a1"], "business_id": world["biz_a"],
                                                  "origin": "messenger", "deleted_at": "2026-12-01T00:00:00Z"})
    tomb_card = insert(db, "aria_actions", {"business_id": world["biz_a"], "action_type": "send_email",
                                            "payload": {"to": "c@example.invalid"}, "expires_at": LATER,
                                            "conversation_id": tomb, "owner_user_id": world["a1"]})
    db.execute("SELECT id, to_jsonb(a) - 'status' - 'updated_at' FROM aria_actions a WHERE owner_user_id = %s",
               (world["a1"],))
    before = dict(db.fetchall())

    run_file(db, R2)

    db.execute("SELECT id, status FROM aria_actions WHERE owner_user_id = %s", (world["a1"],))
    after_status = dict(db.fetchall())
    assert set(after_status) == set(before), "R2 must not delete private cards"
    for state, cid in cards.items():
        assert after_status[cid] == ("expired" if state == "proposed" else state), state
    assert after_status[tomb_card] == "expired"
    db.execute("SELECT id, to_jsonb(a) - 'status' - 'updated_at' FROM aria_actions a WHERE owner_user_id = %s",
               (world["a1"],))
    assert dict(db.fetchall()) == before                       # ownership, conversation link and content kept
    for cid in list(cards.values()) + [tomb_card]:
        assert visible(db, "aria_actions", cid, "authenticated", world["a1"])
        assert not visible(db, "aria_actions", cid, "authenticated", world["a2"])
        assert not visible(db, "aria_actions", cid, "authenticated", world["admin"])
    db.execute("SELECT created_by_user_id, conversation_id FROM tasks WHERE id = %s", (task_id,))
    assert db.fetchone() == (world["a1"], world["conv"])
    db.execute("SELECT state FROM assistant_turns WHERE id = %s", (turn_id,))
    assert db.fetchone()[0] == "done"
    for table in ASSISTANT_TABLES + NEW_TABLES:
        for role in ("anon", "authenticated"):
            for privilege in PRIVILEGES:
                db.execute("SELECT has_table_privilege(%s, %s, %s)", (role, f"public.{table}", privilege))
                assert db.fetchone()[0] is False, (table, role, privilege)
    db.execute("SELECT count(*) FROM businesses WHERE coalesce((feature_flags->>'messenger')::boolean, false)")
    assert db.fetchone()[0] == 0                               # switched off everywhere
