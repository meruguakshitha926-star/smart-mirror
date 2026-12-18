"""
scripts/seed_products.py
Loads the SnapRetail product catalog CSV into `store_products`.
Idempotent: existing product_ids are updated in place, not duplicated.

Usage:
    python -m scripts.seed_products [path/to/snapretail_products.csv]

Defaults to db/snapretail_products.csv if no path is given.
"""

from __future__ import annotations

import csv
import sys
from pathlib import Path

from database.postgres_pool import db_pool
from database import repository
from utils.catalog_image_gen import generate_product_image
from utils.image_validate import validate_and_save_product_image
from utils.logger import get_logger

logger = get_logger("seed_products")

DEFAULT_CSV = Path(__file__).resolve().parent.parent / "db" / "snapretail_products.csv"


def _parse_sizes(raw: str) -> list[str]:
    # CSV stores Postgres array literal syntax: "{S,M,L}"
    cleaned = raw.strip().strip("{}")
    if not cleaned:
        return []
    return [s.strip() for s in cleaned.split(",") if s.strip()]


def _needs_generated_image(image_path: str | None) -> bool:
    """True if this product has no real, on-disk photo yet — i.e. it's
    empty, still the placeholder-style path shipped in the source CSV
    (e.g. "/products/SR-F001.jpg", which was never a real file), or it
    points at /uploads/products/... but that file isn't actually on
    disk (e.g. the project folder was copied/re-extracted without its
    generated images). A real admin-uploaded photo always lives under
    /uploads/products/ AND exists on disk; only that combination is
    left untouched by the seeder."""
    if not image_path:
        return True
    if not image_path.startswith("/uploads/products/"):
        return True
    from config import PRODUCT_IMAGES_DIR
    filename = Path(image_path).name
    if "/" in filename or "\\" in filename or filename in ("..", "."):
        return True  # not a plausible bare filename -- treat as missing
    return not (PRODUCT_IMAGES_DIR / filename).exists()


def load_csv(path: Path) -> int:
    if not path.exists():
        print(f"CSV not found: {path}")
        return 0

    if not db_pool.initialize():
        print("Could not connect to PostgreSQL. Check your POSTGRES_* environment variables.")
        return 0

    repository.initialize_schema()

    count = 0
    with path.open(newline="", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        for row in reader:
            data = {
                "product_id": row["product_id"].strip(),
                "product_name": row["product_name"].strip(),
                "category": row["category"].strip(),
                "sub_category": (row.get("sub_category") or "").strip() or None,
                "gender": row["gender"].strip(),
                "primary_color": row["primary_color"].strip(),
                "secondary_color": (row.get("secondary_color") or "").strip() or None,
                "style": (row.get("style") or "").strip() or None,
                "occasion": (row.get("occasion") or "").strip() or None,
                "season": (row.get("season") or "").strip() or None,
                "age_group": (row.get("age_group") or "").strip() or None,
                "price": float(row["price"]),
                "available_sizes": _parse_sizes(row.get("available_sizes", "")),
                "stock_quantity": int(row["stock_quantity"]),
                "image_path": (row.get("image_path") or "").strip() or None,
                "description": (row.get("description") or "").strip() or None,
                "is_active": True,
            }

            existing = repository.get_product_by_product_id(data["product_id"])

            # Never overwrite a real admin-uploaded photo. If there is
            # no real photo yet (fresh insert, or an existing row still
            # pointing at the placeholder CSV path), generate a
            # distinct, on-brand representative image so nothing in
            # the catalog is left with a blank/generic placeholder.
            current_image_path = existing["image_path"] if existing else data.get("image_path")
            if _needs_generated_image(current_image_path):
                try:
                    image_bytes = generate_product_image(data["product_name"], data["category"], data["primary_color"])
                    saved = validate_and_save_product_image(image_bytes)
                    data["image_path"] = saved.url_path
                except Exception:
                    logger.exception("Could not generate an image for %s (continuing without one)", data["product_id"])
                    data.pop("image_path", None)
            else:
                # Real photo already on disk — don't touch image_path.
                data.pop("image_path", None)

            if existing:
                repository.update_store_product(data["product_id"], data)
                print(f"Updated {data['product_id']} — {data['product_name']}")
            else:
                repository.create_store_product(data)
                print(f"Inserted {data['product_id']} — {data['product_name']}")
            count += 1

    return count


def main() -> int:
    path = Path(sys.argv[1]) if len(sys.argv) > 1 else DEFAULT_CSV
    count = load_csv(path)
    print(f"\nDone. {count} products processed from {path}")
    return 0 if count > 0 else 1


if __name__ == "__main__":
    sys.exit(main())
