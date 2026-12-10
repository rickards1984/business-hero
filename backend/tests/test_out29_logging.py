"""OUT-29 Part C — logs Railway can read (docs/OUT-29-TICKET.md). GREEN.

Railway marks everything written to stderr as "error"; db.py's
logging.basicConfig wrote INFO there. httpx and twilio.http_client logged
every request at INFO, and httpx's lines carried Gmail search URLs with
prospects' addresses. pytest installs its own handlers (which make a plain
basicConfig a no-op), so the configuration is called directly here."""
import logging
import sys

import pytest


@pytest.fixture
def fresh_root():
    root = logging.getLogger()
    saved = (root.handlers[:], root.level)
    noisy = {n: logging.getLogger(n).level for n in ("httpx", "httpcore", "twilio.http_client")}
    yield root
    root.handlers[:] = saved[0]
    root.setLevel(saved[1])
    for n, level in noisy.items():
        logging.getLogger(n).setLevel(level)


def test_logs_go_to_stdout_at_info(fresh_root):
    import db
    db.configure_logging()
    streams = [getattr(h, "stream", None) for h in fresh_root.handlers]
    assert sys.stdout in streams and sys.stderr not in streams
    assert fresh_root.level == logging.INFO


def test_request_logging_is_quiet(fresh_root):
    import db
    db.configure_logging()
    for name in ("httpx", "httpcore", "twilio.http_client"):
        assert logging.getLogger(name).getEffectiveLevel() >= logging.WARNING, name
