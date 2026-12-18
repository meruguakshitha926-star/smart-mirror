"""
scripts/import_dresses_dataset.py

Imports the MIRRORA clothing dataset (40 garments: dresses, kurtis,
blouses, tops, crop tops, hoodies, jackets, shirts, t-shirts, jeans/
pants) into the EXISTING `store_products` table, so the products show
up in the admin panel AND in the Virtual Try-On Studio tabs.

Category mapping (matches the try-on tabs in web/static/app.js and the
category routing in ai/free_tryon.py):
    Dress  -> dresses, kurtis                   (Dresses tab)
    Shirt  -> shirts, t-shirts                  (Shirts & Tops tab)
    Top    -> blouses, tops, crop tops, hoodies, jackets (Shirts & Tops tab)
    Bottom -> pants / jeans                     (Pants tab)

Safe to re-run: `product_id` is the unique key.
  - default            : insert missing products, leave existing rows
                         (and any admin edits / re-uploaded photos) alone.
  - --update-existing  : also refresh text fields from the CSV.
Nothing is ever deleted or deactivated.

Each source JPG is tiny (~136x164) and some crops carry a stray
filename label in the top few pixels. Before saving, the image is
cleaned of that label strip and upscaled (Lanczos) so the card /
try-on rendering is smooth instead of tiny and blocky.

Usage:
    python -m scripts.import_dresses_dataset
    python -m scripts.import_dresses_dataset --update-existing
    python -m scripts.import_dresses_dataset path/to/catalog.csv --images-dir path/to/images
"""

from __future__ import annotations

import argparse
import csv
import io
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageFilter

from config import PRODUCT_IMAGES_DIR
from database import repository
from database.postgres_pool import db_pool
from utils.image_validate import ImageValidationError, validate_and_save_product_image
from utils.logger import get_logger

logger = get_logger("import_dresses_dataset")

DATASET_DIR = Path(__file__).resolve().parent.parent / "db" / "dresses_dataset"
DEFAULT_CSV = DATASET_DIR / "MIRRORA_Dresses_Catalog.csv"
UPSCALE = 3
LABEL_ROWS = 8  # height of the stray filename label some crops have


def _parse_sizes(raw: str) -> list[str]:
    cleaned = (raw or "").strip().strip("{}")
    return [s.strip() for s in cleaned.split(",") if s.strip()]


def _prepare_image_bytes(path: Path) -> bytes:
    """Strip the stray label strip (if present) and upscale."""
    img = Image.open(path).convert("RGB")
    arr = np.asarray(img).astype(int)
    bg = np.median(arr[:, :4].reshape(-1, 3), axis=0)
    diff = np.abs(arr - bg).sum(axis=2) > 90  # non-background pixels
    # Label present = ink in the first rows followed by a blank gap.
    if diff[:LABEL_ROWS].any() and not diff[LABEL_ROWS:LABEL_ROWS + 2].any():
        arr[: LABEL_ROWS + 2] = bg
        img = Image.fromarray(arr.astype("uint8"))
    big = img.resize((img.width * UPSCALE, img.height * UPSCALE), Image.LANCZOS)
    big = big.filter(ImageFilter.UnsharpMask(radius=1.2, percent=60, threshold=2))
    buf = io.BytesIO()
    big.save(buf, format="JPEG", quality=92)
    return buf.getvalue()


def _has_real_image_on_disk(image_path: str | None) -> bool:
    if not image_path or not image_path.startswith("/uploads/products/"):
        return False
    name = Path(image_path).name
    if "/" in name or "\\" in name or name in ("..", "."):
        return False
    return (PRODUCT_IMAGES_DIR / name).exists()


def load_dataset(csv_path: Path = DEFAULT_CSV, images_dir: Path | None = None, update_existing: bool = False, quiet: bool = False) -> dict[str, int]:
    """Importer used by both the CLI and the optional startup auto-seed.
    Assumes the DB pool is already initialised and schema created."""
    images_dir = images_dir or (csv_path.parent / "images")
    stats = {"inserted": 0, "updated": 0, "unchanged": 0, "errors": 0}
    say = (lambda *_a, **_k: None) if quiet else print

    with csv_path.open(newline="", encoding="utf-8-sig") as f:
        for row in csv.DictReader(f):
            pid = (row.get("product_id") or "").strip()
            try:
                existing = repository.get_product_by_product_id(pid)
                if existing and not update_existing and _has_real_image_on_disk(existing.get("image_path")):
                    stats["unchanged"] += 1
                    continue

                data = {
                    "product_id": pid,
                    "product_name": row["product_name"],
                    "category": row["category"],
                    "sub_category": row.get("sub_category"),
                    "gender": row["gender"],
                    "primary_color": row["primary_color"],
                    "secondary_color": row.get("secondary_color"),
                    "style": row.get("style"),
                    "occasion": row.get("occasion"),
                    "season": row.get("season"),
                    "age_group": row.get("age_group"),
                    "price": float(row["price"]),
                    "available_sizes": _parse_sizes(row.get("available_sizes", "")),
                    "stock_quantity": int(row["stock_quantity"]),
                    "description": row.get("description"),
                    "is_active": True,
                }
                if not _has_real_image_on_disk(existing.get("image_path") if existing else None):
                    saved = validate_and_save_product_image(_prepare_image_bytes(images_dir / row["image_file"].strip()))
                    data["image_path"] = saved.url_path

                if existing:
                    if not update_existing:
                        # Row exists but its photo was missing: only repair the image.
                        data = {"image_path": data["image_path"]}
                    repository.update_store_product(pid, data)
                    stats["updated"] += 1
                    say(f"Updated  {pid} -- {row['product_name']}")
                else:
                    repository.create_store_product(data)
                    stats["inserted"] += 1
                    say(f"Inserted {pid} -- {row['product_name']}")
            except (ImageValidationError, OSError, KeyError, ValueError):
                logger.exception("Skipping %s", pid or "<row>")
                stats["errors"] += 1
    return stats


def main() -> int:
    ap = argparse.ArgumentParser(description="Import the MIRRORA clothing dataset into store_products.")
    ap.add_argument("csv_path", nargs="?", default=str(DEFAULT_CSV))
    ap.add_argument("--images-dir", default=None)
    ap.add_argument("--update-existing", action="store_true", help="Also overwrite text fields of products that already exist.")
    args = ap.parse_args()

    if not db_pool.initialize():
        print("Could not connect to PostgreSQL. Check your POSTGRES_* environment variables.")
        return 1
    repository.initialize_schema()
    csv_path = Path(args.csv_path)
    stats = load_dataset(csv_path, Path(args.images_dir) if args.images_dir else None, args.update_existing)
    print(f"\nDone: {stats['inserted']} inserted, {stats['updated']} updated, {stats['unchanged']} already present, {stats['errors']} errors.")
    return 0 if stats["errors"] == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
