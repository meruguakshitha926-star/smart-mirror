"""
ai/sana_client.py

Garment image generation for "Design Your Outfit" using NVIDIA Sana.

Backend: the official Hugging Face Space `Efficient-Large-Model/SanaSprint`
(SANA-Sprint 0.6B/1.6B), called with the free `gradio_client` package --
the same mechanism ai/tryon_provider.py already uses for IDM-VTON.
Nothing runs locally.

Verified facts about that Space (from its public app.py / community
clients) and the limits that follow from them:
  * Endpoint `/infer(prompt, model_size, seed, randomize_seed, width,
    height, guidance_scale, num_inference_steps)` -> (image, seed).
  * It is TEXT-TO-IMAGE ONLY. There is no image input, so reference
    images cannot influence generation. They are saved with the order
    for the designer instead.
  * It runs on ZeroGPU: calls can queue, hit per-account GPU quotas, or
    fail while the Space sleeps. Every failure is surfaced as
    SanaError with a shopper-safe message; nothing is silently swapped
    for another model.
  * The HF token (HF_TOKEN) stays on the server.

The exact signature can drift between Space revisions; check
https://huggingface.co/spaces/Efficient-Large-Model/SanaSprint?view=api
and adjust SANA_* in .env if it changes.
"""

from __future__ import annotations

import concurrent.futures
import re
from pathlib import Path
from typing import Optional

from config import settings
from utils.logger import get_logger

logger = get_logger("sana_client")


class SanaError(Exception):
    """Any generation failure. str(exc) is safe to show the shopper."""


_UNAVAILABLE = "Outfit generation is temporarily unavailable. Please try again in a moment."


def build_prompt(
    outfit_type: str, color: str, fabric: str, style: str,
    stones: str, embroidery: str, notes: str = "",
) -> str:
    """Turns the Design Your Outfit fields into a product-photo prompt
    (front-facing garment on a plain background, no model, which is the
    input shape virtual try-on handles best)."""
    def _real(value: str) -> bool:
        return bool(value) and value.strip().lower() not in ("none", "no", "n/a", "-")

    parts = [
        f"A {style.strip()} {fabric.strip()} {outfit_type.strip()} in {color.strip()}",
    ]
    if _real(embroidery):
        parts.append(f"with {embroidery.strip()} embroidery")
    if _real(stones):
        parts.append(f"embellished with {stones.strip()}")
    prompt = " ".join(parts)
    if notes and notes.strip():
        prompt += f". Additional details: {notes.strip()[:400]}"
    prompt += (
        ". Professional fashion catalog product photo of the garment alone, "
        "front view, laid flat or on an invisible mannequin, centered, "
        "plain light background, studio lighting, sharp fabric detail, "
        "no person, no face, no text, no watermark."
    )
    return prompt[:900]


def sana_available() -> bool:
    cfg = settings.sana
    return bool(cfg.enabled and cfg.space_id.strip())


def _extract_image_path(result) -> Optional[str]:
    if result is None:
        return None
    if isinstance(result, str):
        return result
    if isinstance(result, dict):
        return result.get("path") or result.get("image") or result.get("name")
    if isinstance(result, (list, tuple)) and result:
        return _extract_image_path(result[0])
    return None


def generate_garment_image(prompt: str, seed: Optional[int] = None) -> tuple[bytes, int]:
    """Returns (image_bytes, seed_used). Raises SanaError."""
    cfg = settings.sana
    if not sana_available():
        raise SanaError(_UNAVAILABLE)

    try:
        from gradio_client import Client
    except ImportError as exc:
        logger.error("gradio_client is not installed")
        raise SanaError(_UNAVAILABLE) from exc

    def _call():
        client = Client(cfg.space_id, token=cfg.hf_token or None, verbose=False)
        return client.predict(
            prompt, cfg.model_size,
            int(seed) if seed is not None else 0,
            seed is None,  # randomize_seed
            cfg.width, cfg.height, cfg.guidance_scale, cfg.num_inference_steps,
            api_name=cfg.api_name,
        )

    pool = concurrent.futures.ThreadPoolExecutor(max_workers=1)
    try:
        future = pool.submit(_call)
        try:
            result = future.result(timeout=cfg.request_timeout_sec)
        except concurrent.futures.TimeoutError as exc:
            raise SanaError("Outfit generation is taking too long. Please try again.") from exc
        except Exception as exc:
            # Never include the exception text in the shopper message: it
            # can echo request details. Log type + message server-side only.
            logger.warning("Sana call failed: %s: %s", type(exc).__name__, re.sub(r"hf_[A-Za-z0-9]+", "hf_***", str(exc))[:300])
            raise SanaError(_UNAVAILABLE) from exc
    finally:
        pool.shutdown(wait=False)

    image_result, used_seed = result, 0
    if isinstance(result, (list, tuple)) and len(result) >= 2:
        image_result = result[0]
        try:
            used_seed = int(result[1])
        except (TypeError, ValueError):
            used_seed = 0

    path = _extract_image_path(image_result)
    if not path or not Path(path).is_file():
        raise SanaError("The image service returned an unexpected response. Please try again.")
    try:
        return _to_jpeg(Path(path).read_bytes()), used_seed
    finally:
        try:
            Path(path).unlink(missing_ok=True)
        except OSError:
            pass


def _to_jpeg(raw: bytes) -> bytes:
    import io
    from PIL import Image, UnidentifiedImageError
    try:
        img = Image.open(io.BytesIO(raw))
        img.load()
    except (UnidentifiedImageError, OSError, ValueError) as exc:
        raise SanaError("The image service returned an unexpected response. Please try again.") from exc
    out = io.BytesIO()
    img.convert("RGB").save(out, format="JPEG", quality=90)
    return out.getvalue()
