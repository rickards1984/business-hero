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

import pytest

from test_outreach_send import A, B, BOX, EMAIL, FOREIGN, NOW, STAMP, database, h, insert, uid  # noqa: F401
from test_outreach_replies import r, state  # noqa: F401


def incoming(r, *, ident="incoming", mailbox=BOX, business=A, sender=EMAIL, body=None):
    """An inbound message whose database id and provider (Gmail) id DIFFER
    (Codex review 2, finding 3). Returns (database id, provider id)."""
    row, provider = uid(ident + ":" + business), "gmail-" + ident + "-" + business[:6]
    insert(r.s, "email_messages", id=row, business_id=business, email_account_id=mailbox,
           provider_message_id=provider, provider_thread_id="previous-thread", folder="INBOX",
           from_email=sender, subject="Re: Previous", body_text=body, received_at=STAMP,
           created_at=STAMP, updated_at=STAMP)
    r.s.commit()
    return row, provider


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
    ident, pm = incoming(r)
    fetch = Fetch({pm: "Thanks, what are your prices?"})
    seen = []
    scan(r, fetch, seen=seen)
    assert fetch.calls == [pm]
    assert body_of(r, ident) == "Thanks, what are your prices?"
    assert seen and "what are your prices" in str(seen[0])        # classified on the real words


def test_an_opt_out_in_the_body_is_honoured(r):
    ident, pm = incoming(r)
    scan(r, Fetch({pm: "Please remove me from your list."}), category="question")
    assert state(r) == "suppressed"
    assert r.s.execute(text("SELECT count(*) FROM outreach_suppressions WHERE business_id = :b"),
                       {"b": A}).scalar_one() == 1


def test_a_failed_fetch_goes_to_the_owner_and_guesses_nothing(r):
    ident, pm = incoming(r)
    scan(r, Fetch(error=RuntimeError("provider down")))
    assert body_of(r, ident) is None
    row = r.s.execute(text("SELECT resolution, category FROM outreach_replies WHERE inbound_email_id = :i"),
                      {"i": ident}).mappings().one()
    assert row["category"] == "unknown" and row["resolution"] != "pending"


def test_only_mail_from_a_contacted_prospect_is_fetched(r):
    stranger, stranger_pm = incoming(r, ident="stranger", sender="someone-else@example.invalid")
    prospect, prospect_pm = incoming(r, ident="prospect-mail")
    fetch = Fetch({prospect_pm: "Interested, call me."})
    scan(r, fetch)
    assert stranger_pm not in fetch.calls and fetch.calls == [prospect_pm]
    assert body_of(r, stranger) is None


def test_a_body_already_stored_is_never_fetched_again(r):
    incoming(r, body="Already here")
    fetch = Fetch()
    scan(r, fetch)
    assert fetch.calls == []


def test_the_body_is_kept_to_twelve_thousand_characters(r):
    ident, pm = incoming(r)
    scan(r, Fetch({pm: "x" * 20000}))
    assert len(body_of(r, ident)) == 12000


def test_an_earlier_reply_gets_its_body_when_opened(r):
    """Replies captured before this fix: the reply screen fetches once."""
    ident, pm = incoming(r)
    scan(r, Fetch(error=RuntimeError("down")))
    rid = r.s.execute(text("SELECT id FROM outreach_replies WHERE inbound_email_id = :i"), {"i": ident}).scalar()
    r.s.rollback()
    fetch = Fetch({pm: "Can you do Tuesdays?"})
    out = r.replies.original(r.s, r.b, reply_id=rid, fetch=fetch)
    assert out["body_text"] == "Can you do Tuesdays?" and out["status"] == "available"
    again = Fetch()
    assert r.replies.original(r.s, r.b, reply_id=rid, fetch=again)["body_text"] == "Can you do Tuesdays?"
    assert again.calls == []


def test_an_unloadable_reply_says_so_plainly(r):
    ident, pm = incoming(r)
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
    ident, pm = incoming(r)
    scan(r, Fetch({pm: "x" * 13000 + "\nPlease remove me from your list."}))
    assert state(r) == "suppressed" and len(body_of(r, ident)) == 12000


def test_an_opt_out_found_when_an_earlier_reply_is_opened_is_honoured(r):
    """A reply captured while the provider was down goes to the owner; when its
    body arrives later and says "remove me", the prospect is suppressed then,
    and any email waiting for them is withdrawn."""
    from test_outreach_send import propose
    ident, pm = incoming(r)
    scan(r, Fetch(error=RuntimeError("down")))
    rid = r.s.execute(text("SELECT id FROM outreach_replies WHERE inbound_email_id = :i"), {"i": ident}).scalar()
    r.s.execute(text("UPDATE outreach_enrolments SET state = 'active'"))   # as if resumed by the owner
    r.s.commit()
    card = propose(r)
    r.replies.original(r.s, r.b, reply_id=rid, fetch=Fetch({pm: "Unsubscribe me please."}))
    assert state(r) == "suppressed"
    assert r.s.execute(text("SELECT count(*) FROM outreach_suppressions WHERE business_id = :b"),
                       {"b": A}).scalar_one() == 1
    assert r.s.execute(text("SELECT status FROM aria_actions WHERE id = :id"), {"id": card["id"]}).scalar_one() == "dismissed"


# ------------------------------------------------ Codex review 1, finding 2 ---

def test_another_business_with_the_same_address_and_message_id_is_untouched(r):
    """Business B's own inbox (FOREIGN) holds mail from the same address with
    the same provider id: scanning A never fetches, stores or captures it."""
    ident, pm = incoming(r)
    foreign = uid("foreign-inbound")
    insert(r.s, "email_messages", id=foreign, business_id=B, email_account_id=FOREIGN, provider_message_id=pm,
           provider_thread_id="previous-thread", folder="INBOX", from_email=EMAIL, subject="Re: Previous",
           body_text=None, received_at=STAMP, created_at=STAMP, updated_at=STAMP)
    r.s.commit()
    fetch = Fetch({pm: "Interested"})
    scan(r, fetch)
    assert fetch.calls == [pm]
    assert body_of(r, foreign) is None and body_of(r, ident) == "Interested"
    assert r.s.execute(text("SELECT count(*) FROM outreach_replies WHERE business_id = :b"), {"b": B}).scalar_one() == 0


def test_original_never_reaches_another_businesss_reply(r):
    """A's session asking for B's reply id: refused, nothing fetched or changed."""
    from services import aria_actions
    foreign = uid("foreign-inbound-2")
    insert(r.s, "email_messages", id=foreign, business_id=B, email_account_id=FOREIGN, provider_message_id="gmail-b",
           provider_thread_id="t", folder="INBOX", from_email=EMAIL, subject="Re", body_text=None,
           received_at=STAMP, created_at=STAMP, updated_at=STAMP)
    reply = uid("foreign-reply")
    insert(r.s, "outreach_replies", id=reply, business_id=B, prospect_id=uid("foreign-prospect"), mailbox_id=FOREIGN,
           inbound_email_id=foreign, category="unknown", confidence=0, classification_version=1, knowledge_refs="[]",
           resolution="handed_over", received_at=STAMP, created_at=STAMP, updated_at=STAMP)
    r.s.commit()
    fetch = Fetch({"gmail-b": "B's private words"})
    with pytest.raises(aria_actions.ActionRefused) as exc:
        r.replies.original(r.s, r.b, reply_id=reply, fetch=fetch)
    assert exc.value.status_code == 404 and fetch.calls == []
    assert body_of(r, foreign) is None


# ------------------------------------------------ Codex review 1, finding 5 ---

def test_by_default_the_emails_own_inbox_provider_fetches_it(r):
    """No fetch passed: the provider of the account the email arrived in."""
    from test_outreach_send import DEFAULT
    ident, pm = incoming(r, mailbox=DEFAULT)
    asked = []

    def fetch_body(account, provider_message_id):
        asked.append((str(account.id) if hasattr(account, "id") else str(account["id"]), str(provider_message_id)))
        return {"body_text": "Interested, call me.", "body_html": None}
    r.p.fetch_body = fetch_body
    r.replies.scan(r.s, r.b, classify=lambda _: {"category": "interested", "confidence": 100,
                                                 "classification_version": 1}, moment=NOW)
    assert asked == [(DEFAULT, pm)]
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


# ------------------------------------------------ Codex code review 1 ---

QUOTED_FOOTER = ("Yes please, can we book a call?\n\nOn Mon, 7 Dec 2026 at 10:02, Synthetic Ltd <box@example.invalid> wrote:\n"
                 "> A relevant synthetic offer.\n> Sent on behalf of Synthetic Ltd.\n"
                 "> Unsubscribe: https://example.invalid/unsubscribe/abc\n")


def test_a_reply_quoting_our_unsubscribe_footer_is_not_an_opt_out(r):
    """Finding 1: every outreach email ends "Unsubscribe: <link>"; a positive
    reply quoting it must never suppress the person."""
    ident, pm = incoming(r)
    scan(r, Fetch({pm: QUOTED_FOOTER}), category="interested")
    assert state(r) != "suppressed"
    assert r.s.execute(text("SELECT count(*) FROM outreach_suppressions WHERE business_id = :b"),
                       {"b": A}).scalar_one() == 0


def test_an_opt_out_above_the_quote_still_counts(r):
    ident, pm = incoming(r)
    scan(r, Fetch({pm: "Please remove me from your list.\n\n" + QUOTED_FOOTER.split("\n\n", 1)[1]}))
    assert state(r) == "suppressed"


def test_gmail_html_drops_the_quoted_history(monkeypatch):
    import base64
    from test_out29_reply_body import _gmail
    enc = lambda s: base64.urlsafe_b64encode(s.encode()).decode()  # noqa: E731
    html = ("<div>Sounds good, call me.</div><div class=\"gmail_quote\">On Mon wrote:<blockquote>"
            "Unsubscribe: https://example.invalid/u</blockquote></div>")
    provider, _, _ = _gmail(monkeypatch, {"id": "gm-3", "payload": {"mimeType": "text/html", "body": {"data": enc(html)}}})
    out = provider.fetch_body(object(), "gm-3")["body_text"]
    assert "Sounds good" in out and "Unsubscribe" not in out


def test_an_opt_out_found_on_opening_is_never_lost(r, monkeypatch):
    """Finding 2: the body is stored in the SAME transaction as the
    suppression; if suppressing fails, nothing is kept and opening again
    retries both."""
    ident, pm = incoming(r)
    scan(r, Fetch(error=RuntimeError("down")))
    rid = r.s.execute(text("SELECT id FROM outreach_replies WHERE inbound_email_id = :i"), {"i": ident}).scalar()
    r.s.rollback()
    real = r.replies._suppress

    def broken(*args, **kwargs):
        raise RuntimeError("worker stopped")
    monkeypatch.setattr(r.replies, "_suppress", broken)
    try:
        r.replies.original(r.s, r.b, reply_id=rid, fetch=Fetch({pm: "Please remove me."}))
    except RuntimeError:
        r.s.rollback()
    assert body_of(r, ident) is None
    monkeypatch.setattr(r.replies, "_suppress", real)
    r.replies.original(r.s, r.b, reply_id=rid, fetch=Fetch({pm: "Please remove me."}))
    assert body_of(r, ident) == "Please remove me." and state(r) == "suppressed"


def test_the_classifier_reads_the_whole_reply(r):
    """Code reviews 1 and 2, finding 6: never a part of it."""
    ident, pm = incoming(r)
    seen = []
    scan(r, Fetch({pm: "x" * 5000 + "\nCan you call me on Tuesday?\n" + "y" * 5000}), seen=seen)
    assert seen and "Tuesday" in seen[0]["body"] and len(seen[0]["body"]) > 10000


def test_a_reply_too_long_to_classify_whole_goes_to_the_owner(r):
    ident, pm = incoming(r)
    seen = []
    scan(r, Fetch({pm: "x" * 6500 + "\nCan you call me on Tuesday?\n" + "y" * 6500}), seen=seen)
    assert seen == []
    row = r.s.execute(text("SELECT resolution FROM outreach_replies WHERE inbound_email_id = :i"),
                      {"i": ident}).mappings().one()
    assert row["resolution"] != "pending"


@pytest.mark.parametrize("body", [
    "From: Alex at Example Ltd\nPlease remove me from your list.",
    "Sent from my iPhone\nPlease remove me from your list.",
    "Thanks.\n\nOn Mon, 7 Dec 2026 Synthetic Ltd wrote:\n> A relevant synthetic offer.\n\nActually, please remove me.",
    "-----Original Message-----\nFrom: Synthetic Ltd\nA relevant synthetic offer.\nUnsubscribe: https://example.invalid/u/x\n\nRemove me please.",
])
def test_an_opt_out_anywhere_in_the_senders_own_words_counts(r, body):
    """Code review 2, finding 9: nothing after a signature, a "From:" line or
    a quote is dropped; only quoted lines, our footer and our own wording are."""
    ident, pm = incoming(r)
    scan(r, Fetch({pm: body}), category="interested")
    assert state(r) == "suppressed"


def test_a_copy_of_our_email_without_quote_marks_is_not_an_opt_out(r):
    """Outlook-style history (no '>'): our own wording and footer are ignored,
    even if the template itself says "don't contact"."""
    import hashlib
    import json as _json
    template = {"schema_version": 1, "subject": "Synthetic offer",
                "body": "A relevant synthetic offer.\nIf you'd rather I don't contact you again, just say."}
    raw = _json.dumps(template)
    r.s.execute(text("UPDATE outreach_sequence_steps SET template_text = :t, template_hash = :h"),
                {"t": raw, "h": hashlib.sha256(raw.encode()).hexdigest()})
    r.s.commit()
    ident, pm = incoming(r)
    body = ("Sounds great, what does it cost?\n\nFrom: Synthetic Ltd\nSent: Monday\n"
            "A relevant synthetic offer.\nIf you'd rather I don't contact you again, just say.\n"
            "Sent on behalf of Synthetic Ltd. Source: https://example.invalid/team\n"
            "Unsubscribe: https://example.invalid/unsubscribe/abc")
    scan(r, Fetch({pm: body}), category="interested")
    assert state(r) != "suppressed"


def test_gmail_html_keeps_words_after_the_quote(monkeypatch):
    """Code review 2, finding 10: a bottom-posted opt-out survives."""
    import base64
    from test_out29_reply_body import _gmail
    enc = lambda s: base64.urlsafe_b64encode(s.encode()).decode()  # noqa: E731
    html = '<div class="gmail_quote"><blockquote>Previous offer</blockquote></div><div>Please remove me.</div>'
    provider, _, _ = _gmail(monkeypatch, {"id": "gm-4", "payload": {"mimeType": "text/html", "body": {"data": enc(html)}}})
    out = provider.fetch_body(object(), "gm-4")["body_text"]
    assert "Please remove me." in out and "Previous offer" not in out


def test_two_replies_from_one_person_in_one_scan_are_both_captured(r):
    """Code review 3, finding 12: the first reply's words must never stand in
    for the inbox addresses when the second is read: its opt-out counts now."""
    first, first_pm = incoming(r, ident="first")
    second, second_pm = incoming(r, ident="second")
    r.s.execute(text("UPDATE email_messages SET received_at = :t WHERE id = :i"),
                {"t": "2026-10-23T10:00:00+00:00", "i": first})
    r.s.commit()
    scan(r, Fetch({first_pm: "My email is person@example.invalid. Can you call me?",
                   second_pm: "Please remove me from your list."}))
    assert r.s.execute(text("SELECT count(*) FROM outreach_replies WHERE business_id = :b"), {"b": A}).scalar_one() == 2
    assert state(r) == "suppressed"
