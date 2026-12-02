"""MSG-1a: migration 047 (messenger core) on real PostgreSQL. Deliberately red until 047 exists.

Contract: docs/MSG-1-TICKET.md §2 (v4, Codex packet review 4 APPROVED). Loopback harness only
(scripts/rls-local.sh up, which replays 047 once the file exists); every row and every rollback rehearsal runs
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
    for kind in ("round", "title", "summary", "nested"):
        insert(db, "assistant_turn_charges", {**base, "seq": 10 + len(kind), "kind": kind})
    refused(db, "assistant_turn_charges_kind_chk", "assistant_turn_charges", {**base, "seq": 2, "kind": "other"})
    refused(db, "assistant_turn_charges_state_chk", "assistant_turn_charges", {**base, "seq": 3, "state": "lost"})
    refused(db, "assistant_turn_charges_worst_pence_chk", "assistant_turn_charges",
            {**base, "seq": 4, "worst_pence": -1})
    refused(db, "assistant_turn_charges_pence_chk", "assistant_turn_charges", {**base, "seq": 5, "pence": -1})
    refused(db, "assistant_turn_charges_tokens_chk", "assistant_turn_charges",
            {**base, "seq": 6, "input_tokens": -1})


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


def test_deleting_a_business_removes_its_messenger_rows(db, world):
    t = turn(db, world, state="done")
    insert(db, "assistant_tool_calls", tool_call(world, t))
    db.execute("INSERT INTO messenger_daily_usage (business_id, uk_date) VALUES (%s, '2026-12-02')",
               (world["biz_a"],))
    # The conversation FKs are NO ACTION (checked at statement end), so the business cascade succeeds.
    db.execute("DELETE FROM businesses WHERE id = %s", (world["biz_a"],))
    for table in NEW_TABLES:
        db.execute(sql.SQL("SELECT count(*) FROM public.{} WHERE business_id = %s").format(sql.Identifier(table)),
                   (world["biz_a"],))
        assert db.fetchone()[0] == 0, table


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


def test_aria_actions_grants_unchanged(db):
    db.execute("SELECT has_table_privilege('authenticated', 'public.aria_actions', 'SELECT'), "
               "has_table_privilege('authenticated', 'public.aria_actions', 'INSERT'), "
               "has_table_privilege('anon', 'public.aria_actions', 'SELECT')")
    assert db.fetchone() == (True, False, False)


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


def test_aria_actions_read_policy_text(db):
    db.execute("SELECT qual FROM pg_policies WHERE schemaname = 'public' AND tablename = 'aria_actions' "
               "AND policyname = 'aria_actions_member_read'")
    qual = db.fetchone()[0].replace(" ", "")
    assert "owner_user_id=auth.uid()" in qual and "owner_user_idISNULL" in qual
    db.execute("SELECT count(*) FROM pg_policies WHERE schemaname = 'public' AND tablename = 'aria_actions'")
    assert db.fetchone()[0] == 1


# ------------------------------------------------------------------------------------------ 4 · rollbacks ---

def run_file(cur, path):
    text_ = path.read_text()
    assert "BEGIN" not in text_.upper().split() and "COMMIT" not in text_.upper().replace(";", " ").split(), \
        f"{path.name} must not control the transaction"
    cur.execute(text_)


def test_r1_refuses_when_messenger_data_exists(db, world):
    card(db, world)
    with savepoint(db):
        with pytest.raises(psycopg2.Error) as exc:
            run_file(db, R1)
        assert "messenger data exists" in str(exc.value)


@pytest.mark.parametrize("seed", ["task", "turn"])
def test_r1_refuses_on_any_messenger_row(db, world, seed):
    if seed == "task":
        insert(db, "tasks", {"business_id": world["biz_a"], "title": "t", "created_by_user_id": world["a1"]})
    else:
        turn(db, world, state="done")
    with savepoint(db):
        with pytest.raises(psycopg2.Error):
            run_file(db, R1)


def test_r1_restores_the_previous_state_exactly(db):
    db.execute("SELECT count(*) FROM aria_actions WHERE owner_user_id IS NOT NULL")
    if db.fetchone()[0]:
        pytest.fail("the harness must start with no private cards")
    run_file(db, R1)
    db.execute("SELECT qual FROM pg_policies WHERE tablename = 'aria_actions' AND policyname = 'aria_actions_member_read'")
    assert db.fetchone()[0].replace(" ", "") == POLICY_035.replace(" ", "")
    for table in NEW_TABLES:
        db.execute("SELECT to_regclass(%s)", (f"public.{table}",))
        assert db.fetchone()[0] is None, f"{table} not dropped"
    for table, cols in (("aria_actions", ("owner_user_id", "conversation_id", "operation_key", "created_via")),
                        ("tasks", ("created_by_user_id", "conversation_id", "operation_key", "created_via")),
                        ("assistant_messages", ("kind", "payload", "turn_id")),
                        ("assistant_conversations", tuple(EXPECTED_COLUMNS["assistant_conversations"]))):
        assert not set(cols) & set(columns(db, table)), f"{table} still has new columns"
    for table in ASSISTANT_TABLES:                         # the census state: full client grants, member policy
        for role in ("anon", "authenticated"):
            for privilege in PRIVILEGES:
                db.execute("SELECT has_table_privilege(%s, %s, %s)", (role, f"public.{table}", privilege))
                assert db.fetchone()[0] is True
        db.execute("SELECT policyname, qual, with_check FROM pg_policies WHERE tablename = %s", (table,))
        rows = db.fetchall()
        assert [r[0] for r in rows] == [f"{table}_member_access"]
        assert rows[0][1].replace(" ", "") == POLICY_035.replace(" ", "")
        assert rows[0][2].replace(" ", "") == POLICY_035.replace(" ", "")


def test_r2_never_reexposes_private_cards(db, world):
    """Populated rehearsal: every card state, a task, turns, a tombstoned conversation."""
    cards = [card(db, world, status=s) for s in ("proposed", "executing", "done", "failed", "dismissed", "expired")]
    insert(db, "tasks", {"business_id": world["biz_a"], "title": "t", "created_by_user_id": world["a1"],
                         "conversation_id": world["conv"]})
    turn(db, world, state="done")
    tomb = insert(db, "assistant_conversations", {"user_id": world["a1"], "business_id": world["biz_a"],
                                                  "origin": "messenger", "deleted_at": "2026-12-01T00:00:00Z"})
    cards.append(insert(db, "aria_actions", {"business_id": world["biz_a"], "action_type": "send_email",
                                             "payload": {}, "expires_at": LATER, "conversation_id": tomb,
                                             "owner_user_id": world["a1"]}))
    run_file(db, R2)
    db.execute("SELECT status FROM aria_actions WHERE id = %s", (cards[0],))
    assert db.fetchone()[0] == "expired"                       # open private cards expired
    db.execute("SELECT status FROM aria_actions WHERE id = %s", (cards[1],))
    assert db.fetchone()[0] == "executing"                     # in-flight claims are left to finish
    for c in cards:
        assert not visible(db, "aria_actions", c, "authenticated", world["a2"])
        assert not visible(db, "aria_actions", c, "authenticated", world["admin"])
    for table in ASSISTANT_TABLES + NEW_TABLES:
        for role in ("anon", "authenticated"):
            db.execute("SELECT has_table_privilege(%s, %s, 'SELECT')", (role, f"public.{table}"))
            assert db.fetchone()[0] is False
    db.execute("SELECT count(*) FROM businesses WHERE feature_flags ? 'messenger' "
               "AND (feature_flags->>'messenger')::boolean")
    assert db.fetchone()[0] == 0                               # the messenger is switched off everywhere
