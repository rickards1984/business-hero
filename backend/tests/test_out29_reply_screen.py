"""OUT-29 A7 — the reply screen shows a reply's words (docs/OUT-29-TICKET.md).

Its own module: the read harness (test_outreach_read) has its own `database`
fixture, different from the OUT-6 one the other OUT-29 suites use."""
# ruff: noqa: F811 - pytest fixtures imported from the read harness are parameters by design
import pytest
from sqlalchemy import text

from test_outreach_read import database, harness  # noqa: F401 - fixtures are used by name


@pytest.mark.parametrize("via", ["api", "tool"])
@pytest.mark.parametrize("stored", [None, "Already stored"])
def test_the_reply_screen_asks_for_a_missing_body(harness, monkeypatch, via, stored):
    """The real read path (outreach_read: the API and Aria's tool) calls
    outreach_replies.original only when the stored body is missing, and shows
    what it returns."""
    import test_outreach_read as t
    from services import outreach_replies
    calls = []

    def original(session, business, *, reply_id, fetch=None):
        calls.append(str(reply_id))
        return {"body_text": "Fetched words", "status": "available", "message": "Stored original message."}
    monkeypatch.setattr(outreach_replies, "original", original, raising=False)
    with harness.engine.begin() as conn:
        conn.execute(text("INSERT INTO email_messages VALUES (:id,:b,:m,:s,:body,:sender,:at)"), {
            "id": t.uid(t.A, "inbound"), "b": t.A, "m": t.uid(t.A, "account"), "s": "Stored subject",
            "body": stored, "sender": "sender@example.test", "at": t.STAMP})
    _, result = t.invoke(harness, next(x for x in t.SURFACES if x[1] == "get_outreach_reply"), via)
    item = result["item"]
    if stored is None:
        assert calls == [t.uid(t.A, "replies")] and item["body_text"] == "Fetched words"
        assert item["original_status"] == "available"
    else:
        assert calls == [] and item["body_text"] == "Already stored"
