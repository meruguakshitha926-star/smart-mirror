"""
utils/image_validate.py
Validates and safely persists product and custom-order images.

Security rules enforced here:
- Only image/jpeg, image/png, image/webp are accepted (checked by
  actually decoding the bytes with Pillow, not by trusting the
  client-supplied filename/extension or Content-Type header).
- Hard size cap (settings.upload.max_bytes) enforced before decoding.
- The image is re-encoded from scratch (Pillow re-save) rather than
  writing the uploaded bytes verbatim, so embedded scripts/polyglot
  payloads riding inside a "jpg" can't reach disk as-is.
- Oversized images are downscaled; the output filename is always a
  fresh UUID, never derived from user input, so there is no path
  traversal surface.
"""

from __future__ import annotations

import io
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from PIL import Image, UnidentifiedImageError

from config import CUSTOM_ORDER_IMAGES_DIR, PRODUCT_IMAGES_DIR, settings
from utils.logger import get_logger

logger = get_logger("image_validate")


class ImageValidationError(ValueError):
    """Raised for any invalid/unsafe upload; message is safe to show the user."""


@dataclass
class SavedImage:
    filename: str
    path: Path
    url_path: str  # path the frontend can request, e.g. /uploads/products/xyz.jpg


def validate_and_save_product_image(raw_bytes: bytes, declared_content_type: Optional[str] = None) -> SavedImage:
    return _validate_and_save_image(raw_bytes, PRODUCT_IMAGES_DIR, "/uploads/products/", "Product")


def validate_and_save_custom_order_image(raw_bytes: bytes) -> SavedImage:
    return _validate_and_save_image(raw_bytes, CUSTOM_ORDER_IMAGES_DIR, None, "Custom order")


def _validate_and_save_image(
    raw_bytes: bytes, output_dir: Path, url_prefix: Optional[str], image_kind: str,
) -> SavedImage:
    if not raw_bytes:
        raise ImageValidationError("No image data received.")

    if len(raw_bytes) > settings.upload.max_bytes:
        max_mb = settings.upload.max_bytes / (1024 * 1024)
        raise ImageValidationError(f"Image is too large (max {max_mb:.0f}MB).")

    try:
        img = Image.open(io.BytesIO(raw_bytes))
        img.verify()  # cheap structural check
        # Re-open after verify() (which leaves the file object unusable
        # for further reads) to actually decode pixel data next.
        img = Image.open(io.BytesIO(raw_bytes))
        img.load()
    except (UnidentifiedImageError, OSError, ValueError):
        raise ImageValidationError("The uploaded file is not a valid image.")

    if img.format not in ("JPEG", "PNG", "WEBP"):
        raise ImageValidationError("Only JPEG, PNG, or WEBP images are allowed.")

    # Normalize to RGB (drops any alpha/animation weirdness that could
    # be used to smuggle extra data) before re-saving.
    if img.mode not in ("RGB", "L"):
        img = img.convert("RGB")

    max_dim = settings.upload.max_dimension_px
    if max(img.size) > max_dim:
        img.thumbnail((max_dim, max_dim), Image.LANCZOS)

    filename = f"{uuid.uuid4().hex}.jpg"
    out_path = output_dir / filename

    try:
        img.convert("RGB").save(out_path, format="JPEG", quality=88, optimize=True)
    except Exception:
        logger.exception("Failed to save validated %s image", image_kind.lower())
        raise ImageValidationError("Could not save the image. Please try a different file.")

    logger.info("%s image saved: %s (%d bytes -> %s)", image_kind, filename, len(raw_bytes), out_path)
    return SavedImage(
        filename=filename,
        path=out_path,
        url_path=f"{url_prefix}{filename}" if url_prefix else filename,
    )


def delete_product_image(url_path: Optional[str]) -> None:
    """Best-effort cleanup when a product's image is replaced. Never
    raises — a stray orphaned file is not worth crashing an admin
    request over."""
    if not url_path or not url_path.startswith("/uploads/products/"):
        return
    filename = Path(url_path).name
    # Defense in depth: filename must be a bare name with no separators.
    if "/" in filename or "\\" in filename or filename in ("..", "."):
        return
    path = PRODUCT_IMAGES_DIR / filename
    try:
        if path.exists() and path.is_file():
            path.unlink()
    except Exception:
        logger.warning("Could not delete old product image %s", path)
