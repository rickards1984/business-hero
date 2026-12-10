"""047's ready-to-run files (audits/047-run/): Mike pastes each WHOLE and types nothing (10 Dec 2026, after a
hand-typed `COMMIT;` with its backticks failed). No database needed: these check the files themselves."""
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
RUN = ROOT / "audits" / "047-run"
MIG = ROOT / "backend" / "migrations"
OPEN = "BEGIN;\nSET LOCAL lock_timeout = '5s';\nSET LOCAL statement_timeout = '120s';\n"


def test_the_files_are_built_from_the_current_migrations_and_runbook():
    out = subprocess.run([sys.executable, str(ROOT / "scripts" / "build_047_run.py"), "--check"],
                         capture_output=True, text=True)
    assert out.returncode == 0, out.stdout + out.stderr


def test_each_changing_step_is_one_whole_transaction():
    for name, source in (("3-apply.sql", "047_messenger_core.sql"),
                         ("staging-undo-R1.sql", "047_messenger_core_rollback_r1.sql"),
                         ("production-R2-only-if-Claude-asks.sql", "047_messenger_core_rollback_r2.sql"),
                         ("staging-fix-keys.sql", "047_staging_add_missing_keys.sql")):
        body = (RUN / name).read_text()
        assert OPEN in body and body.count("BEGIN;\n") == 1 and body.count("\nCOMMIT;\n") == 1, name
        assert body.index(OPEN) < body.index((MIG / source).read_text().rstrip()) < body.index("\nCOMMIT;\n"), name
        assert "`" not in body.replace((MIG / source).read_text(), ""), name


def test_read_only_steps_change_nothing():
    for name in ("1-check-ready.sql", "2-snapshot-before.sql", "4-verify.sql", "staging-R2-1-one-transaction.sql"):
        body = (RUN / name).read_text().upper()
        for word in ("INSERT ", "UPDATE ", "DELETE ", "ALTER ", "DROP ", "CREATE ", "GRANT ", "REVOKE ", "COMMIT"):
            assert word not in body.replace("FOR UPDATE", ""), (name, word)
