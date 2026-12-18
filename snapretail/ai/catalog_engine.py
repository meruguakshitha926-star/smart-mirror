"""
ai/catalog_engine.py
The core "personalized recommendation" feature: turns

    customer profile + camera visual analysis + SnapRetail catalog

into a set of ACTUAL store products (never invented ones), each with a
plain-language reason and a match score, plus a small "Complete the
Look" bundle built from the same eligible pool.

Pipeline:
  1. FILTER  â€” objective eligibility: active, in stock, gender-compatible.
  2. RANK    â€” heuristic scoring (skin-tone/color harmony, age-group fit,
               complementing the currently worn garment) â€” this is the
               deterministic, always-available fallback.
  3. SELECT  â€” the top-scoring candidates are handed to the LLM, which
               picks + explains a shortlist. The LLM may ONLY choose
               product_ids from the candidates it was given; anything
               else it returns is discarded. If the LLM is unavailable
               or misbehaves, the heuristic ranking is used directly so
               the feature never fully fails.
  4. BUNDLE  â€” "Complete the Look": pick complementary categories
               (e.g. a dress + an accessory + footwear) from the same
               eligible pool.

Every product in the final response is looked up fresh from the
database by product_id immediately before being returned, so price/
stock/image/sizes are always the current source of truth â€” never
values echoed back from the LLM.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Optional

from ai.openrouter_client import get_catalog_recommendation
from config import settings
from database import repository
from utils.logger import get_logger

logger = get_logger("catalog_engine")


# ------------------------------------------------------------------
# Color / skin-tone heuristics
# ------------------------------------------------------------------
_WARM_COLOR_KEYWORDS = (
    "gold", "burgundy", "olive", "beige", "rust", "orange", "coral",
    "mustard", "brown", "tan", "camel", "terracotta", "amber", "peach",
)
_COOL_COLOR_KEYWORDS = (
    "emerald", "sage", "navy", "blue", "rose", "pink", "lavender",
    "purple", "teal", "mint", "silver", "grey", "gray",
)
_NEUTRAL_COLOR_KEYWORDS = (
    "black", "white", "ivory", "charcoal", "cream", "beige", "stone",
)


def _hex_to_rgb(hex_color: Optional[str]) -> Optional[tuple[int, int, int]]:
    if not hex_color:
        return None
    h = hex_color.strip().lstrip("#")
    if len(h) != 6:
        return None
    try:
        return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))  # type: ignore[return-value]
    except ValueError:
        return None


def classify_undertone(skin_tone_hex: Optional[str]) -> str:
    """Very lightweight warm/cool/neutral undertone estimate from the
    detected skin-tone hex. This is a deliberately simple heuristic
    (red-vs-blue channel balance), not a colorimetric analysis â€” good
    enough to bias color choices, not a claim of clinical accuracy."""
    rgb = _hex_to_rgb(skin_tone_hex)
    if rgb is None:
        return "neutral"
    r, _g, b = rgb
    warmth = r - b
    if warmth > 15:
        return "warm"
    if warmth < -15:
        return "cool"
    return "neutral"


def _color_family(color_name: Optional[str]) -> str:
    name = (color_name or "").lower()
    for kw in _NEUTRAL_COLOR_KEYWORDS:
        if kw in name:
            return "neutral"
    for kw in _WARM_COLOR_KEYWORDS:
        if kw in name:
            return "warm"
    for kw in _COOL_COLOR_KEYWORDS:
        if kw in name:
            return "cool"
    return "neutral"


def _color_compat_score(undertone: str, color_name: Optional[str]) -> float:
    family = _color_family(color_name)
    if family == "neutral" or undertone == "neutral":
        return 0.7
    return 1.0 if family == undertone else 0.4


_AGE_RANGE_RE = re.compile(r"(\d+)\s*-\s*(\d+)")


def _age_fit_score(customer_age: Optional[int], age_group: Optional[str]) -> float:
    if customer_age is None or not age_group:
        return 0.6
    match = _AGE_RANGE_RE.search(age_group)
    if not match:
        return 0.6
    lo, hi = int(match.group(1)), int(match.group(2))
    if lo <= customer_age <= hi:
        return 1.0
    distance = min(abs(customer_age - lo), abs(customer_age - hi))
    return max(0.25, 1.0 - distance / 20.0)


def _worn_garment_complement_score(clothing_type: Optional[str], garment_color_hex: Optional[str], product: dict) -> float:
    """Slight preference for products that vary the shopper's current
    look rather than duplicating it, and for colors that differ from
    what's already being worn (a complementary accent, not a clash)."""
    score = 0.6
    worn_category_guess = (clothing_type or "").lower()
    product_category = (product.get("category") or "").lower()
    if worn_category_guess and worn_category_guess not in ("unknown", "person"):
        if worn_category_guess in product_category or product_category in worn_category_guess:
            score -= 0.1
        else:
            score += 0.1

    worn_rgb = _hex_to_rgb(garment_color_hex)
    if worn_rgb is not None:
        product_family = _color_family(product.get("primary_color"))
        worn_family = "warm" if (worn_rgb[0] - worn_rgb[2]) > 15 else ("cool" if (worn_rgb[0] - worn_rgb[2]) < -15 else "neutral")
        if product_family != "neutral" and worn_family != "neutral" and product_family != worn_family:
            score += 0.1

    return max(0.0, min(1.0, score))


@dataclass
class ScoredProduct:
    product: dict
    score: float
    heuristic_reason: str


def score_and_rank(
    products: list[dict],
    customer_age: Optional[int],
    undertone: str,
    clothing_type: Optional[str],
    garment_color_hex: Optional[str],
) -> list[ScoredProduct]:
    scored: list[ScoredProduct] = []
    for p in products:
        color_score = _color_compat_score(undertone, p.get("primary_color"))
        age_score = _age_fit_score(customer_age, p.get("age_group"))
        complement_score = _worn_garment_complement_score(clothing_type, garment_color_hex, p)

        total = (color_score * 0.5) + (age_score * 0.3) + (complement_score * 0.2)

        reason_bits = []
        if color_score >= 0.9:
            reason_bits.append(f"the {p.get('primary_color', 'color')} tone complements your {undertone} undertone")
        if age_score >= 0.9 and p.get("age_group"):
            reason_bits.append(f"fits well within the {p['age_group']} style range")
        if not reason_bits:
            reason_bits.append(f"a versatile {(p.get('style') or 'style').lower()} pick for {(p.get('occasion') or 'everyday').lower()} occasions")
        reason = "Recommended because " + " and ".join(reason_bits) + "."

        scored.append(ScoredProduct(product=p, score=total, heuristic_reason=reason))

    scored.sort(key=lambda s: (-s.score, s.product["product_id"]))
    return scored


def _candidate_payload(scored: list[ScoredProduct]) -> list[dict]:
    return [
        {
            "product_id": s.product["product_id"],
            "product_name": s.product["product_name"],
            "category": s.product["category"],
            "sub_category": s.product.get("sub_category"),
            "gender": s.product["gender"],
            "primary_color": s.product["primary_color"],
            "style": s.product.get("style"),
            "occasion": s.product.get("occasion"),
            "age_group": s.product.get("age_group"),
            "price": float(s.product["price"]),
        }
        for s in scored
    ]


@dataclass
class RecommendedProduct:
    product: dict
    reason: str
    match_score: int
    source: str


@dataclass
class CatalogRecommendationResult:
    ok: bool
    greeting: str = ""
    recommended_colors: list[str] = field(default_factory=list)
    outfit_ideas: list[str] = field(default_factory=list)
    styling_tips: list[str] = field(default_factory=list)
    recommended_products: list[RecommendedProduct] = field(default_factory=list)
    complete_the_look: list[dict] = field(default_factory=list)
    complete_the_look_total: float = 0.0
    message: Optional[str] = None


def _select_with_llm(
    customer: dict,
    skin_tone_hex: Optional[str],
    clothing_type: str,
    garment_color_hex: Optional[str],
    scored: list[ScoredProduct],
) -> Optional[list[RecommendedProduct]]:
    top_n = scored[: settings.catalog.max_llm_candidates]
    candidates = _candidate_payload(top_n)
    valid_ids = {c["product_id"] for c in candidates}
    by_id = {s.product["product_id"]: s for s in top_n}

    parsed, error = get_catalog_recommendation(
        customer, skin_tone_hex or "#808080", clothing_type or "Unknown",
        garment_color_hex or "#808080", candidates,
    )
    if error or not parsed:
        logger.info("LLM catalog selection unavailable (%s); using heuristic ranking", error)
        return None

    raw_picks = parsed.get("recommended_product_ids")
    if not isinstance(raw_picks, list):
        logger.warning("LLM catalog response missing recommended_product_ids list")
        return None

    picks: list[RecommendedProduct] = []
    for item in raw_picks:
        if not isinstance(item, dict):
            continue
        pid = item.get("product_id")
        if pid not in valid_ids:
            logger.warning("Discarding LLM pick outside candidate set: %r", pid)
            continue
        reason = str(item.get("reason") or by_id[pid].heuristic_reason)[:400]
        try:
            match_score = int(item.get("match_score", 0))
        except (TypeError, ValueError):
            match_score = int(by_id[pid].score * 100)
        match_score = max(0, min(100, match_score))
        picks.append(RecommendedProduct(product=by_id[pid].product, reason=reason, match_score=match_score, source="ai"))

    if not picks:
        return None

    picks.sort(key=lambda p: -p.match_score)
    return picks[: settings.catalog.max_recommended_products]


def _heuristic_selection(scored: list[ScoredProduct]) -> list[RecommendedProduct]:
    top = scored[: settings.catalog.max_recommended_products]
    return [
        RecommendedProduct(
            product=s.product,
            reason=s.heuristic_reason,
            match_score=round(s.score * 100),
            source="heuristic",
        )
        for s in top
    ]


_LOOK_SLOTS = ("Dress", "Top", "Shirt", "Bottom", "Footwear", "Accessory")


def _normalize_category(value: Optional[str]) -> str:
    """`category` is a free-text admin field (web/static/index.html has
    no dropdown/enum for it), so "dress", "Dress ", and "Dresses" are
    all real, observed inputs for the same slot. Complete-the-Look
    used to compare categories with a case-sensitive `==` against the
    fixed `_LOOK_SLOTS` list, so any capitalization/whitespace variance
    silently excluded an otherwise-eligible product from bundling. This
    does NOT touch the main recommendation FILTER (category isn't part
    of it at all) â€” only the bundle-building comparison below."""
    return (value or "").strip().casefold()


def _build_complete_the_look(eligible_products: list[dict], anchor: dict) -> tuple[list[dict], float]:
    """Build a small multi-category bundle around the anchor
    recommendation (e.g. Dress + Accessory + Footwear), pulling only
    from products that already passed the eligibility filter."""
    anchor_category = _normalize_category(anchor.get("category"))
    bundle = [anchor]
    used_ids = {anchor["product_id"]}
    used_categories = {anchor_category}

    def _candidates_for(category: str) -> list[dict]:
        norm_category = _normalize_category(category)
        same_occasion = [
            p for p in eligible_products
            if _normalize_category(p.get("category")) == norm_category and p["product_id"] not in used_ids
            and p.get("occasion") == anchor.get("occasion")
        ]
        if same_occasion:
            return same_occasion
        return [p for p in eligible_products if _normalize_category(p.get("category")) == norm_category and p["product_id"] not in used_ids]

    for category in _LOOK_SLOTS:
        if _normalize_category(category) in used_categories:
            continue
        if len(bundle) >= 3:
            break
        options = _candidates_for(category)
        if options:
            pick = options[0]
            bundle.append(pick)
            used_ids.add(pick["product_id"])
            used_categories.add(_normalize_category(category))

    if len(bundle) < 2:
        return [], 0.0

    total = sum(float(p["price"]) for p in bundle)
    return bundle, total


def describe_recommendation_eligibility(product: dict) -> dict:
    """Admin-facing diagnostic for a single product: does it currently
    pass the recommendation FILTER stage, and are there any softer
    data-quality issues that would hurt its RANK score or exclude it
    from "Complete the Look" bundling? Read-only â€” never changes the
    product or the filter/ranking logic itself. Surfaced by
    POST/PUT /api/admin/products so an admin finds out immediately
    instead of discovering it later via a customer test."""
    reasons: list[str] = []

    is_active = bool(product.get("is_active", True))
    stock = product.get("stock_quantity") or 0
    gender = (product.get("gender") or "").strip()

    if not is_active:
        reasons.append("Product is inactive (is_active = false), so it is excluded from recommendations.")
    if stock <= 0:
        reasons.append("Stock quantity is 0, so it is excluded from recommendations until restocked.")
    if gender == "Other":
        reasons.append(
            "Gender is set to 'Other', which only shows to shoppers who selected 'Other' â€” "
            "use 'Unisex' if this product should be shown to Male and Female shoppers too."
        )

    filter_eligible = is_active and stock > 0

    warnings: list[str] = []
    age_group = (product.get("age_group") or "").strip()
    if age_group and not _AGE_RANGE_RE.search(age_group):
        warnings.append(
            f"Age group '{age_group}' isn't in the 'NN-NN' format (e.g. '18-35') the ranking "
            "engine uses for age-fit scoring, so this product will get a neutral age score "
            "instead of a real match boost."
        )
    category = (product.get("category") or "").strip()
    if category and _normalize_category(category) not in {_normalize_category(c) for c in _LOOK_SLOTS}:
        warnings.append(
            f"Category '{category}' doesn't match any of {_LOOK_SLOTS} used for 'Complete the "
            "Look' bundling, so this product will appear in recommendations but won't be "
            "included in outfit bundles."
        )
    if filter_eligible:
        warnings.append(
            "Note: even eligible products are only shown when they rank in the top "
            f"{settings.catalog.max_recommended_products} personalized matches for a given "
            "shopper (color/age/style fit) â€” a new product may not appear for every shopper "
            "right away even though it is fully eligible."
        )

    return {
        "filter_eligible": filter_eligible,
        "exclusion_reasons": reasons,
        "warnings": warnings,
    }


def run_catalog_recommendation(
    customer_name: str,
    customer_age: int,
    customer_gender: str,
    skin_tone_hex: Optional[str],
    clothing_type: str,
    garment_color_hex: Optional[str],
) -> CatalogRecommendationResult:
    """The full filter -> rank -> (AI) select -> bundle pipeline.
    Never raises: on any internal failure it degrades to an `ok=False`
    result with a friendly message rather than crashing the request."""
    try:
        if customer_gender in ("Male", "Female"):
            eligible = repository.list_products_for_recommendation(customer_gender)
        else:
            eligible = [p for p in repository.list_products(only_active=True, limit=1000) if p["stock_quantity"] > 0]
    except Exception:
        logger.exception("Failed to load eligible catalog products")
        return CatalogRecommendationResult(ok=False, message="We couldn't load the store catalog right now. Please try again.")

    if not eligible:
        return CatalogRecommendationResult(
            ok=False,
            message="No matching products are currently in stock. Please check back soon.",
        )

    undertone = classify_undertone(skin_tone_hex)
    scored = score_and_rank(eligible, customer_age, undertone, clothing_type, garment_color_hex)

    customer_payload = {"name": customer_name, "age": customer_age, "gender": customer_gender}
    picks = _select_with_llm(customer_payload, skin_tone_hex, clothing_type, garment_color_hex, scored)
    used_ai = picks is not None
    if picks is None:
        picks = _heuristic_selection(scored)

    if not picks:
        return CatalogRecommendationResult(ok=False, message="We couldn't find suitable products for you right now.")

    from ai.openrouter_client import get_style_recommendation
    style = get_style_recommendation(skin_tone_hex or "#808080", clothing_type or "Unknown", garment_color_hex or "#808080")

    # Prefer a wearable "centerpiece" (dress/top/shirt) as the anchor
    # for Complete the Look, if one was recommended â€” bundling around
    # a bottom or accessory alone reads oddly as an outfit.
    centerpiece_categories = {"Dress", "Top", "Shirt"}
    anchor = next((p.product for p in picks if p.product.get("category") in centerpiece_categories), picks[0].product)
    complete_the_look, look_total = _build_complete_the_look(eligible, anchor)

    first_name = (customer_name or "there").strip().split(" ")[0] or "there"
    greeting = f"Hi {first_name} \U0001F44B Here are some styles selected especially for you."

    return CatalogRecommendationResult(
        ok=True,
        greeting=greeting,
        recommended_colors=style.recommended_colors if style.ok else [],
        outfit_ideas=style.recommended_outfits if style.ok else [],
        styling_tips=style.styling_tips if style.ok else [p.reason for p in picks[:3]],
        recommended_products=picks,
        complete_the_look=complete_the_look,
        complete_the_look_total=look_total,
        message=None if used_ai else "Showing catalog-matched picks (AI styling commentary unavailable).",
    )

