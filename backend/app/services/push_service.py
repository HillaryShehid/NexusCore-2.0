"""Web Push delivery for due reminders and autonomous Nexus notices.

Push is optional. It is enabled only when all three VAPID values are present and
the subject is a mailto: address or an https:// URL. A missing setting never
stops reminders or notices: the in-page notification and Nexus activity list
remain the fallback.
"""

from __future__ import annotations

import json
import logging
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlencode

from pywebpush import WebPushException, webpush

from app.core.config import settings
from app.services.push_store import PushStore

logger = logging.getLogger(__name__)

PUSH_TTL_SECONDS = 86_400
PUSH_TIMEOUT_SECONDS = 10.0
EXPIRED_STATUS_CODES = {404, 410}


def _vapid_values() -> tuple[str, str, str]:
    return (
        (settings.vapid_public_key or "").strip(),
        (settings.vapid_private_key or "").strip(),
        (settings.vapid_subject or "").strip(),
    )


def push_enabled() -> bool:
    public_key, private_key, subject = _vapid_values()
    if not public_key or not private_key or not subject:
        return False
    return subject.startswith("mailto:") or subject.startswith("https://")


def public_push_key() -> str | None:
    public_key, _, _ = _vapid_values()
    return public_key if push_enabled() else None


def _payload(reminder: dict[str, Any]) -> dict[str, Any]:
    text = str(reminder.get("content") or f"Reminder: {reminder.get('text', '')}")
    conversation_id = str(reminder.get("conversation_id") or "")
    message_id = reminder.get("message_id")
    query: dict[str, str] = {"reminder": "1"}
    if conversation_id:
        query["conversation"] = conversation_id
    if message_id is not None:
        query["message"] = str(message_id)

    return {
        "title": "Nexus reminder",
        "body": text,
        "text": text,
        "conversation_id": conversation_id,
        "message_id": message_id,
        "reminder_id": reminder.get("id"),
        "url": f"/?{urlencode(query)}",
        "tag": f"nexus-reminder-{reminder.get('message_id') or reminder.get('id', 'due')}",
        "icon": "/icons/icon-192.png",
        "badge": "/icons/icon-192.png",
        "requireInteraction": True,
        "vibrate": [500, 250, 500, 250, 500],
        "silent": False,
        "renotify": True,
        "timestamp": int(datetime.now(timezone.utc).timestamp() * 1000),
    }


def _notice_payload(notice: dict[str, Any]) -> dict[str, Any]:
    priority = str(notice.get("priority") or "normal")
    urgent = priority == "urgent"
    title = str(notice.get("title") or "Nexus")
    body = str(notice.get("body") or title)
    url = str(notice.get("action_url") or "/")
    return {
        "title": title,
        "body": body,
        "text": body,
        "notice_id": notice.get("id"),
        "priority": priority,
        "url": url,
        "tag": f"nexus-notice-{notice.get('id', 'new')}",
        "icon": "/icons/icon-192.png",
        "badge": "/icons/icon-192.png",
        "requireInteraction": urgent,
        "vibrate": [400, 200, 400] if urgent else [200],
        "silent": False,
        # Only an urgent failure may re-alert on the phone. A routine notice
        # must not ring again or stay pinned on screen.
        "renotify": urgent,
        "timestamp": int(datetime.now(timezone.utc).timestamp() * 1000),
    }


class PushService:
    def __init__(self, path: str | Path) -> None:
        self.store = PushStore(path)

    @property
    def enabled(self) -> bool:
        return push_enabled()

    def _send(self, user_id: str, payload: dict[str, Any], *, urgency: str) -> int:
        if not self.enabled or not user_id:
            return 0

        subscriptions = self.store.list_for_user(user_id)
        if not subscriptions:
            return 0

        _, private_key, subject = _vapid_values()
        data = json.dumps(payload, ensure_ascii=False)
        sent = 0
        for subscription in subscriptions:
            endpoint = str(subscription["endpoint"])
            try:
                webpush(
                    subscription_info={
                        "endpoint": endpoint,
                        "keys": {
                            "p256dh": subscription["p256dh"],
                            "auth": subscription["auth"],
                        },
                    },
                    data=data,
                    vapid_private_key=private_key,
                    vapid_claims={"sub": subject},
                    ttl=PUSH_TTL_SECONDS,
                    timeout=PUSH_TIMEOUT_SECONDS,
                    headers={"Urgency": urgency},
                )
                sent += 1
            except WebPushException as exc:
                response = getattr(exc, "response", None)
                status = getattr(response, "status_code", None)
                if status in EXPIRED_STATUS_CODES:
                    try:
                        self.store.delete_expired(endpoint, user_id)
                    except Exception:  # noqa: BLE001 - cleanup must not stop delivery
                        logger.exception("Could not remove an expired push subscription.")
                    logger.info(
                        "Removed expired push subscription for user %s (status %s).",
                        user_id,
                        status,
                    )
                else:
                    logger.warning(
                        "Push delivery failed for user %s (status %s): %s",
                        user_id,
                        status,
                        exc,
                    )
            except Exception:  # noqa: BLE001 - one bad endpoint must not stop others
                logger.exception("Push delivery failed for user %s.", user_id)
        return sent

    def send_reminder(self, reminder: dict[str, Any]) -> int:
        """Send one reminder to every subscription owned by its user."""
        if not self.enabled:
            return 0
        return self._send(str(reminder.get("user_id") or ""), _payload(reminder), urgency="high")

    def send_notice(self, notice: dict[str, Any]) -> int:
        """Send one Nexus notice, urgent for failures and low for routine items."""
        if not self.enabled:
            return 0
        priority = str(notice.get("priority") or "normal")
        urgency = "high" if priority == "urgent" else "low"
        return self._send(
            str(notice.get("user_id") or ""),
            _notice_payload(notice),
            urgency=urgency,
        )
