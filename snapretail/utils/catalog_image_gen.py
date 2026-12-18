"""
utils/catalog_image_gen.py
Generates a representative product image for catalog items that don't
have a real photo yet. Draws a simple, clearly-labeled garment-shaped
silhouette (dress / top / bottoms / footwear / accessory) filled with
the product's actual color, on a clean neutral background.

This is NOT a substitute for real product photography - it exists so
a freshly-seeded catalog has a distinct, on-brand image per item
instead of every product showing the same generic gray placeholder,
and so the virtual try-on pipeline always has a garment silhouette
with a genuine foreground/background boundary for rembg to cut out.
Admins can replace any of these with a real photo at any time via the
admin panel; this generator only ever fills in for a MISSING image, it
never overwrites a real uploaded photo.
"""

from __future__ import annotations

import io
import re
from typing import Optional

from PIL import Image, ImageDraw, ImageFont

CANVAS_SIZE = (600, 800)
BG_COLOR = (238, 233, 224)  # warm off-white "studio backdrop"

# Common catalog color names -> RGB. Matched by substring, longest
# match wins, so e.g. "Emerald Green" hits "emerald" before "green".
_COLOR_MAP = [
    ("emerald", (18, 92, 66)),
    ("burgundy", (98, 24, 40)),
    ("sage", (139, 154, 122)),
    ("navy", (23, 38, 66)),
    ("ivory", (238, 231, 213)),
    ("rose pink", (212, 140, 154)),
    ("rose", (183, 110, 121)),
    ("olive", (91, 98, 46)),
    ("beige", (196, 172, 137)),
    ("charcoal", (54, 54, 58)),
    ("black", (24, 24, 26)),
    ("white", (245, 245, 242)),
    ("gold", (181, 141, 65)),
    ("cobalt", (23, 62, 130)),
    ("mustard", (191, 149, 45)),
    ("teal", (24, 96, 98)),
    ("blush", (222, 178, 172)),
    ("lavender", (160, 148, 191)),
    ("brown", (92, 64, 42)),
    ("tan", (176, 141, 101)),
    ("grey", (128, 128, 130)),
    ("gray", (128, 128, 130)),
    ("blue", (41, 82, 145)),
    ("green", (52, 105, 68)),
    ("red", (150, 40, 40)),
    ("pink", (204, 130, 150)),
    ("orange", (196, 110, 46)),
    ("purple", (98, 62, 130)),
    ("yellow", (204, 173, 58)),
]

_DEFAULT_COLOR = (120, 112, 98)


def _resolve_color(name: Optional[str]) -> tuple:
    if not name:
        return _DEFAULT_COLOR
    lowered = name.lower()
    for key, rgb in _COLOR_MAP:
        if key in lowered:
            return rgb
    return _DEFAULT_COLOR


def _shade(rgb: tuple, factor: float) -> tuple:
    return tuple(max(0, min(255, int(c * factor))) for c in rgb)


def _draw_dress(draw: ImageDraw.ImageDraw, color: tuple, cx: int, top: int, bottom: int, width: int) -> None:
    shoulder_w, waist_w, hem_w = width * 0.42, width * 0.22, width * 0.58
    waist_y = top + int((bottom - top) * 0.38)
    draw.polygon([
        (cx - shoulder_w, top), (cx + shoulder_w, top),
        (cx + waist_w, waist_y), (cx + hem_w, bottom),
        (cx - hem_w, bottom), (cx - waist_w, waist_y),
    ], fill=color, outline=_shade(color, 0.75), width=3)


def _draw_top(draw: ImageDraw.ImageDraw, color: tuple, cx: int, top: int, bottom: int, width: int) -> None:
    shoulder_w = width * 0.40
    sleeve_out = width * 0.58
    sleeve_y = top + int((bottom - top) * 0.22)
    body_w = width * 0.34
    draw.polygon([
        (cx - shoulder_w, top), (cx + shoulder_w, top),
        (cx + sleeve_out, sleeve_y), (cx + body_w, sleeve_y + 10),
        (cx + body_w, bottom), (cx - body_w, bottom),
        (cx - body_w, sleeve_y + 10), (cx - sleeve_out, sleeve_y),
    ], fill=color, outline=_shade(color, 0.75), width=3)
    draw.polygon([(cx - width * 0.08, top), (cx + width * 0.08, top), (cx, top + 26)], fill=BG_COLOR)


def _draw_bottoms(draw: ImageDraw.ImageDraw, color: tuple, cx: int, top: int, bottom: int, width: int) -> None:
    waist_w, hem_w = width * 0.34, width * 0.20
    split = top + int((bottom - top) * 0.30)
    gap = 10
    draw.polygon([
        (cx - waist_w, top), (cx + waist_w, top),
        (cx + waist_w * 0.7, split), (cx + hem_w, bottom), (cx + gap, bottom), (cx + gap, split),
    ], fill=color, outline=_shade(color, 0.75), width=3)
    draw.polygon([
        (cx - waist_w, top), (cx - waist_w * 0.7, split), (cx - gap, split), (cx - gap, bottom),
        (cx - hem_w, bottom),
    ], fill=color, outline=_shade(color, 0.75), width=3)


def _draw_footwear(draw: ImageDraw.ImageDraw, color: tuple, cx: int, top: int, bottom: int, width: int) -> None:
    """Side-profile sneaker silhouette: rounded toe, sloped ankle,
    flat sole strip underneath."""
    h = bottom - top
    shoe_h = h * 0.34
    shoe_top = top + (h - shoe_h) / 2
    shoe_bottom = shoe_top + shoe_h
    sole_h = shoe_h * 0.16
    x0, x1 = cx - width * 0.46, cx + width * 0.46

    body = [
        (x0 + width * 0.10, shoe_top + shoe_h * 0.55),   # heel top
        (x0 + width * 0.30, shoe_top),                    # ankle rise
        (x0 + width * 0.62, shoe_top + shoe_h * 0.10),     # tongue
        (x1 - width * 0.14, shoe_top + shoe_h * 0.28),     # toe top
        (x1, shoe_top + shoe_h * 0.55),                    # toe tip (rounded via later ellipse)
        (x1 - width * 0.04, shoe_bottom - sole_h),          # toe bottom
        (x0 + width * 0.06, shoe_bottom - sole_h),          # heel bottom
    ]
    draw.polygon(body, fill=color, outline=_shade(color, 0.7), width=3)
    # rounded toe cap
    r = shoe_h * 0.30
    draw.ellipse([x1 - r * 1.5, shoe_top + shoe_h * 0.55 - r, x1 - r * 0.3, shoe_top + shoe_h * 0.55 + r], fill=color)
    # sole strip
    draw.rounded_rectangle([x0, shoe_bottom - sole_h, x1 + width * 0.02, shoe_bottom + sole_h * 0.5], radius=sole_h * 0.6, fill=_shade(color, 0.5))
    # laces
    lace_x = x0 + width * 0.36
    for i in range(3):
        lx = lace_x + i * width * 0.10
        draw.line([(lx, shoe_top + shoe_h * 0.20), (lx + width * 0.08, shoe_top + shoe_h * 0.36)], fill=_shade(color, 0.55), width=4)


def _draw_accessory(draw: ImageDraw.ImageDraw, color: tuple, cx: int, top: int, bottom: int, width: int) -> None:
    r = min(width, bottom - top) * 0.30
    cy = (top + bottom) // 2
    draw.ellipse([cx - r, cy - r, cx + r, cy + r], outline=color, width=int(r * 0.22))
    draw.ellipse([cx - r * 0.35, cy - r * 0.35, cx + r * 0.35, cy + r * 0.35], fill=_shade(color, 1.15))


_SHAPE_BY_CATEGORY = {
    "dress": _draw_dress,
    "top": _draw_top,
    "shirt": _draw_top,
    "bottom": _draw_bottoms,
    "footwear": _draw_footwear,
    "accessory": _draw_accessory,
}


def _load_font(size: int) -> ImageFont.ImageFont:
    for candidate in (
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    ):
        try:
            return ImageFont.truetype(candidate, size)
        except Exception:
            continue
    return ImageFont.load_default()


def generate_product_image(product_name: str, category: str, primary_color: Optional[str]) -> bytes:
    """Returns JPEG bytes for a generated representative image of this
    product: a category-shaped silhouette filled with its real color,
    on a clean neutral backdrop, labeled with the product name."""
    img = Image.new("RGB", CANVAS_SIZE, BG_COLOR)
    draw = ImageDraw.Draw(img)

    w, h = CANVAS_SIZE
    # NOTE: this used to also draw a thin outline rectangle around the
    # full canvas margin. That gave a photo-segmentation model (rembg,
    # used by ai/free_tryon.py) a spurious "whole image" edge to latch
    # onto, which could make it treat the entire rectangular canvas —
    # background, border, and all — as the "garment" during try-on.
    # Removed: the flat background is already uniform without it, and
    # the garment silhouette itself remains a clear, isolated shape.
    color = _resolve_color(primary_color)
    shape_fn = _SHAPE_BY_CATEGORY.get((category or "").strip().lower(), _draw_top)
    shape_fn(draw, color, cx=w // 2, top=int(h * 0.14), bottom=int(h * 0.78), width=int(w * 0.5))

    font = _load_font(28)
    label = re.sub(r"\s+", " ", product_name or "").strip()
    if len(label) > 34:
        label = label[:31] + "..."
    text_w = draw.textlength(label, font=font)
    draw.text(((w - text_w) / 2, h - 64), label, fill=(70, 64, 54), font=font)

    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=90)
    return buf.getvalue()
