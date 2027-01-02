"""Owner API and public webhooks for the AI voice receptionist.

Fifth client add-on. A connected phone provider (Twilio Voice first, Telnyx
second) posts real inbound calls to the public webhooks. The receptionist
greets the caller, answers only from the client's saved business info, offers
real open booking slots and saves a real appointment to the owner's bookings
list. Anything unclear, urgent or off-script is handed to a person. With no
phone provider settings, the owner page says "not connected yet" and webhooks
refuse to answer.
"""

from __future__ import annotations

import logging
import os
import re
import sqlite3
from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, Field

from app.api.auth import AuthUser, get_current_user
from app.api.client_addons import (
    BOOKING_WORDS,
    HUMAN_WORDS,
    _chat_reply,
    _require_owner,
    _site_text,
    get_client_addons_store,
)
from app.services import telephony, voice_tts
from app.services.client_addons_store import (
    DEFAULT_BOOKING_RULES,
    RECEPTIONIST_VOICES,
    ClientAddonsStore,
)

logger = logging.getLogger("nexuscore.voice_receptionist")

router = APIRouter(prefix="/client-addons/voice", tags=["client-addons-voice"])
public_router = APIRouter(prefix="/addons/voice", tags=["client-addons-voice-public"])

URGENT_WORDS = re.compile(
    r"\b(emergency|urgent|fire|flood|gas leak|smoke|police|ambulance|hospital|"
    r"hurt|injured|injury|danger|dangerous|no heat|outage|sue|lawsuit|lawyer|"
    r"attorney|chargeback|fraud|scam|threat)\b",
    re.IGNORECASE,
)
XML_MEDIA_TYPE = "application/xml"


def _no_store(response: Response) -> None:
    response.headers["Cache-Control"] = "no-store"


router.dependencies.append(Depends(_no_store))


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _raw_request(request: Request) -> Any:
    async def read() -> dict[str, Any]:
        raw = await request.body()
        return telephony.decode_payload(raw, request.headers.get("content-type", ""))

    return read


# ------------------------------------------------------------ owner helpers
def default_greeting(name: str) -> str:
    business = name or "the business"
    return (
        f"Thank you for calling {business}. How can I help you today? "
        "You can ask a question or book an appointment."
    )


def _merged_settings(
    store: ClientAddonsStore, client: dict[str, Any]
) -> dict[str, Any]:
    saved = (
        store.get_receptionist(str(client["id"]), str(client.get("user_id") or ""))
        or {}
    )
    name = str(client.get("name") or "the business")
    return {
        "client_id": client["id"],
        "client_name": name,
        "enabled": bool(saved.get("enabled")),
        "greeting": str(saved.get("greeting") or "") or default_greeting(name),
        "booking_rules": str(saved.get("booking_rules") or "") or DEFAULT_BOOKING_RULES,
        "voice_provider": str(saved.get("voice_provider") or ""),
        "updated_at": saved.get("updated_at"),
    }


def _public_backend_url() -> str:
    return os.environ.get("NEXUS_PUBLIC_BACKEND_URL", "").strip().rstrip("/")


# --------------------------------------------------------------- owner API
class ReceptionistIn(BaseModel):
    enabled: bool = False
    greeting: str | None = Field(default=None, max_length=600)
    booking_rules: str | None = Field(default=None, max_length=1000)
    voice_provider: str | None = Field(default=None, max_length=40)


@router.get("")
def voice_overview(
    request: Request,
    user: AuthUser = Depends(get_current_user),
    store: ClientAddonsStore = Depends(get_client_addons_store),
) -> dict[str, Any]:
    _require_owner(user)
    clients = store.list_clients(user.id)
    names = {client["id"]: str(client.get("name") or "") for client in clients}
    calls = store.list_calls(user.id)
    for call in calls:
        call["client_name"] = names.get(call.get("client_id", ""), "Removed client")
        call.pop("transcript_json", None)
        call.pop("state_json", None)
    merged_settings = [_merged_settings(store, client) for client in clients]
    chosen = next(
        (
            item["voice_provider"]
            for item in merged_settings
            if item.get("voice_provider") == "omnivoice"
        ),
        "",
    )
    return {
        "telephony": telephony.provider_state(),
        "voice": voice_tts.voice_state(
            path=getattr(request.app.state, "database_path", None),
            user_id=user.id,
            provider=chosen or None,
        ),
        "public_backend_url": _public_backend_url(),
        "settings": merged_settings,
        "calls": calls,
    }


@router.put("/clients/{client_id}")
def save_receptionist(
    client_id: str,
    payload: ReceptionistIn,
    user: AuthUser = Depends(get_current_user),
    store: ClientAddonsStore = Depends(get_client_addons_store),
) -> dict[str, Any]:
    _require_owner(user)
    client = store.get_client(client_id, user.id)
    if client is None:
        raise HTTPException(status_code=404, detail="That client is not in your account.")
    if payload.voice_provider is not None:
        voice = payload.voice_provider.strip().lower()
        if voice not in RECEPTIONIST_VOICES:
            raise HTTPException(status_code=422, detail="That voice provider is not allowed.")
    try:
        store.upsert_receptionist(
            client,
            enabled=payload.enabled,
            greeting=payload.greeting,
            booking_rules=payload.booking_rules,
            voice_provider=payload.voice_provider,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return _merged_settings(store, client)


# ------------------------------------------------------------ call brain
def _slot_part_matches(part: str, tokens: list[str]) -> bool:
    if part in tokens:
        return True
    if ":" in part:
        hour = part.split(":")[0]
        if hour in tokens:
            return True
    if len(part) >= 3:
        return any(
            len(token) >= 3
            and (token.startswith(part[:3]) or part.startswith(token[:3]))
            for token in tokens
        )
    return False


def _match_slot(message: str, slots: list[str]) -> str | None:
    """Match a caller's words to one real open slot, or return None."""
    tokens = re.findall(r"[a-z0-9:]+", (message or "").lower())
    for slot in slots:
        parts = [part for part in re.findall(r"[a-z0-9:]+", slot.lower()) if len(part) > 1]
        if parts and all(_slot_part_matches(part, tokens) for part in parts):
            return slot
    return None


def _clean_caller_name(text: str) -> str:
    value = re.sub(
        r"^(my name is|it's|it is|i am|i'm|this is)\s+",
        "",
        (text or "").strip(),
        flags=re.IGNORECASE,
    )
    value = re.sub(r"[^A-Za-z0-9 .'-]", "", value).strip(" .'-")
    if (
        not value
        or len(value) > 80
        or len(value.split()) > 6
        or BOOKING_WORDS.search(value)
        or HUMAN_WORDS.search(value)
    ):
        return ""
    return " ".join(value.split())


def _turn(
    store: ClientAddonsStore,
    client: dict[str, Any],
    settings: dict[str, Any],
    slots: list[str],
    session: dict[str, Any],
    message: str,
    caller_number: str,
) -> dict[str, Any]:
    """One caller turn. Saves a booking only through the store, never in words only."""
    text = " ".join((message or "").split())[:1000]
    name = str(client.get("name") or "the business")
    lower = text.lower()
    session = dict(session or {})

    if not text:
        count = int(session.get("empty_count") or 0) + 1
        if count >= 2:
            return {
                "reply": "I did not receive an answer. Please call back when you can. Goodbye.",
                "outcome": "missed",
                "action": "No speech was received.",
                "final": True,
                "state": {},
            }
        return {
            "reply": "Sorry, I did not catch that. How can I help you?",
            "outcome": "in_progress",
            "action": "Did not catch speech and asked again.",
            "final": False,
            "state": {"empty_count": count},
        }
    session.pop("empty_count", None)

    if URGENT_WORDS.search(lower):
        return {
            "reply": f"This sounds urgent. I am handing this call to a person from {name}. They will call you back. Goodbye.",
            "outcome": "asked_for_human",
            "action": "Handed off an urgent call to a person.",
            "final": True,
            "state": {},
        }

    if HUMAN_WORDS.search(lower):
        callback = f" at {caller_number}" if caller_number else ""
        return {
            "reply": f"I will ask a person from {name} to call you back{callback}. Goodbye.",
            "outcome": "asked_for_human",
            "action": "Caller asked for a person. Handed off to a person.",
            "final": True,
            "state": {},
        }

    # Step 2 of a real booking: the slot is chosen and we asked for a name.
    if session.get("stage") == "awaiting_name" and session.get("slot"):
        slot = str(session["slot"])
        caller_name = _clean_caller_name(text)
        if not caller_name:
            return {
                "reply": "Please tell me the name for the booking.",
                "outcome": "in_progress",
                "action": "Asked again for the caller's name.",
                "final": False,
                "state": session,
            }
        try:
            booking = store.create_booking(
                client,
                customer_name=caller_name,
                slot=slot,
                customer_phone=caller_number,
                notes="Booked by the AI voice receptionist on a phone call.",
            )
        except ValueError as exc:
            return {
                "reply": f"I could not save that appointment: {exc} I will ask a person from {name} to call you back. Goodbye.",
                "outcome": "asked_for_human",
                "action": "Booking was not saved. Handed off to a person.",
                "final": True,
                "state": {},
            }
        return {
            "reply": f"Thank you, {caller_name}. Your appointment is booked for {booking['slot']}. You are all set. Goodbye.",
            "outcome": "booked",
            "action": f"Booked {booking['slot']} for {caller_name} at {caller_number or 'the caller number'}.",
            "final": True,
            "state": {},
        }

    booking_intent = bool(BOOKING_WORDS.search(lower))
    matched = _match_slot(text, slots) if slots else None
    if matched and (booking_intent or session.get("stage") == "awaiting_slot"):
        session = {"stage": "awaiting_name", "slot": matched}
        return {
            "reply": f"I can book {matched} with {name}. What name should I put on the booking?",
            "outcome": "in_progress",
            "action": f"Chose the open slot {matched} and asked for the caller's name.",
            "final": False,
            "state": session,
        }

    if booking_intent:
        if not slots:
            return {
                "reply": f"No booking times are open right now. I will ask a person from {name} to call you back. Goodbye.",
                "outcome": "asked_for_human",
                "action": "No open booking slots. Handed off to a person.",
                "final": True,
                "state": {},
            }
        listed = ", ".join(slots[:6])
        return {
            "reply": f"I can help with that. The open times are: {listed}. Which one works for you?",
            "outcome": "in_progress",
            "action": "Listed the real open booking slots.",
            "final": False,
            "state": {"stage": "awaiting_slot"},
        }

    if session.get("stage") == "awaiting_slot" and slots:
        listed = ", ".join(slots[:6])
        return {
            "reply": f"I did not catch a time. The open times are: {listed}. Which one works for you?",
            "outcome": "in_progress",
            "action": "Asked again for a real open slot.",
            "final": False,
            "state": {"stage": "awaiting_slot"},
        }

    result = _chat_reply(client, text, _site_text(store, client), slots)
    if result.get("needs_human"):
        return {
            "reply": str(result["reply"]) + " Goodbye.",
            "outcome": "asked_for_human",
            "action": "Handed off to a person because the caller needed help beyond the saved info.",
            "final": True,
            "state": {},
        }
    reply = str(result.get("reply") or "").replace(
        f"From the {name} website:", f"Here is what {name} says:"
    )
    return {
        "reply": reply,
        "outcome": "in_progress",
        "action": "Answered from saved business info.",
        "final": False,
        "state": {},
    }


# ------------------------------------------------------------ public hooks
def _require_connected() -> tuple[dict[str, Any], telephony.TelephonyAdapter]:
    state = telephony.provider_state()
    if not state["connected"]:
        raise HTTPException(status_code=503, detail=state["message"])
    try:
        adapter = telephony.get_adapter()
    except telephony.TelephonyNotConnected as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    return state, adapter


def _xml(content: str) -> Response:
    return Response(content=content, media_type=XML_MEDIA_TYPE)


def _client_for_key(store: ClientAddonsStore, key: str) -> dict[str, Any]:
    client = store.get_client_by_key(key)
    if client is None:
        raise HTTPException(status_code=404, detail="That receptionist link is not active.")
    return client


@public_router.post("/{key}/incoming")
async def voice_incoming(
    key: str,
    request: Request,
    store: ClientAddonsStore = Depends(get_client_addons_store),
) -> Response:
    _require_connected()
    adapter = telephony.get_adapter()
    try:
        telephony.verify_webhook(request, await request.body(), adapter.name)
    except telephony.TelephonyWebhookError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc
    payload = await _raw_request(request)()
    client = await run_in_threadpool(_client_for_key, store, key)
    try:
        info = adapter.parse_inbound(payload)
    except telephony.TelephonyProviderError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    call_status = info.get("call_status") or "ringing"
    if call_status in telephony.MISSED_STATUSES:
        existing = await run_in_threadpool(store.get_call_by_sid, info["call_id"]) if info["call_id"] else None
        if existing is None and info["call_id"]:
            outcome = "failed" if call_status == "failed" else "missed"
            try:
                await run_in_threadpool(store.create_call, 
                    client,
                    provider=adapter.name,
                    call_sid=info["call_id"],
                    caller_number=info["caller_number"],
                    to_number=info["to_number"],
                    outcome=outcome,
                    status="completed",
                    action_text=f"Call ended before the receptionist answered ({call_status}).",
                    ended_at=_now(),
                    error="The phone provider reported a failed call." if outcome == "failed" else "",
                )
            except sqlite3.IntegrityError:
                pass
        return _xml(adapter.hang_up())

    existing = await run_in_threadpool(store.get_call_by_sid, info["call_id"]) if info["call_id"] else None
    if existing is not None:
        if existing.get("status") == "completed":
            return _xml(adapter.hang_up())
        settings = await run_in_threadpool(_merged_settings, store, client)
        return _xml(adapter.collect_speech(settings["greeting"], key))

    settings = await run_in_threadpool(_merged_settings, store, client)
    if not settings["enabled"]:
        await run_in_threadpool(store.create_call, 
            client,
            provider=adapter.name,
            call_sid=info["call_id"],
            caller_number=info["caller_number"],
            to_number=info["to_number"],
            outcome="missed",
            status="completed",
            action_text="Receptionist is off for this client. The call was not answered.",
            ended_at=_now(),
        )
        return _xml(adapter.hang_up())

    greeting = settings["greeting"]
    try:
        await run_in_threadpool(store.create_call, 
            client,
            provider=adapter.name,
            call_sid=info["call_id"],
            caller_number=info["caller_number"],
            to_number=info["to_number"],
            outcome="in_progress",
            status="in_progress",
            action_text="Answered with the greeting and listened for the caller.",
            transcript=[{"role": "receptionist", "text": greeting}],
            state={},
        )
    except sqlite3.IntegrityError:
        pass
    return _xml(adapter.answer_call(greeting, key))


@public_router.post("/{key}/speech")
async def voice_speech(
    key: str,
    request: Request,
    store: ClientAddonsStore = Depends(get_client_addons_store),
) -> Response:
    _require_connected()
    adapter = telephony.get_adapter()
    try:
        telephony.verify_webhook(request, await request.body(), adapter.name)
    except telephony.TelephonyWebhookError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc
    payload = await _raw_request(request)()
    client = await run_in_threadpool(_client_for_key, store, key)
    info = adapter.parse_inbound(payload)
    call = await run_in_threadpool(store.get_call_by_sid, info["call_id"]) if info["call_id"] else None
    if call is None:
        raise HTTPException(status_code=404, detail="That call is not in the call log.")
    if call.get("status") == "completed":
        return _xml(adapter.hang_up())

    spoken = adapter.parse_speech(payload)
    caller_number = info.get("caller_number") or str(call.get("caller_number") or "")
    transcript = list(call.get("transcript") or [])
    if spoken:
        transcript.append({"role": "caller", "text": spoken})
    settings = await run_in_threadpool(_merged_settings, store, client)
    slots = await run_in_threadpool(store.available_slots, client)
    try:
        turn = await run_in_threadpool(
            _turn,
            store,
            client,
            settings,
            slots,
            dict(call.get("state") or {}),
            spoken,
            caller_number,
        )
    except Exception as exc:  # noqa: BLE001 - keep the call log honest
        logger.exception("Voice receptionist turn failed")
        line = "Sorry, something went wrong on this call. Please call back. Goodbye."
        transcript.append({"role": "receptionist", "text": line})
        await run_in_threadpool(store.update_call, 
            call["id"],
            user_id=call["user_id"],
            outcome="failed",
            status="completed",
            ended_at=_now(),
            transcript=transcript,
            action_text="The receptionist hit an error during the call.",
            error=str(exc)[:400],
        )
        return _xml(adapter.hang_up(line))

    transcript.append({"role": "receptionist", "text": turn["reply"]})
    final = bool(turn["final"])
    updates: dict[str, Any] = {
        "transcript": transcript,
        "state": turn["state"],
        "action_text": turn["action"],
        "outcome": turn["outcome"] if final else "in_progress",
        "status": "completed" if final else "in_progress",
    }
    if final:
        updates["ended_at"] = _now()
    await run_in_threadpool(store.update_call, call["id"], user_id=call["user_id"], **updates)
    if final:
        return _xml(adapter.hang_up(turn["reply"]))
    return _xml(adapter.collect_speech(turn["reply"], key))


@public_router.post("/{key}/status")
async def voice_status(
    key: str,
    request: Request,
    store: ClientAddonsStore = Depends(get_client_addons_store),
) -> dict[str, Any]:
    _require_connected()
    adapter = telephony.get_adapter()
    try:
        telephony.verify_webhook(request, await request.body(), adapter.name)
    except telephony.TelephonyWebhookError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc
    payload = await _raw_request(request)()
    client = await run_in_threadpool(_client_for_key, store, key)
    info = adapter.parse_inbound(payload)
    call_status = info.get("call_status") or ""
    call = await run_in_threadpool(store.get_call_by_sid, info["call_id"]) if info["call_id"] else None
    now = _now()
    if call is None:
        if call_status in telephony.MISSED_STATUSES or call_status in {"completed", "hangup"}:
            outcome = "failed" if call_status == "failed" else "missed"
            try:
                await run_in_threadpool(store.create_call, 
                    client,
                    provider=adapter.name,
                    call_sid=info["call_id"],
                    caller_number=info["caller_number"],
                    to_number=info["to_number"],
                    outcome=outcome,
                    status="completed",
                    action_text="Call ended without reaching the receptionist.",
                    ended_at=now,
                    error="The phone provider reported a failed call." if outcome == "failed" else "",
                )
            except sqlite3.IntegrityError:
                pass
            return {"ok": True, "logged": True}
        return {"ok": True, "logged": False}

    if call.get("status") == "completed":
        if not call.get("ended_at"):
            await run_in_threadpool(store.update_call, call["id"], user_id=call["user_id"], ended_at=now)
        return {"ok": True, "logged": True}

    if call_status == "failed":
        await run_in_threadpool(store.update_call, 
            call["id"],
            user_id=call["user_id"],
            outcome="failed",
            status="completed",
            ended_at=now,
            action_text="The phone provider reported a failed call.",
            error="The phone provider reported a failed call.",
        )
        return {"ok": True, "logged": True}

    if call_status == "" or call_status in telephony.MISSED_STATUSES or call_status in {
        "completed",
        "hangup",
        "hangup.completed",
    }:
        transcript = list(call.get("transcript") or [])
        has_caller = any(
            item.get("role") == "caller" and str(item.get("text") or "").strip()
            for item in transcript
        )
        if call.get("action_text") and call.get("action_text") != "Answered with the greeting and listened for the caller.":
            action = str(call["action_text"])
        else:
            action = (
                "Call ended after the conversation."
                if has_caller
                else "Caller hung up before speaking."
            )
        await run_in_threadpool(store.update_call, 
            call["id"],
            user_id=call["user_id"],
            outcome="info_given" if has_caller else "missed",
            status="completed",
            ended_at=now,
            action_text=action,
        )
    return {"ok": True, "logged": True}
