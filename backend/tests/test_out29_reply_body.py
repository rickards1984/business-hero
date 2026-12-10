"""OUT-29 A7 — a reply's own words (docs/OUT-29-TICKET.md). RED: opt-outs.

Mike, 10 Dec 2026: replies show "Original content unavailable". Cause: Gmail
sync stores metadata only (providers/google_gmail.py, format=metadata), so
email_messages.body_text is NULL, and outreach_replies therefore never saw
an opt-out written in a reply's body and never classified any reply.

Tests first. The OUT-7 reply harness; the provider fetch is a fake passed in
(no network). Only messages from a contacted prospect are ever fetched.
"""
# ruff: noqa: F811 - pytest fixtures imported from the harnesses are parameters by design
from sqlalchemy import text

from test_outreach_send import A, EMAIL, NOW, database, h, uid  # noqa: F401 - fixtures are used by name
from test_outreach_replies import incoming, r, state  # noqa: F401


class Fetch:
    def __init__(self, bodies=None, error=None):
        self.bodies, self.error, self.calls = bodies or {}, error, []

    def __call__(self, account, provider_message_id):
        self.calls.append(str(provider_message_id))
        if self.error:
            raise self.error
        return {"body_text": self.bodies.get(str(provider_message_id), ""), "body_html": None}


def scan(r, fetch, category="question", seen=None):
    def classify(context):
        if seen is not None:
            seen.append(context)
        return {"category": category, "confidence": 100, "classification_version": 1}
    return r.replies.scan(r.s, r.b, classify=classify, moment=NOW, fetch=fetch)


def body_of(r, ident):
    out = r.s.execute(text("SELECT body_text FROM email_messages WHERE id = :id"), {"id": ident}).scalar()
    r.s.rollback()
    return out


def test_a_reply_stored_without_its_body_has_it_fetched_and_kept(r):
    ident = incoming(r, body=None)
    fetch = Fetch({ident: "Thanks, what are your prices?"})
    seen = []
    scan(r, fetch, seen=seen)
    assert fetch.calls == [ident]
    assert body_of(r, ident) == "Thanks, what are your prices?"
    assert seen and "what are your prices" in str(seen[0])        # classified on the real words


def test_an_opt_out_in_the_body_is_honoured(r):
    ident = incoming(r, body=None)
    scan(r, Fetch({ident: "Please remove me from your list."}), category="question")
    assert state(r) == "suppressed"
    assert r.s.execute(text("SELECT count(*) FROM outreach_suppressions WHERE business_id = :b"),
                       {"b": A}).scalar_one() == 1


def test_a_failed_fetch_goes_to_the_owner_and_guesses_nothing(r):
    ident = incoming(r, body=None)
    scan(r, Fetch(error=RuntimeError("provider down")))
    assert body_of(r, ident) is None
    row = r.s.execute(text("SELECT resolution, category FROM outreach_replies WHERE inbound_email_id = :i"),
                      {"i": ident}).mappings().one()
    assert row["category"] == "unknown" and row["resolution"] != "pending"


def test_only_mail_from_a_contacted_prospect_is_fetched(r):
    stranger = incoming(r, ident="stranger", sender="someone-else@example.invalid", body=None)
    prospect = incoming(r, ident="prospect-mail", body=None)
    fetch = Fetch({prospect: "Interested, call me."})
    scan(r, fetch)
    assert stranger not in fetch.calls and fetch.calls == [prospect]
    assert body_of(r, stranger) is None


def test_a_body_already_stored_is_never_fetched_again(r):
    incoming(r, body="Already here")
    fetch = Fetch()
    scan(r, fetch)
    assert fetch.calls == []


def test_the_body_is_kept_to_twelve_thousand_characters(r):
    ident = incoming(r, body=None)
    scan(r, Fetch({ident: "x" * 20000}))
    assert len(body_of(r, ident)) == 12000


def test_an_earlier_reply_gets_its_body_when_opened(r):
    """Replies captured before this fix: the reply screen fetches once."""
    ident = incoming(r, body=None)
    scan(r, Fetch(error=RuntimeError("down")))
    rid = r.s.execute(text("SELECT id FROM outreach_replies WHERE inbound_email_id = :i"), {"i": ident}).scalar()
    r.s.rollback()
    fetch = Fetch({ident: "Can you do Tuesdays?"})
    out = r.replies.original(r.s, r.b, reply_id=rid, fetch=fetch)
    assert out["body_text"] == "Can you do Tuesdays?" and out["status"] == "available"
    again = Fetch()
    assert r.replies.original(r.s, r.b, reply_id=rid, fetch=again)["body_text"] == "Can you do Tuesdays?"
    assert again.calls == []


def test_an_unloadable_reply_says_so_plainly(r):
    ident = incoming(r, body=None)
    scan(r, Fetch(error=RuntimeError("down")))
    rid = r.s.execute(text("SELECT id FROM outreach_replies WHERE inbound_email_id = :i"), {"i": ident}).scalar()
    r.s.rollback()
    out = r.replies.original(r.s, r.b, reply_id=rid, fetch=Fetch(error=RuntimeError("down")))
    assert out["body_text"] is None and out["status"] == "unavailable"
    assert "couldn't load this email" in out["message"].lower()


def test_gmail_can_fetch_one_body():
    from providers.google_gmail import GoogleGmailProvider
    assert callable(getattr(GoogleGmailProvider, "fetch_body", None))


# ------------------------------------------------ Codex review 1, finding 4 ---

def test_an_opt_out_past_twelve_thousand_characters_still_counts(r):
    """Detection reads the whole fetched body; only what is stored is cut."""
    ident = incoming(r, body=None)
    scan(r, Fetch({ident: "x" * 13000 + "\nPlease remove me from your list."}))
    assert state(r) == "suppressed" and len(body_of(r, ident)) == 12000


def test_an_opt_out_found_when_an_earlier_reply_is_opened_is_honoured(r):
    """A reply captured while the provider was down goes to the owner; when its
    body arrives later and says "remove me", the prospect is suppressed then,
    and any email waiting for them is withdrawn."""
    from test_outreach_send import propose
    ident = incoming(r, body=None)
    scan(r, Fetch(error=RuntimeError("down")))
    rid = r.s.execute(text("SELECT id FROM outreach_replies WHERE inbound_email_id = :i"), {"i": ident}).scalar()
    r.s.execute(text("UPDATE outreach_enrolments SET state = 'active'"))   # as if resumed by the owner
    r.s.commit()
    card = propose(r)
    r.replies.original(r.s, r.b, reply_id=rid, fetch=Fetch({ident: "Unsubscribe me please."}))
    assert state(r) == "suppressed"
    assert r.s.execute(text("SELECT count(*) FROM outreach_suppressions WHERE business_id = :b"),
                       {"b": A}).scalar_one() == 1
    assert r.s.execute(text("SELECT status FROM aria_actions WHERE id = :id"), {"id": card["id"]}).scalar_one() == "dismissed"


# ------------------------------------------------ Codex review 1, finding 2 ---

def test_another_business_with_the_same_address_and_message_id_is_untouched(r):
    from test_outreach_send import B, BOX, STAMP, insert
    ident = incoming(r, body=None)
    foreign = uid("foreign-inbound")
    insert(r.s, "email_messages", id=foreign, business_id=B, email_account_id=BOX, provider_message_id=ident,
           provider_thread_id="previous-thread", folder="INBOX", from_email=EMAIL, subject="Re: Previous",
           body_text=None, received_at=STAMP, created_at=STAMP, updated_at=STAMP)
    r.s.commit()
    fetch = Fetch({ident: "Interested"})
    scan(r, fetch)
    assert fetch.calls == [ident]
    assert body_of(r, foreign) is None and body_of(r, ident) == "Interested"
    assert r.s.execute(text("SELECT count(*) FROM outreach_replies WHERE business_id = :b"), {"b": B}).scalar_one() == 0


# ------------------------------------------------ Codex review 1, finding 5 ---

def test_by_default_the_emails_own_inbox_provider_fetches_it(r):
    """No fetch passed: the provider of the account the email arrived in."""
    from test_outreach_send import DEFAULT
    ident = incoming(r, body=None, mailbox=DEFAULT)
    asked = []

    def fetch_body(account, provider_message_id):
        asked.append((str(account.id) if hasattr(account, "id") else str(account["id"]), str(provider_message_id)))
        return {"body_text": "Interested, call me.", "body_html": None}
    r.p.fetch_body = fetch_body
    r.replies.scan(r.s, r.b, classify=lambda _: {"category": "interested", "confidence": 100,
                                                 "classification_version": 1}, moment=NOW)
    assert asked == [(DEFAULT, ident)]
    assert body_of(r, ident) == "Interested, call me."


def _gmail(monkeypatch, message):
    import base64
    import httpx
    from providers import google_gmail
    seen = []

    def handler(request):
        seen.append(request)
        return httpx.Response(200, json=message)
    real = httpx.Client
    monkeypatch.setattr(google_gmail, "get_valid_access_token", lambda account: "synthetic-token")
    monkeypatch.setattr(google_gmail.httpx, "Client", lambda *a, **k: real(transport=httpx.MockTransport(handler)))
    encode = lambda s: base64.urlsafe_b64encode(s.encode()).decode()  # noqa: E731
    return google_gmail.GoogleGmailProvider(), seen, encode


def test_gmail_fetches_the_plain_text_of_a_multipart_message(monkeypatch):
    import base64
    enc = lambda s: base64.urlsafe_b64encode(s.encode()).decode()  # noqa: E731
    message = {"id": "gm-1", "payload": {"mimeType": "multipart/mixed", "parts": [
        {"mimeType": "multipart/alternative", "parts": [
            {"mimeType": "text/plain", "body": {"data": enc("Plain words. Remove me.")}},
            {"mimeType": "text/html", "body": {"data": enc("<p>HTML words</p>")}}]},
        {"mimeType": "application/pdf", "filename": "x.pdf", "body": {"data": enc("%PDF-binary")}}]}}
    provider, seen, _ = _gmail(monkeypatch, message)
    out = provider.fetch_body(object(), "gm-1")
    assert out["body_text"] == "Plain words. Remove me."
    assert "PDF" not in out["body_text"]
    assert seen and seen[0].url.path.endswith("/messages/gm-1") and seen[0].url.params.get("format") == "full"


def test_gmail_turns_an_html_only_message_into_text(monkeypatch):
    import base64
    enc = lambda s: base64.urlsafe_b64encode(s.encode()).decode()  # noqa: E731
    message = {"id": "gm-2", "payload": {"mimeType": "text/html",
                                         "body": {"data": enc("<div>Please <b>unsubscribe</b> me</div>")}}}
    provider, _, _ = _gmail(monkeypatch, message)
    out = provider.fetch_body(object(), "gm-2")
    assert "<" not in out["body_text"] and "unsubscribe" in out["body_text"] and "Please" in out["body_text"]
