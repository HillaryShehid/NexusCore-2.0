"""ComfyUI: real image generation through the owner's GPU server.

ComfyUI needs a GPU, so Nexus cannot host it. This module sends the saved
editable workflow template to the ComfyUI /prompt API, then fetches the finished
image from /view. When no URL is set or the server does not answer, it falls
back to the existing free Pollinations pipeline (then AI Horde) and says which
one produced the image.
"""

from __future__ import annotations

import copy
import json
import random
import time
import uuid
from pathlib import Path
from typing import Any

import httpx

from app.services import image_generation, selfhosted

TOOL = "comfyui"
ENV_URL = "COMFYUI_URL"
ENV_KEY = "COMFYUI_API_KEY"
GPU_NOTE = "ComfyUI needs your machine or a GPU host. Nexus cannot host it."
WORKFLOW_FILE = Path(__file__).with_name("comfy_workflow.json")
DEFAULT_NEGATIVE = "blurry, low quality, watermark, text, extra fingers"
POLL_SECONDS = 0.4
MAX_WAIT_SECONDS = 55.0


class ComfyError(RuntimeError):
    """ComfyUI could not produce an image. The message is safe to show."""


def config(path: Any, user_id: str) -> dict[str, Any]:
    return selfhosted.load_config(path, user_id, TOOL, env_url=ENV_URL, env_key=ENV_KEY)


def save(path: Any, user_id: str, *, url: Any = "", api_key: Any = None) -> dict[str, Any]:
    selfhosted.save_config(path, user_id, TOOL, url=url, api_key=api_key)
    return status(path, user_id)


def status(path: Any, user_id: str, *, check: bool = True) -> dict[str, Any]:
    cfg = config(path, user_id)
    url = cfg["url"]
    if not url:
        health = {
            "state": "not_set",
            "reachable": False,
            "http_status": None,
            "checked_url": "",
            "message": (
                "No ComfyUI URL is set. It needs your machine or a GPU host. "
                "Images use the free Pollinations pipeline until then."
            ),
        }
    elif check:
        health = selfhosted.health_check(url, cfg["api_key"], health_path="/system_stats")
    else:
        health = {
            "state": "unchecked",
            "reachable": False,
            "http_status": None,
            "checked_url": "",
            "message": "Not checked yet. Press Check connection.",
        }
    return {
        "tool": TOOL,
        "label": "ComfyUI",
        "url": url,
        "key_set": cfg["key_set"],
        "source": cfg["source"],
        "state": health["state"],
        "connected": health["state"] == "connected",
        "reachable": bool(health["reachable"]),
        "http_status": health["http_status"],
        "checked_url": health.get("checked_url") or "",
        "message": health["message"],
        "gpu_note": GPU_NOTE,
        "fallback": "free Pollinations pipeline (then AI Horde)",
        "workflow": WORKFLOW_FILE.name,
        "workflow_note": (
            f"Workflow template: backend/app/services/{WORKFLOW_FILE.name}. "
            "Edit the checkpoint name, steps or size there to match your ComfyUI server."
        ),
    }


def load_workflow() -> dict[str, Any]:
    """Read the editable workflow template file."""
    try:
        data = json.loads(WORKFLOW_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ComfyError(f"The ComfyUI workflow template could not be read: {exc.__class__.__name__}.") from exc
    if not isinstance(data, dict) or not data:
        raise ComfyError("The ComfyUI workflow template is empty.")
    return data


def _fill(value: Any, replacements: dict[str, Any]) -> Any:
    if isinstance(value, dict):
        return {key: _fill(item, replacements) for key, item in value.items()}
    if isinstance(value, list):
        return [_fill(item, replacements) for item in value]
    if isinstance(value, str):
        if value in replacements and not isinstance(replacements[value], str):
            return replacements[value]
        for token, replacement in replacements.items():
            if token in value:
                value = value.replace(token, str(replacement))
        return value
    return value


def build_prompt_workflow(
    prompt: str,
    *,
    negative: str = "",
    width: int = 1024,
    height: int = 1024,
    seed: int | None = None,
) -> dict[str, Any]:
    """Fill the editable template with this request's real values."""
    safe_width = max(256, min(2048, int(width or 1024)))
    safe_height = max(256, min(2048, int(height or 1024)))
    actual_seed = int(seed if seed is not None else random.randint(1, 2_147_483_647))
    replacements: dict[str, Any] = {
        "__PROMPT__": " ".join(str(prompt or "").split())[:1200],
        "__NEGATIVE__": " ".join(str(negative or DEFAULT_NEGATIVE).split())[:600],
        "__WIDTH__": int(safe_width),
        "__HEIGHT__": int(safe_height),
        "__SEED__": actual_seed,
    }
    return _fill(copy.deepcopy(load_workflow()), replacements)


def _extract_images(history: dict[str, Any], prompt_id: str) -> list[dict[str, Any]]:
    entry = history.get(prompt_id) if isinstance(history.get(prompt_id), dict) else None
    if entry is None and isinstance(history.get("outputs"), dict):
        entry = history
    outputs = (entry or {}).get("outputs") if isinstance(entry, dict) else None
    found: list[dict[str, Any]] = []
    if isinstance(outputs, dict):
        for node_output in outputs.values():
            if not isinstance(node_output, dict):
                continue
            for image in node_output.get("images") or []:
                if isinstance(image, dict) and image.get("filename"):
                    found.append(image)
    return found


def _generate_comfy(
    url: str,
    api_key: str,
    prompt: str,
    *,
    negative: str = "",
    width: int = 1024,
    height: int = 1024,
    seed: int | None = None,
    timeout: float = 60.0,
) -> tuple[bytes, str, dict[str, Any]]:
    base = url.rstrip("/")
    headers = selfhosted.auth_headers(api_key)
    headers["Content-Type"] = "application/json"
    workflow = build_prompt_workflow(
        prompt, negative=negative, width=width, height=height, seed=seed
    )
    body = {"prompt": workflow, "client_id": f"nexuscore-{uuid.uuid4().hex[:12]}"}
    try:
        response = httpx.post(
            f"{base}/prompt",
            json=body,
            headers=headers,
            timeout=min(timeout, 30.0),
        )
    except httpx.TimeoutException as exc:
        raise ComfyError(f"ComfyUI at {url} did not answer the /prompt call in time.") from exc
    except httpx.HTTPError as exc:
        raise ComfyError(f"Could not reach ComfyUI at {url}: {exc.__class__.__name__}.") from exc
    if response.status_code >= 400:
        detail = ""
        try:
            payload = response.json()
            detail = str(payload.get("error") or payload.get("node_errors") or "")[:180]
        except ValueError:
            detail = response.text[:180]
        raise ComfyError(
            f"ComfyUI answered /prompt with status {response.status_code}"
            + (f": {detail}" if detail else ".")
        )
    try:
        data = response.json()
    except ValueError as exc:
        raise ComfyError("ComfyUI /prompt did not return JSON.") from exc
    prompt_id = str(data.get("prompt_id") or "").strip()
    if not prompt_id:
        raise ComfyError("ComfyUI /prompt returned no prompt_id.")
    deadline = time.monotonic() + max(5.0, timeout)
    images: list[dict[str, Any]] = []
    while time.monotonic() < deadline:
        try:
            poll = httpx.get(
                f"{base}/history/{prompt_id}",
                headers=selfhosted.auth_headers(api_key),
                timeout=10.0,
            )
        except httpx.HTTPError:
            poll = None
        if poll is not None and poll.status_code < 400:
            try:
                history = poll.json()
            except ValueError:
                history = {}
            if isinstance(history, dict):
                images = _extract_images(history, prompt_id)
                if images:
                    break
        time.sleep(POLL_SECONDS)
    if not images:
        raise ComfyError("ComfyUI finished without returning an image before the wait ran out.")
    image = images[0]
    params = {
        "filename": str(image.get("filename") or ""),
        "subfolder": str(image.get("subfolder") or ""),
        "type": str(image.get("type") or "output"),
    }
    try:
        fetched = httpx.get(
            f"{base}/view",
            params=params,
            headers=selfhosted.auth_headers(api_key),
            timeout=30.0,
        )
    except httpx.HTTPError as exc:
        raise ComfyError(f"ComfyUI /view failed: {exc.__class__.__name__}.") from exc
    if fetched.status_code >= 400:
        raise ComfyError(f"ComfyUI /view answered with status {fetched.status_code}.")
    content = fetched.content
    if not content:
        raise ComfyError("ComfyUI /view returned an empty image.")
    mime = (fetched.headers.get("content-type") or "image/png").split(";")[0].strip()
    if not mime.startswith("image/"):
        mime = "image/png"
    return content, mime, {"prompt_id": prompt_id, "workflow": workflow}


def _fallback_image(prompt: str, width: int, height: int, style: str | None):
    return image_generation.generate_image(prompt, width, height, style=style)


def generate(
    path: Any | None,
    user_id: str,
    prompt: str,
    *,
    negative: str = "",
    width: int = 1024,
    height: int = 1024,
    style: str | None = None,
    seed: int | None = None,
    allow_fallback: bool = True,
) -> dict[str, Any]:
    """Make one image with ComfyUI when it answers, else the free pipeline."""
    clean = " ".join(str(prompt or "").split())[:1200]
    if not clean:
        raise ComfyError("There is no image prompt.")
    cfg = config(path, user_id) if path is not None else {
        "url": selfhosted.clean_url(__import__("os").getenv(ENV_URL, "")),
        "api_key": __import__("os").getenv(ENV_KEY, "").strip(),
    }
    url = cfg.get("url") or ""
    reason = "ComfyUI URL is not set."
    if url:
        try:
            content, mime, meta = _generate_comfy(
                url,
                cfg.get("api_key") or "",
                clean,
                negative=negative,
                width=width,
                height=height,
                seed=seed,
            )
            return {
                "ok": True,
                "content": content,
                "mime_type": mime,
                "provider": "ComfyUI",
                "used": "ComfyUI",
                "fallback": False,
                "message": "ComfyUI produced this image on the connected GPU server.",
                "prompt_id": meta.get("prompt_id"),
                "workflow": meta.get("workflow"),
            }
        except ComfyError as exc:
            reason = str(exc)
        except Exception as exc:  # noqa: BLE001 - keep the real reason for the owner
            reason = f"ComfyUI failed: {exc.__class__.__name__}."
    if not allow_fallback:
        raise ComfyError(reason)
    try:
        generated = _fallback_image(clean, width, height, style)
    except Exception as exc:  # noqa: BLE001 - keep the real reason for the owner
        fallback_reason = str(exc)[:200] or exc.__class__.__name__
        raise ComfyError(
            f"{reason} The free Pollinations fallback also failed: {fallback_reason}"
        ) from exc
    return {
        "ok": True,
        "content": generated.content,
        "mime_type": generated.mime_type,
        "provider": f"{generated.provider} (free fallback)",
        "used": f"free fallback: {generated.provider}",
        "fallback": True,
        "fallback_reason": reason,
        "message": (
            f"{reason} Used the free fallback instead; {generated.provider} produced the image."
        ),
        "width": generated.width,
        "height": generated.height,
        "prompt_id": None,
        "workflow": None,
    }


COMFY_TOOL_SCHEMAS: list[dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "comfy_image",
            "description": (
                "Generate an image with ComfyUI on the owner's GPU host when it is connected, "
                "otherwise with the existing free Pollinations pipeline. Always says which one produced it."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "prompt": {"type": "string", "description": "What the image should show."},
                    "negative": {"type": "string", "description": "Optional things to avoid."},
                    "width": {"type": "integer", "description": "Image width, 256 to 2048."},
                    "height": {"type": "integer", "description": "Image height, 256 to 2048."},
                    "style": {"type": "string", "description": "Optional style words for the fallback."},
                    "seed": {"type": "integer", "description": "Optional seed."},
                },
                "required": ["prompt"],
            },
        },
    }
]


class ComfyUIToolbox:
    """Chat tool for ComfyUI images with honest free-pipeline fallback."""

    def __init__(
        self,
        path: Any,
        user_id: str,
        *,
        money_guard: Any | None = None,
        cost_approved: bool = False,
    ) -> None:
        self.path = str(path)
        self.user_id = user_id
        self.money_guard = money_guard
        self.cost_approved = cost_approved
        self.events: list[Any] = []

    def has_tool(self, name: str) -> bool:
        return name == "comfy_image"

    def schemas(self) -> list[dict[str, Any]]:
        return list(COMFY_TOOL_SCHEMAS)

    def execute(self, name: str, arguments: dict[str, Any]):
        from app.services.image_store import ImageStore
        from app.services.web_tools import ToolResult

        if not self.has_tool(name):
            return ToolResult(content="Unknown image tool.", ok=False, detail="unknown image tool", status="error")
        prompt = " ".join(str(arguments.get("prompt") or "").split())[:1200]
        if not prompt:
            return ToolResult(content="comfy_image needs a prompt.", ok=False, detail="missing prompt", status="error")
        if self.money_guard is not None and hasattr(self.money_guard, "start"):
            decision = self.money_guard.start(
                user_id=self.user_id,
                kind="gpu_image",
                label="ComfyUI image",
                estimate_cents=0,
                service="ComfyUI (self-hosted)",
                approve=self.cost_approved,
            )
            if not decision.get("run"):
                question = str(decision.get("question") or decision.get("line") or "Money guard stopped this tool.")
                return ToolResult(content=question, ok=False, detail="money guard: " + question[:120], status="blocked")
        try:
            width = int(arguments.get("width") or 1024)
            height = int(arguments.get("height") or 1024)
            seed = int(arguments["seed"]) if arguments.get("seed") not in (None, "") else None
        except (TypeError, ValueError):
            width, height, seed = 1024, 1024, None
        try:
            outcome = generate(
                self.path,
                self.user_id,
                prompt,
                negative=str(arguments.get("negative") or "").strip(),
                width=width,
                height=height,
                style=str(arguments.get("style") or "").strip() or None,
                seed=seed,
            )
            store = ImageStore(self.path)
            record = store.save(
                user_id=self.user_id,
                prompt=prompt,
                content=outcome["content"],
                mime_type=outcome["mime_type"],
                section="tools",
                alt_text=prompt[:200],
                width=int(outcome.get("width") or width),
                height=int(outcome.get("height") or height),
                provider=outcome["provider"],
            )
            url = image_generation.asset_url(str(record["id"]))
        except Exception as exc:  # noqa: BLE001 - safe failure for the user
            message = str(exc)[:300] if isinstance(exc, ComfyError) else (
                str(exc)[:300] if isinstance(exc, image_generation.ImageGenerationError) else "Image generation failed."
            )
            return ToolResult(
                content=f"Could not make that image: {message}",
                ok=False,
                detail=message[:240],
                status="error",
            )
        used = outcome["used"]
        lines = [
            f"Image produced by: {used}.",
            f"URL: {url}",
            f"Size: {record.get('width')}x{record.get('height')}, {record.get('size_bytes')} bytes.",
            f"![{prompt[:90]}]({url})",
        ]
        if outcome.get("fallback"):
            lines.append(
                f"ComfyUI was not used: {outcome.get('fallback_reason', 'it did not answer')}. "
                "Tell the user plainly that the free fallback made the image and which provider produced it."
            )
        else:
            lines.append("ComfyUI made this image on the connected GPU server.")
        return ToolResult(
            content="\n".join(lines),
            ok=True,
            detail=f"{outcome['provider']}; {record.get('width')}x{record.get('height')}; {record.get('size_bytes')} bytes",
            result_count=1,
            status="ok",
        )
