"""
scripts/import_saree_dataset.py

Imports a saree catalog CSV (+ matching product photos) into the
EXISTING `store_products` table, making the customer catalog
saree-focused.

Idempotent and safe to re-run: `product_id` is the unique key (matches
`store_products.product_id UNIQUE`), so re-running this script updates
existing saree rows in place rather than creating duplicates, and
re-uses an already-saved, still-on-disk product photo instead of
re-uploading a new copy of the same image every time.

Nothing here deletes data. By default (see --no-deactivate-others) it
also soft-deactivates every product OUTSIDE the saree category, so the
customer-facing catalog becomes saree-focused without touching a
single existing row's data — an admin can reactivate any of those
products individually at any time from the admin panel.

Usage:
    python -m scripts.import_saree_dataset
    python -m scripts.import_saree_dataset path/to/Saree_Dataset_Clean.csv
    python -m scripts.import_saree_dataset --images-dir path/to/images
    python -m scripts.import_saree_dataset --no-deactivate-others
    python -m scripts.import_saree_dataset --category "Saree" --gender Female

Defaults to the dataset bundled at db/saree_dataset/ if no CSV path is
given (Saree_Dataset_Clean.csv alongside an images/ folder).

Expected CSV columns (matches Saree_Dataset_Clean.csv):
    product_id, saree_name, saree_type, fabric, color, pattern,
    occasion, price, stock, blouse_piece, image_file, description
"""

from __future__ import annotations

import argparse
import csv
import sys
from pathlib import Path

from config import PRODUCT_IMAGES_DIR
from database.postgres_pool import db_pool
from database import repository
from utils.image_validate import ImageValidationError, delete_product_image, validate_and_save_product_image
from utils.logger import get_logger

logger = get_logger("import_saree_dataset")

DEFAULT_CSV = Path(__file__).resolve().parent.parent / "db" / "saree_dataset" / "Saree_Dataset_Clean.csv"
FREE_SIZE = ["Free Size"]


def _parse_bool(raw: str | None) -> bool:
    return (raw or "").strip().lower() in ("yes", "y", "true", "1")


def _has_real_image_on_disk(image_path: str | None) -> bool:
    """True if this product already has a real photo that is still
    actually present on disk (not just a DB path pointing at a file
    that no longer exists — see scripts/seed_products.py's
    _needs_generated_image for the same on-disk check on the demo
    catalog's image pipeline)."""
    if not image_path or not image_path.startswith("/uploads/products/"):
        return False
    filename = Path(image_path).name
    if "/" in filename or "\\" in filename or filename in ("..", "."):
        return False
    return (PRODUCT_IMAGES_DIR / filename).exists()


def _save_image_for_row(row: dict, images_dir: Path, existing_image_path: str | None) -> tuple[str | None, str]:
    """Returns (new_image_path_or_None, status). status is one of
    'saved', 'skipped-already-real', 'skipped-file-missing',
    'skipped-invalid'. Never raises -- a bad/missing photo just means
    this saree keeps whatever image_path it already had (or none),
    same fail-soft convention as the rest of this project."""
    if _has_real_image_on_disk(existing_image_path):
        return None, "skipped-already-real"

    image_file = (row.get("image_file") or "").strip()
    if not image_file:
        return None, "skipped-file-missing"

    src_path = images_dir / image_file
    if not src_path.exists():
        logger.warning("Image file not found for %s: %s", row.get("product_id"), src_path)
        return None, "skipped-file-missing"

    try:
        raw_bytes = src_path.read_bytes()
        saved = validate_and_save_product_image(raw_bytes)
    except (ImageValidationError, OSError) as exc:
        logger.warning("Could not save image for %s: %s", row.get("product_id"), exc)
        return None, "skipped-invalid"

    # Replacing a previously-saved (but broken/placeholder) image --
    # best-effort cleanup of the old file so we don't leak orphans.
    if existing_image_path:
        delete_product_image(existing_image_path)

    return saved.url_path, "saved"


def load_csv(
    csv_path: Path,
    images_dir: Path,
    category: str,
    gender: str,
    deactivate_others: bool,
) -> dict[str, int]:
    stats = {"inserted": 0, "updated": 0, "images_saved": 0, "images_skipped": 0, "errors": 0, "deactivated": 0}

    if not csv_path.exists():
        print(f"CSV not found: {csv_path}")
        return stats

    if not db_pool.initialize():
        print("Could not connect to PostgreSQL. Check your POSTGRES_* environment variables.")
        return stats

    repository.initialize_schema()

    with csv_path.open(newline="", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        required_cols = {"product_id", "saree_name", "price", "stock"}
        missing_cols = required_cols - set(reader.fieldnames or [])
        if missing_cols:
            print(f"CSV is missing required column(s): {', '.join(sorted(missing_cols))}")
            return stats

        for row_num, row in enumerate(reader, start=2):  # header is line 1
            product_id = (row.get("product_id") or "").strip()
            saree_name = (row.get("saree_name") or "").strip()
            if not product_id or not saree_name:
                logger.warning("Skipping CSV row %d: missing product_id or saree_name", row_num)
                stats["errors"] += 1
                continue

            try:
                price = float(row.get("price") or 0)
                stock = int(float(row.get("stock") or 0))
            except ValueError:
                logger.warning("Skipping %s: invalid price/stock value", product_id)
                stats["errors"] += 1
                continue

            existing = repository.get_product_by_product_id(product_id)

            data = {
                "product_id": product_id,
                "product_name": saree_name,
                "category": category,
                "sub_category": (row.get("saree_type") or "").strip() or None,
                "gender": gender,
                "primary_color": (row.get("color") or "").strip() or "Multicolor",
                "occasion": (row.get("occasion") or "").strip() or None,
                "price": price,
                "available_sizes": FREE_SIZE,
                "stock_quantity": max(stock, 0),
                "description": (row.get("description") or "").strip() or None,
                "fabric": (row.get("fabric") or "").strip() or None,
                "pattern": (row.get("pattern") or "").strip() or None,
                "blouse_piece": _parse_bool(row.get("blouse_piece")),
                "is_active": True,
            }

            existing_image_path = existing["image_path"] if existing else None
            new_image_path, image_status = _save_image_for_row(row, images_dir, existing_image_path)
            if new_image_path:
                data["image_path"] = new_image_path
                stats["images_saved"] += 1
            else:
                stats["images_skipped"] += 1

            if existing:
                repository.update_store_product(product_id, data)
                stats["updated"] += 1
                print(f"Updated  {product_id} -- {saree_name}  [{image_status}]")
            else:
                repository.create_store_product(data)
                stats["inserted"] += 1
                print(f"Inserted {product_id} -- {saree_name}  [{image_status}]")

    if deactivate_others:
        stats["deactivated"] = repository.deactivate_all_except_category(category)

    return stats


def main() -> int:
    parser = argparse.ArgumentParser(description="Import the saree dataset into store_products.")
    parser.add_argument("csv_path", nargs="?", default=str(DEFAULT_CSV), help="Path to the saree CSV file.")
    parser.add_argument("--images-dir", default=None, help="Folder containing the saree photos (defaults to an 'images' folder next to the CSV).")
    parser.add_argument("--category", default="Saree", help="Category value to store these products under (default: Saree).")
    parser.add_argument("--gender", default="Female", help="Gender value to store these products under (default: Female).")
    parser.add_argument("--no-deactivate-others", action="store_true", help="Do NOT deactivate existing non-saree products (they stay visible in the customer catalog alongside the sarees).")
    args = parser.parse_args()

    csv_path = Path(args.csv_path)
    images_dir = Path(args.images_dir) if args.images_dir else csv_path.parent / "images"

    stats = load_csv(
        csv_path=csv_path,
        images_dir=images_dir,
        category=args.category,
        gender=args.gender,
        deactivate_others=not args.no_deactivate_others,
    )

    total = stats["inserted"] + stats["updated"]
    print(
        f"\nDone. {total} saree(s) processed from {csv_path} "
        f"({stats['inserted']} inserted, {stats['updated']} updated, {stats['errors']} skipped due to errors)."
    )
    print(f"Images: {stats['images_saved']} saved, {stats['images_skipped']} skipped (already present or missing source file).")
    if not args.no_deactivate_others:
        print(f"Deactivated {stats['deactivated']} existing non-saree product(s) so the customer catalog is saree-focused.")
        print("(They still exist in the database -- reactivate any of them anytime from the admin panel.)")

    return 0 if total > 0 else 1


if __name__ == "__main__":
    sys.exit(main())
