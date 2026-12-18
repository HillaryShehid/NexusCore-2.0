"""Outbound email identity guard: Hilal Shahid and TZHHMsites only."""

from __future__ import annotations

from pathlib import Path

from app.services import agentmail_service
from app.services.email_inbox_store import EmailInboxStore
from app.services.email_service import (
    BUSINESS_EMAIL_NAME,
    EMAIL_WRITING_RULES,
    INBOUND_REPLY_RULES,
    OWNER_EMAIL_NAME,
    draft_prompt,
    email_identity_problems,
    normalize_email_identity,
    parse_draft,
    parse_inbound_reply,
    regenerate_prompt,
    strip_optout_lines,
)
from app.services.quote_intake import (
    QUOTE_REPLY_RULES,
    fallback_quote_reply,
    quote_notification_body,
    quote_reply_prompt,
)
from app.services.researcher import Lead, suggested_email


_OPTOUT_TERMS = ("unsubscribe", "stop sending", "opt out", "opt-out", "reply stop")


def _assert_no_optout(text: str) -> None:
    lowered = text.lower()
    for term in _OPTOUT_TERMS:
        assert term not in lowered, f"{term!r} found in outbound email: {text!r}"


def test_outbound_identity_guard_flags_optout_lines() -> None:
    for line in (
        'If you\'d rather not hear from me again, reply "unsubscribe" and I won\'t email you again.',
        "Reply STOP to stop sending these emails.",
        "You can opt out at any time.",
        "Please reply to opt-out.",
        "Let me know if you want me to stop emailing you.",
    ):
        problems = email_identity_problems("Hi Sam,\n\nThanks.\n\n" + line + "\n\nHilal Shahid\nTZHHMsites")
        assert any("opt-out" in item.lower() for item in problems), line

    assert email_identity_problems("Hi Sam,\n\nThanks for your reply.\n\nHilal Shahid\nTZHHMsites") == []


def test_normalizer_strips_optout_lines_and_keeps_natural_copy() -> None:
    raw = (
        "Hi Sam,\n\n"
        "I build simple websites for local businesses.\n\n"
        'If you\'d rather not hear from me again, reply "unsubscribe" and I won\'t email you again.\n\n'
        "Hilal Shahid\n"
        "TZHHMsites"
    )
    fixed = normalize_email_identity(raw)
    _assert_no_optout(fixed)
    assert "I build simple websites for local businesses." in fixed
    assert fixed.endswith("Hilal Shahid\nTZHHMsites")
    assert email_identity_problems(fixed) == []

    inline = "Thanks for the note. Reply STOP to opt out. I will send ideas tomorrow."
    cleaned = strip_optout_lines(inline)
    _assert_no_optout(cleaned)
    assert cleaned == "Thanks for the note. I will send ideas tomorrow."


def test_drafting_prompts_forbid_optout_lines() -> None:
    for rules in (EMAIL_WRITING_RULES, INBOUND_REPLY_RULES, QUOTE_REPLY_RULES):
        lowered = rules.lower()
        assert "unsubscribe" in lowered
        assert "stop sending" in lowered
        assert "never" in lowered or "do not" in lowered


def test_shared_mailbox_identity_constants() -> None:
    assert OWNER_EMAIL_NAME == "Hilal Shahid"
    assert BUSINESS_EMAIL_NAME == "TZHHMsites"
    assert agentmail_service.AGENTMAIL_FROM_NAME == "Hilal Shahid"
    assert agentmail_service.AGENTMAIL_FROM_EMAIL == "tzhhmsites@agentmail.to"
    assert agentmail_service.AGENTMAIL_INBOX_ID == "tzhhmsites@agentmail.to"


def test_identity_guard_flags_bad_name_and_wrong_business_casing() -> None:
    bad = "Hi Sam,\n\nThanks.\n\nHillaryShehid\ntzhhmsites · Toronto"
    problems = email_identity_problems(bad)
    assert any("HillaryShehid" in item for item in problems)
    assert any("TZHHMsites" in item for item in problems)

    wrong_signature = "Hi Sam,\n\nThanks.\n\nHilal Shahid\ntzhhmsites"
    assert email_identity_problems(wrong_signature)

    good = "Hi Sam,\n\nThanks.\n\nHilal Shahid\nTZHHMsites · Toronto"
    assert email_identity_problems(good) == []


def test_normalize_identity_fixes_text_but_keeps_addresses_and_urls() -> None:
    raw = (
        "Hi Sam,\n\nHillary Shehid at tzhhmsites can help. "
        "Email tzhhmsites@agentmail.to or visit "
        "https://tzhhmsites.hilalinventions.workers.dev/.\n\n"
        "HillaryShehid\ntzhhmsites · Toronto"
    )
    fixed = normalize_email_identity(raw)
    assert "HillaryShehid" not in fixed
    assert "Hillary Shehid" not in fixed
    assert "Hilal Shahid at TZHHMsites can help." in fixed
    assert "tzhhmsites@agentmail.to" in fixed
    assert "https://tzhhmsites.hilalinventions.workers.dev/" in fixed
    assert fixed.endswith("Hilal Shahid\nTZHHMsites · Toronto")
    assert email_identity_problems(fixed) == []


def test_parse_draft_and_inbound_reply_normalize_identity() -> None:
    draft = parse_draft(
        '{"to": "sam@example.com", "subject": "Your tzhhmsites quote", '
        '"body": "Hi Sam,\\n\\nThanks.\\n\\nHillaryShehid\\ntzhhmsites"}',
        instruction="reply to Sam",
    )
    assert draft["subject"] == "Your TZHHMsites quote"
    assert draft["body"].endswith("Hilal Shahid\nTZHHMsites")
    assert email_identity_problems(draft["body"]) == []

    reply = parse_inbound_reply(
        '{"subject": "Re: Your tzhhmsites question", '
        '"body": "Hi Sam,\\n\\nThanks.\\n\\nHillaryShehid\\ntzhhmsites"}',
        recipient="sam@example.com",
        subject="Your tzhhmsites question",
    )
    assert reply["subject"] == "Re: Your TZHHMsites question"
    assert reply["body"].endswith("Hilal Shahid\nTZHHMsites")
    assert email_identity_problems(reply["body"]) == []


def test_drafting_prompts_name_hilal_shahid_and_tzhhmsites() -> None:
    for rules in (EMAIL_WRITING_RULES, INBOUND_REPLY_RULES, QUOTE_REPLY_RULES):
        assert "Hilal Shahid" in rules
        assert "TZHHMsites" in rules
        assert "HillaryShehid" in rules  # explicitly forbidden
        assert "Never" in rules
    assert "NexusCore" in EMAIL_WRITING_RULES
    assert "NexusCore" in INBOUND_REPLY_RULES
    assert "NexusCore" in QUOTE_REPLY_RULES
    assert "Hilal Shahid" in draft_prompt("say hello")
    assert "TZHHMsites" in draft_prompt("say hello")
    assert "Hilal Shahid" in regenerate_prompt("say hello")
    assert "TZHHMsites" in regenerate_prompt("say hello")
    assert "TZHHMsites" in quote_reply_prompt({"name": "Sam"})


def test_templates_sign_hilal_shahid_and_tzhhmsites() -> None:
    quote = {
        "id": "q-1",
        "name": "Sam Lee",
        "email": "sam@example.com",
        "business_name": "Sam's Shop",
        "need": "A simple website.",
        "budget": "",
        "phone": "",
        "created_at": "2026-12-18T00:00:00Z",
    }
    reply = fallback_quote_reply(quote)
    assert reply.endswith("Hilal Shahid\nTZHHMsites · Toronto\n")
    assert "Thanks for reaching out to TZHHMsites" in reply
    assert email_identity_problems(reply) == []

    notification = quote_notification_body(quote)
    assert "New quote request from TZHHMsites" in notification
    assert "Nexus" not in notification
    assert notification.endswith("Hilal Shahid\nTZHHMsites")
    assert email_identity_problems(notification) == []

    lead = Lead(
        name="Maple Bakery",
        website=None,
        phone=None,
        address="12 Main St",
        score=90,
        problems=("No website listed",),
        source="openstreetmap",
    )
    subject, body = suggested_email(lead, "Toronto", "bakeries")
    assert body.endswith("Hilal Shahid\nTZHHMsites")
    _assert_no_optout(subject)
    _assert_no_optout(body)
    assert email_identity_problems(subject) == []
    assert email_identity_problems(body) == []


def test_parse_and_templates_strip_any_optout_line() -> None:
    bad = 'Hi Sam,\n\nThanks.\n\nReply "unsubscribe" to stop sending.\n\nHillaryShehid\ntzhhmsites'
    draft = parse_draft(
        '{"to": "sam@example.com", "subject": "Hello", "body": "' + bad.replace('"', '\\"').replace("\n", "\\n") + '"}',
        instruction="say hello",
    )
    _assert_no_optout(draft["body"])
    assert draft["body"].endswith("Hilal Shahid\nTZHHMsites")
    assert email_identity_problems(draft["body"]) == []

    reply = parse_inbound_reply(
        '{"subject": "Re: Hello", "body": "' + bad.replace('"', '\\"').replace("\n", "\\n") + '"}',
        recipient="sam@example.com",
        subject="Hello",
    )
    _assert_no_optout(reply["body"])
    assert reply["body"].endswith("Hilal Shahid\nTZHHMsites")

    quote = {
        "id": "q-2",
        "name": "Sam Lee",
        "email": "sam@example.com",
        "business_name": "Sam's Shop",
        "need": "A simple website.",
        "budget": "",
        "phone": "",
        "created_at": "2026-12-18T00:00:00Z",
    }
    _assert_no_optout(fallback_quote_reply(quote))
    _assert_no_optout(quote_notification_body(quote))


def test_agentmail_transport_normalizes_subject_body_and_display_name(
    monkeypatch,
) -> None:
    calls: list[dict] = []

    def fake_request(method, path, *, api_key, json=None, params=None, timeout=None):
        calls.append({"method": method, "path": path, "json": json})
        if path.endswith("/messages/send"):
            return {"message_id": "msg-1", "thread_id": "thr-1"}
        if path.endswith("/reply"):
            return {"message_id": "msg-2", "thread_id": "thr-1"}
        return {"inbox_id": "tzhhmsites@agentmail.to", "display_name": "Hilal Shahid"}

    monkeypatch.setattr(agentmail_service, "_request", fake_request)

    agentmail_service.send_message(
        recipients=["sam@example.com"],
        subject="Your tzhhmsites quote",
        body=(
            "Hi Sam,\n\nThanks.\n\nReply STOP to opt out.\n\n"
            "HillaryShehid\ntzhhmsites"
        ),
        api_key="am_test_key_123456",
    )
    agentmail_service.reply_to_message(
        message_id="in-1",
        body=(
            "Hi Sam,\n\nThanks.\n\nReply \"unsubscribe\" to stop sending.\n\n"
            "HillaryShehid\ntzhhmsites"
        ),
        api_key="am_test_key_123456",
    )
    agentmail_service.update_inbox_display_name(api_key="am_test_key_123456")

    send_payload = calls[0]["json"]
    assert send_payload["subject"] == "Your TZHHMsites quote"
    assert send_payload["text"].endswith("Hilal Shahid\nTZHHMsites")
    _assert_no_optout(send_payload["text"])
    assert email_identity_problems(send_payload["text"]) == []

    reply_payload = calls[1]["json"]
    assert reply_payload["text"].endswith("Hilal Shahid\nTZHHMsites")
    _assert_no_optout(reply_payload["text"])
    assert email_identity_problems(reply_payload["text"]) == []

    assert calls[2]["method"] == "PATCH"
    assert calls[2]["path"] == "/inboxes/tzhhmsites@agentmail.to"
    assert calls[2]["json"] == {"display_name": "Hilal Shahid"}


def test_recorded_outbound_inbox_message_uses_owner_name(tmp_path: Path) -> None:
    store = EmailInboxStore(tmp_path / "identity.db")
    store.record_outbound(
        thread_id="thr-1",
        message_id="out-1",
        from_email="tzhhmsites@agentmail.to",
        to=["sam@example.com"],
        subject="Your quote",
        body="Hi Sam",
    )
    message = store.get_message("out-1")
    assert message is not None
    assert message["from_name"] == "Hilal Shahid"
