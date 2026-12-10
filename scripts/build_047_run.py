#!/usr/bin/env python3
"""Build audits/047-run/: one ready-to-run file per runbook step (Mike, 10 Dec 2026: "not require any
manual typing or copying any extra terms"). Each file is pasted WHOLE into the Supabase SQL editor and run
once; the steps that change anything carry their own BEGIN, time limits and COMMIT. Built from the
migration files and the runbook's own query blocks, so they never drift (test_047_schema_rls checks it).

    python3 scripts/build_047_run.py          # write the files
    python3 scripts/build_047_run.py --check  # exit 1 if any file is out of date
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MIG = ROOT / "backend" / "migrations"
RUNBOOK = ROOT / "audits" / "047-PROD-RUNBOOK.md"
OUT = ROOT / "audits" / "047-run"

OPEN = "BEGIN;\nSET LOCAL lock_timeout = '5s';\nSET LOCAL statement_timeout = '120s';\n\n"
CLOSE = "\nCOMMIT;\n"


def block(heading: str) -> str:
    text = RUNBOOK.read_text()
    start = text.index(heading)
    a = text.index("```sql\n", start) + len("```sql\n")
    return text[a:text.index("```", a)].rstrip()


def stmt(sql: str) -> str:
    """One statement, ending in exactly one semicolon."""
    return sql.rstrip().rstrip(";") + ";\n"


def dedent3(sql: str) -> str:
    return "\n".join(line[3:] if line.startswith("   ") else line for line in sql.splitlines())


def head(title: str, what: str) -> str:
    return (f"-- 047 · {title}\n-- {what}\n"
            "-- HOW: select ALL of this file (Cmd+A), copy, paste into an EMPTY Supabase SQL editor, press Run once.\n"
            "-- Type nothing else. Check the project name at the top of Supabase first.\n\n")


def files() -> dict:
    keys = (MIG.parent / "tests" / "sql" / "keys_047.sql").read_text().rstrip() + ";\n"
    return {
        "1-check-ready.sql": head("STEP 0: is the database ready?", "Read-only. Changes nothing.")
        + stmt(block("## STEP 0 — Read-only check")),
        "2-snapshot-before.sql": head("STEP 0b: before-snapshot", "Read-only. Changes nothing.")
        + stmt(block("## STEP 0b — Read-only before-snapshot")),
        "3-apply.sql": head("STEP 1: apply 047", "One transaction: if anything fails, nothing changes.")
        + OPEN + (MIG / "047_messenger_core.sql").read_text().rstrip() + "\n" + CLOSE,
        "4-verify.sql": head("STEP 2: verify", "Read-only. Changes nothing.")
        + stmt(block("## STEP 2 — VERIFY")),
        "staging-fix-keys.sql": head("STAGING ONLY: add the primary keys staging is missing",
                                     "One transaction. A table that already has its key is left alone. "
                                     "Shows every table's key afterwards: all must say ok.")
        + OPEN + (MIG / "047_staging_add_missing_keys.sql").read_text().rstrip() + "\n" + CLOSE + "\n" + keys,
        "staging-undo-R1.sql": head("STAGING ONLY: R1 rehearsal, the full undo",
                                    "One transaction: if anything fails, nothing changes.")
        + OPEN + (MIG / "047_messenger_core_rollback_r1.sql").read_text().rstrip() + "\n" + CLOSE,
        "staging-R2-1-one-transaction.sql": head("STAGING ONLY: R2 rehearsal, part 1",
                                                 "Read-only. Must show one_transaction = true.")
        + dedent3(block("## R2 rehearsal (staging only)")) + "\n",
        "staging-R2-2-rehearsal.sql": (ROOT / "audits" / "047-staging-r2-rehearsal.sql").read_text(),
        "production-R2-only-if-Claude-asks.sql": head("PRODUCTION R2: only if Claude asks",
                                                      "One transaction: if anything fails, nothing changes.")
        + OPEN + (MIG / "047_messenger_core_rollback_r2.sql").read_text().rstrip() + "\n" + CLOSE,
    }


def main() -> int:
    check = "--check" in sys.argv
    stale = []
    OUT.mkdir(exist_ok=True)
    for name, body in files().items():
        path = OUT / name
        if check:
            if not path.exists() or path.read_text() != body:
                stale.append(name)
        else:
            path.write_text(body)
    if stale:
        print("047-run out of date: " + ", ".join(stale) + " (run scripts/build_047_run.py)")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
