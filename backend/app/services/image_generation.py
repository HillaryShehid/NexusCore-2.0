"""Keyless image generation for Nexus and the website Builder.

Pollinations is the primary service and needs no account or API key. AI Horde
is a keyless fallback. Every failure becomes a plain ImageGenerationError so
callers can show a safe fallback state instead of crashing.
"""

from __future__ import annotations

import base64
import io
import time
from dataclasses import dataclass
from typing import Any
from urllib.parse import quote

import httpx

from app.core.config import settings

try:  # Pillow keeps stored photos small and removes the free-service corner logo.
    from PIL import Image

except Exception:  # pragma: no cover - Pillow is a declared backend dependency
    Image = None  # type: ignore[assignment]

POLLINATIONS_URL = "https://image.pollinations.ai/prompt/"
HORDE_SUBMIT_URL = "https://aihorde.net/api/v2/generate/async"
HORDE_CHECK_URL = "https://aihorde.net/api/v2/generate/check/"
HORDE_STATUS_URL = "https://aihorde.net/api/v2/generate/status/"
HORDE_HEADERS = {
    "apikey": "0000000000",
    "Client-Agent": "NexusCore:0.1:local",
}
POLLINATIONS_TIMEOUT = 35.0
HORDE_TIMEOUT = 30.0
HORDE_POLL_SECONDS = 2.0
MAX_PROMPT_CHARS = 800
MAX_IMAGE_BYTES = 1_500_000
ALLOWED_TYPES = ("image/jpeg", "image/jpg", "image/png", "image/webp")
DEFAULT_BACKEND_BASE = "https://nexus-backend-production-893e2b23.up.railway.app"


class ImageGenerationError(RuntimeError):
    """The image could not be generated. The message is safe to show."""


@dataclass(frozen=True)
class GeneratedImage:
    content: bytes
    mime_type: str
    provider: str
    prompt: str
    width: int
    height: int
    seed: int | None = None

    @property
    def size_bytes(self) -> int:
        return len(self.content)

    def as_base64(self) -> str:
        return base64.b64encode(self.content).decode("ascii")


def _clean_prompt(prompt: str, style: str | None = None) -> str:
    text = " ".join((prompt or "").split())
    if style and style.strip():
        text = f"{text}. Style: {' '.join(style.split())}"
    if not text:
        raise ImageGenerationError("Describe the image you want first.")
    return text[:MAX_PROMPT_CHARS]


def _clamp_size(value: Any, default: int) -> int:
    try:
        number = int(value)
    except (TypeError, ValueError):
        number = default
    return max(256, min(number, 1536))


def _mime_from_response(response: httpx.Response) -> str:
    header = (response.headers.get("content-type") or "").split(";")[0].strip().lower()
    if header == "image/jpg":
        header = "image/jpeg"
    if header not in ALLOWED_TYPES:
        raise ImageGenerationError(
            f"The image service returned {header or 'no content type'} instead of an image."
        )
    return header


def _validate_response(response: httpx.Response) -> tuple[bytes, str]:
    if response.status_code >= 400:
        if response.status_code in (402, 429):
            raise ImageGenerationError(
                "The free image service is rate limited right now."
            )
        if response.status_code == 503:
            raise ImageGenerationError("The image service is busy right now.")
        raise ImageGenerationError(
            f"The image service returned status {response.status_code}."
        )
    content = response.content or b""
    if not content:
        raise ImageGenerationError("The image service returned an empty image.")
    if len(content) > MAX_IMAGE_BYTES:
        raise ImageGenerationError("The image service returned a file that is too large.")
    return content, _mime_from_response(response)


def _compress_image(
    content: bytes,
    mime_type: str,
    *,
    crop_bottom_fraction: float = 0.0,
    max_width: int = 1024,
    target_bytes: int = 200_000,
) -> tuple[bytes, str, int, int]:
    """Resize and compress a real image, cropping a corner watermark if asked."""
    if Image is None:
        return content, mime_type, 0, 0
    try:
        image = Image.open(io.BytesIO(content))
        image.load()
        if crop_bottom_fraction > 0:
            width, height = image.size
            crop = int(height * crop_bottom_fraction)
            if crop > 0 and height - crop >= 120:
                image = image.crop((0, 0, width, height - crop))
        if image.mode in ("RGBA", "LA", "P"):
            rgba = image.convert("RGBA")
            canvas = Image.new("RGB", rgba.size, (255, 255, 255))
            canvas.paste(rgba, mask=rgba.split()[-1])
            image = canvas
        elif image.mode != "RGB":
            image = image.convert("RGB")
        width, height = image.size
        if width > max_width:
            new_height = max(1, int(round(height * (max_width / width))))
            image = image.resize((max_width, new_height), Image.LANCZOS)
            width, height = image.size
        for quality in (82, 76, 68, 60):
            buffer = io.BytesIO()
            image.save(
                buffer,
                format="JPEG",
                quality=quality,
                optimize=True,
                progressive=True,
            )
            data = buffer.getvalue()
            if len(data) <= target_bytes:
                return data, "image/jpeg", width, height
        return data, "image/jpeg", width, height
    except Exception:  # noqa: BLE001 - unknown formats or fake bytes stay untouched
        return content, mime_type, 0, 0


def _pollinations_image(
    prompt: str,
    width: int,
    height: int,
    seed: int | None,
) -> GeneratedImage:
    url = f"{POLLINATIONS_URL}{quote(prompt, safe='')}"
    params: dict[str, Any] = {
        "width": width,
        "height": height,
        "nologo": "true",
        "model": "flux",
    }
    if seed is not None:
        params["seed"] = seed
    try:
        response = httpx.get(
            url,
            params=params,
            timeout=POLLINATIONS_TIMEOUT,
            follow_redirects=True,
            headers={"User-Agent": "NexusCore/0.1 (image generation)"},
        )
    except httpx.TimeoutException as exc:
        raise ImageGenerationError("Pollinations did not answer in time.") from exc
    except httpx.HTTPError as exc:
        raise ImageGenerationError(
            f"Could not reach Pollinations: {exc.__class__.__name__}."
        ) from exc
    content, mime_type = _validate_response(response)
    # Pollinations stamps a small logo in the bottom-right corner even with
    # nologo=true. Crop the bottom strip and recompress to keep files small.
    content, mime_type, real_w, real_h = _compress_image(
        content, mime_type, crop_bottom_fraction=0.075
    )
    return GeneratedImage(
        content=content,
        mime_type=mime_type,
        provider="pollinations",
        prompt=prompt,
        width=real_w or width,
        height=real_h or height,
        seed=seed,
    )


def _horde_size(width: int, height: int) -> tuple[int, int]:
    """Anonymous AI Horde requires <= 576x576; keep a safe multiple of 64."""
    longest = max(width, height, 1)
    scale = min(1.0, 512.0 / longest)
    safe_w = max(256, int(width * scale) // 64 * 64)
    safe_h = max(256, int(height * scale) // 64 * 64)
    return min(safe_w, 576), min(safe_h, 576)


def _ai_horde_image(
    prompt: str,
    width: int,
    height: int,
    seed: int | None,
) -> GeneratedImage:
    horde_width, horde_height = _horde_size(width, height)
    payload: dict[str, Any] = {
        "prompt": prompt,
        "params": {
            "width": horde_width,
            "height": horde_height,
            "steps": 20,
            "cfg_scale": 6.5,
            "sampler_name": "k_euler",
            "n": 1,
            "karras": True,
        },
        "nsfw": False,
        "censor_nsfw": True,
    }
    if seed is not None:
        payload["params"]["seed"] = str(seed)
    try:
        submitted = httpx.post(
            HORDE_SUBMIT_URL,
            json=payload,
            headers=HORDE_HEADERS,
            timeout=15.0,
        )
    except httpx.TimeoutException as exc:
        raise ImageGenerationError("AI Horde did not answer in time.") from exc
    except httpx.HTTPError as exc:
        raise ImageGenerationError(
            f"Could not reach AI Horde: {exc.__class__.__name__}."
        ) from exc
    if submitted.status_code >= 400:
        try:
            detail = str(submitted.json().get("message") or "").strip()
        except ValueError:
            detail = ""
        raise ImageGenerationError(
            "AI Horde returned status "
            f"{submitted.status_code}{': ' + detail[:120] if detail else ''}."
        )
    try:
        job_id = str(submitted.json().get("id") or "").strip()
    except ValueError as exc:
        raise ImageGenerationError("AI Horde returned an invalid reply.") from exc
    if not job_id:
        raise ImageGenerationError("AI Horde did not start a job.")

    deadline = time.monotonic() + HORDE_TIMEOUT
    while time.monotonic() < deadline:
        try:
            check = httpx.get(
                f"{HORDE_CHECK_URL}{job_id}",
                headers=HORDE_HEADERS,
                timeout=10.0,
            )
            checked = check.json() if check.status_code < 400 else {}
        except (httpx.HTTPError, ValueError):
            checked = {}
        if checked.get("faulted"):
            raise ImageGenerationError("AI Horde could not finish the image.")
        if checked.get("finished"):
            break
        time.sleep(HORDE_POLL_SECONDS)
    else:
        raise ImageGenerationError("AI Horde did not finish in time.")

    try:
        status = httpx.get(
            f"{HORDE_STATUS_URL}{job_id}",
            headers=HORDE_HEADERS,
            timeout=15.0,
        )
        body = status.json() if status.status_code < 400 else {}
        generations = body.get("generations") or []
        image_url = str((generations[0] if generations else {}).get("img") or "").strip()
    except (httpx.HTTPError, ValueError) as exc:
        raise ImageGenerationError("Could not read the AI Horde image.") from exc
    if not image_url:
        raise ImageGenerationError("AI Horde returned no image.")

    try:
        download = httpx.get(
            image_url,
            timeout=20.0,
            follow_redirects=True,
            headers={"User-Agent": "NexusCore/0.1 (image generation)"},
        )
    except httpx.HTTPError as exc:
        raise ImageGenerationError("Could not download the AI Horde image.") from exc
    content, mime_type = _validate_response(download)
    content, mime_type, real_w, real_h = _compress_image(
        content, mime_type, max_width=960
    )
    return GeneratedImage(
        content=content,
        mime_type=mime_type,
        provider="ai_horde",
        prompt=prompt,
        width=real_w or horde_width,
        height=real_h or horde_height,
        seed=seed,
    )


def generate_image(
    prompt: str,
    width: int = 1024,
    height: int = 768,
    *,
    style: str | None = None,
    seed: int | None = None,
    timeout: float | None = None,
) -> GeneratedImage:
    """Generate one image keyless. Pollinations first, then AI Horde."""
    text = _clean_prompt(prompt, style)
    safe_width = _clamp_size(width, 1024)
    safe_height = _clamp_size(height, 768)
    errors: list[str] = []
    for name, call in (
        ("Pollinations", _pollinations_image),
        ("AI Horde", _ai_horde_image),
    ):
        try:
            return call(text, safe_width, safe_height, seed)
        except ImageGenerationError as exc:
            errors.append(f"{name}: {exc}")
        except Exception as exc:  # noqa: BLE001 - safe failure for every caller
            errors.append(f"{name}: {exc.__class__.__name__}")
    raise ImageGenerationError(
        "Could not generate an image right now. " + " ".join(errors[:2])
    )


def public_backend_base() -> str:
    """Public backend origin used for stable image asset URLs."""
    configured = (getattr(settings, "public_backend_url", "") or "").strip().rstrip("/")
    return configured or DEFAULT_BACKEND_BASE


def asset_url(asset_id: str, base: str | None = None) -> str:
    origin = (base or public_backend_base()).strip().rstrip("/")
    return f"{origin}/s/assets/{asset_id}"
