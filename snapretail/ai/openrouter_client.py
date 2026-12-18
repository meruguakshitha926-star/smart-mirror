"""
ai/openrouter_client.py
Synchronous HTTP client for OpenRouter's chat-completions endpoint,
used to turn (skin tone, clothing type, clothing color) into a
structured styling recommendation. This module makes blocking network
calls — it must only ever run inside the background executor.
"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from typing import List, Optional

import requests

from config import settings
from utils.logger import get_logger

logger = get_logger("openrouter_client")

_SYSTEM_PROMPT = (
    "You are a professional fashion stylist working inside a smart retail "
    "mirror. You receive a shopper's detected skin tone and current outfit, "
    "and you must respond with ONLY a single strict JSON object — no prose, "
    "no markdown fences, no commentary before or after it. The JSON object "
    "must have exactly these keys: "
    '"recommended_colors" (array of color name strings), '
    '"recommended_outfits" (array of short outfit description strings), '
    '"styling_tips" (array of short tip strings). '
    "Each array should contain 3 to 5 items."
)


@dataclass
class RecommendationResult:
    recommended_colors: List[str] = field(default_factory=list)
    recommended_outfits: List[str] = field(default_factory=list)
    styling_tips: List[str] = field(default_factory=list)
    raw_response: Optional[dict] = None
    error: Optional[str] = None

    @property
    def ok(self) -> bool:
        return self.error is None

    def as_dict(self) -> dict:
        return {
            "recommended_colors": self.recommended_colors,
            "recommended_outfits": self.recommended_outfits,
            "styling_tips": self.styling_tips,
        }


def _build_user_prompt(skin_tone_hex: str, clothing_type: str, clothing_color_hex: str) -> str:
    payload = {
        "skin_tone_hex": skin_tone_hex,
        "current_clothing_type": clothing_type,
        "current_clothing_color_hex": clothing_color_hex,
    }
    return (
        "Shopper attributes (JSON):\n"
        f"{json.dumps(payload)}\n\n"
        "Recommend complementary colors, 3-5 full outfit ideas, and styling "
        "tips tailored to this skin tone and current garment. Respond with "
        "ONLY the JSON object described in your instructions."
    )


def _extract_json_object(text: str) -> Optional[dict]:
    """Models occasionally wrap JSON in markdown fences or add stray
    whitespace/prose despite instructions. Extract the first top-level
    {...} block and parse it defensively."""
    text = text.strip()
    if text.startswith("```"):
        text = text.strip("`")
        if text.lower().startswith("json"):
            text = text[4:]
        text = text.strip()

    start = text.find("{")
    end = text.rfind("}")
    if start == -1 or end == -1 or end <= start:
        return None

    candidate = text[start:end + 1]
    try:
        return json.loads(candidate)
    except json.JSONDecodeError:
        logger.warning("Failed to parse OpenRouter JSON payload, candidate=%r", candidate[:500])
        return None


def _chat_completion_json(system_prompt: str, user_prompt: str) -> tuple[Optional[dict], Optional[str]]:
    """Shared low-level call: POST a system+user prompt pair to
    OpenRouter, expecting a single strict JSON object back. Returns
    (parsed_dict, None) on success or (None, error_message) on failure.
    Blocking — background executor / threadpool only."""
    if not settings.openrouter.api_key or settings.openrouter.api_key == "OPENROUTER_API_KEY":
        return None, "OPENROUTER_API_KEY is not configured"

    headers = {
        "Authorization": f"Bearer {settings.openrouter.api_key}",
        "Content-Type": "application/json",
        "HTTP-Referer": "https://snap-retail-mirror.local",
        "X-Title": "Snap Retail Mirror",
    }
    body = {
        "model": settings.openrouter.model,
        "temperature": settings.openrouter.temperature,
        "max_tokens": settings.openrouter.max_tokens,
        "response_format": {"type": "json_object"},
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
    }

    last_error: Optional[str] = None
    for attempt in range(1, settings.openrouter.max_retries + 2):
        try:
            resp = requests.post(
                settings.openrouter.base_url,
                headers=headers,
                json=body,
                timeout=settings.openrouter.timeout_sec,
            )
            if resp.status_code == 429:
                last_error = "Rate limited by OpenRouter"
                logger.warning("OpenRouter 429 on attempt %d, backing off", attempt)
                time.sleep(min(2 ** attempt, 8))
                continue
            resp.raise_for_status()
            data = resp.json()

            content = data["choices"][0]["message"]["content"]
            parsed = _extract_json_object(content)
            if parsed is None:
                last_error = "Could not parse strict JSON from model response"
                continue

            return parsed, None

        except requests.Timeout:
            last_error = "OpenRouter request timed out"
            logger.warning("OpenRouter timeout on attempt %d", attempt)
        except requests.RequestException as exc:
            last_error = f"OpenRouter request failed: {exc}"
            logger.warning("OpenRouter request error on attempt %d: %s", attempt, exc)
        except (KeyError, IndexError, ValueError) as exc:
            last_error = f"Unexpected OpenRouter response shape: {exc}"
            logger.exception("Unexpected OpenRouter response shape")

    logger.error("OpenRouter call failed after retries: %s", last_error)
    return None, last_error or "Unknown OpenRouter failure"


def get_style_recommendation(
    skin_tone_hex: str,
    clothing_type: str,
    clothing_color_hex: str,
) -> RecommendationResult:
    """Blocking call. Run via the background executor only."""
    parsed, error = _chat_completion_json(
        _SYSTEM_PROMPT,
        _build_user_prompt(skin_tone_hex, clothing_type, clothing_color_hex),
    )
    if error or parsed is None:
        return RecommendationResult(error=error or "Unknown OpenRouter failure")

    return RecommendationResult(
        recommended_colors=list(parsed.get("recommended_colors", []))[:5],
        recommended_outfits=list(parsed.get("recommended_outfits", []))[:5],
        styling_tips=list(parsed.get("styling_tips", []))[:5],
        raw_response=parsed,
    )


_CATALOG_SYSTEM_PROMPT = (
    "You are a professional fashion stylist working inside a smart retail "
    "store called SnapRetail. You will be given a shopper's profile, their "
    "detected visual attributes, and a JSON list of CANDIDATE PRODUCTS that "
    "actually exist in the SnapRetail store catalog. "
    "You must choose only from the candidate products provided — you are "
    "STRICTLY FORBIDDEN from inventing, renaming, or referencing any "
    "product_id that is not in the candidate list. "
    "Respond with ONLY a single strict JSON object — no prose, no markdown "
    "fences, no commentary before or after it. The JSON object must have "
    'exactly these keys: "recommended_product_ids" (array of objects, each '
    'with "product_id" copied exactly from a candidate, "reason" — a short '
    '1-2 sentence styling reason personalized to this shopper, and '
    '"match_score" — an integer 0-100), and "styling_tips" (array of 3-5 '
    "short tip strings). "
    "Pick between 3 and 5 products, ordered best-match first."
)


def get_catalog_recommendation(
    customer: dict,
    skin_tone_hex: str,
    clothing_type: str,
    clothing_color_hex: str,
    candidates: list[dict],
) -> tuple[Optional[dict], Optional[str]]:
    """Ask the model to pick + explain products from `candidates` only.
    Returns (parsed_dict, None) or (None, error). Callers MUST still
    validate every returned product_id against the candidate set —
    this function does not guarantee the model obeyed instructions."""
    payload = {
        "customer": customer,
        "visual_analysis": {
            "skin_tone_hex": skin_tone_hex,
            "current_clothing_type": clothing_type,
            "current_clothing_color_hex": clothing_color_hex,
        },
        "candidate_products": candidates,
    }
    user_prompt = (
        "Shopper + candidate products (JSON):\n"
        f"{json.dumps(payload)}\n\n"
        "Select the best-matching products for this shopper from "
        "candidate_products ONLY, using their gender, age, skin tone, and "
        "current outfit as personalization signals (not rigid if/else "
        "rules). Respond with ONLY the JSON object described in your "
        "instructions."
    )
    return _chat_completion_json(_CATALOG_SYSTEM_PROMPT, user_prompt)
