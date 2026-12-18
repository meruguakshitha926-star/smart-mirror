"""
database/repository.py
All SQL lives here. Every public function is synchronous (blocking) by
design â€” callers MUST invoke these through utils.async_executor.executor
from background tasks, never directly from the camera thread.
"""

from __future__ import annotations

import json
from typing import Any, Optional

from database.postgres_pool import db_pool
from utils.logger import get_logger

logger = get_logger("repository")

# SnapRetail Store tables, merged into the same PostgreSQL database as
# the original prototype tables below (same pool, same schema-init
# call). Adapted from the uploaded schema.sql: SERIAL PKs to match the
# existing convention, IF NOT EXISTS everywhere so this stays idempotent.
_STORE_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS store_products (
    id SERIAL PRIMARY KEY,
    product_id VARCHAR(30) UNIQUE NOT NULL,
    product_name VARCHAR(150) NOT NULL,
    category VARCHAR(50) NOT NULL,
    sub_category VARCHAR(80),
    gender VARCHAR(30) NOT NULL CHECK (gender IN ('Male','Female','Other','Unisex')),
    primary_color VARCHAR(50) NOT NULL,
    secondary_color VARCHAR(50),
    style VARCHAR(80),
    occasion VARCHAR(80),
    season VARCHAR(50),
    age_group VARCHAR(50),
    price NUMERIC(10,2) NOT NULL CHECK (price >= 0),
    available_sizes TEXT[] DEFAULT '{}',
    stock_quantity INTEGER NOT NULL DEFAULT 0 CHECK (stock_quantity >= 0),
    image_path VARCHAR(255),
    description TEXT,
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_store_products_gender ON store_products(gender);
CREATE INDEX IF NOT EXISTS idx_store_products_category ON store_products(category);
CREATE INDEX IF NOT EXISTS idx_store_products_color ON store_products(primary_color);
CREATE INDEX IF NOT EXISTS idx_store_products_active ON store_products(is_active);

CREATE TABLE IF NOT EXISTS customer_profiles (
    id SERIAL PRIMARY KEY,
    name VARCHAR(100) NOT NULL,
    age INTEGER NOT NULL CHECK (age BETWEEN 5 AND 120),
    gender VARCHAR(30) NOT NULL CHECK (gender IN ('Male','Female','Other','Prefer not to say')),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- password_hash always stores a bcrypt hash, never plaintext.
CREATE TABLE IF NOT EXISTS admin_users (
    id SERIAL PRIMARY KEY,
    username VARCHAR(80) UNIQUE NOT NULL,
    password_hash TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS designer_users (
    id SERIAL PRIMARY KEY,
    username VARCHAR(80) UNIQUE NOT NULL,
    password_hash TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS custom_orders (
    id SERIAL PRIMARY KEY,
    customer_id INTEGER NOT NULL REFERENCES customer_profiles(id) ON DELETE RESTRICT,
    outfit_type VARCHAR(100) NOT NULL,
    color VARCHAR(100) NOT NULL,
    fabric VARCHAR(120) NOT NULL,
    style VARCHAR(120) NOT NULL,
    stones VARCHAR(120) NOT NULL,
    embroidery VARCHAR(120) NOT NULL,
    notes TEXT NOT NULL DEFAULT '',
    reference_images JSONB NOT NULL DEFAULT '[]'::jsonb,
    designer_id INTEGER REFERENCES designer_users(id) ON DELETE SET NULL,
    design_image_filename VARCHAR(255),
    designer_note TEXT,
    admin_feedback TEXT,
    status VARCHAR(30) NOT NULL DEFAULT 'pending'
        CHECK (status IN ('pending', 'assigned', 'in_progress', 'submitted', 'revision_requested', 'approved')),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_custom_orders_status ON custom_orders(status);
CREATE INDEX IF NOT EXISTS idx_custom_orders_designer ON custom_orders(designer_id);
CREATE INDEX IF NOT EXISTS idx_custom_orders_customer ON custom_orders(customer_id);

CREATE TABLE IF NOT EXISTS custom_order_files (
    id SERIAL PRIMARY KEY,
    order_id INTEGER NOT NULL REFERENCES custom_orders(id) ON DELETE CASCADE,
    filename VARCHAR(255) UNIQUE NOT NULL,
    file_kind VARCHAR(20) NOT NULL CHECK (file_kind IN ('reference', 'design', 'generated', 'tryon')),
    content BYTEA NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_custom_order_files_order ON custom_order_files(order_id);

-- Per-product size chart for the Size/Fit recommendation engine (Step
-- B of the try-on upgrade). One row per size per product, so different
-- products/brands can each have their own chart. A product with no
-- rows here simply falls back to a generic default chart in
-- ai/measurement_engine.py â€” this table is optional, not required.
CREATE TABLE IF NOT EXISTS product_size_charts (
    id SERIAL PRIMARY KEY,
    product_id VARCHAR(30) NOT NULL REFERENCES store_products(product_id) ON DELETE CASCADE,
    size VARCHAR(10) NOT NULL,
    chest_min_cm NUMERIC(5,1),
    chest_max_cm NUMERIC(5,1),
    waist_min_cm NUMERIC(5,1),
    waist_max_cm NUMERIC(5,1),
    hip_min_cm NUMERIC(5,1),
    hip_max_cm NUMERIC(5,1),
    shoulder_min_cm NUMERIC(5,1),
    shoulder_max_cm NUMERIC(5,1),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (product_id, size)
);

CREATE INDEX IF NOT EXISTS idx_size_charts_product_id ON product_size_charts(product_id);

-- Shopping cart (Step G â€” this project had no cart/billing at all
-- before this table; flagged in the original inspection report).
-- One row per (customer, product, size) combination; adding the same
-- product+size again just increments quantity rather than duplicating
-- a row (see repository.add_to_cart's ON CONFLICT clause).
CREATE TABLE IF NOT EXISTS cart_items (
    id SERIAL PRIMARY KEY,
    customer_id INTEGER NOT NULL REFERENCES customer_profiles(id) ON DELETE CASCADE,
    product_id VARCHAR(30) NOT NULL REFERENCES store_products(product_id) ON DELETE CASCADE,
    size VARCHAR(10),
    quantity INTEGER NOT NULL DEFAULT 1 CHECK (quantity > 0),
    added_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (customer_id, product_id, size)
);

CREATE INDEX IF NOT EXISTS idx_cart_items_customer_id ON cart_items(customer_id);

-- Saree catalog integration: additive, nullable columns so every
-- existing (non-saree) row is completely unaffected â€” they just get
-- NULL here. Sarees don't need S/M/L/XL (see store_products.available_sizes,
-- populated with a single 'Free Size' entry for these instead of adding
-- a schema constraint that would only fit one category of product).
ALTER TABLE store_products ADD COLUMN IF NOT EXISTS fabric VARCHAR(120);
ALTER TABLE store_products ADD COLUMN IF NOT EXISTS pattern VARCHAR(150);
ALTER TABLE store_products ADD COLUMN IF NOT EXISTS blouse_piece BOOLEAN;
"""

# customer_profiles gets one new optional column: the shopper's own
# height, used purely as a calibration reference for the size
# recommendation engine (see ai/measurement_engine.py). Nothing reads
# or requires it outside that feature, so existing profile rows/flows
# are completely unaffected.
_SIZE_CHART_ALTER_SQL = """
ALTER TABLE customer_profiles ADD COLUMN IF NOT EXISTS height_cm NUMERIC(5,1);
"""

# Recommendations gets three new columns so a result links back to the
# customer profile and records exactly which catalog product_ids were
# shown (auditable, and the frontend/PDF never have to re-derive it).
_STORE_SCHEMA_ALTER_SQL = """
ALTER TABLE recommendations ADD COLUMN IF NOT EXISTS customer_id INTEGER REFERENCES customer_profiles(id) ON DELETE SET NULL;
ALTER TABLE recommendations ADD COLUMN IF NOT EXISTS recommended_products JSONB;
ALTER TABLE recommendations ADD COLUMN IF NOT EXISTS complete_the_look JSONB;
CREATE INDEX IF NOT EXISTS idx_recommendations_customer_id ON recommendations (customer_id);
"""

# AI-assisted custom orders: reuse custom_orders / custom_order_files.
# Three additive, nullable columns for the generated garment, the
# try-on result and the prompt sent to Sana, and the file_kind CHECK is
# widened (idempotently) to allow 'generated' and 'tryon' blobs next to
# 'reference' and 'design'. Existing rows are untouched.
_CUSTOM_ORDER_AI_ALTER_SQL = """
ALTER TABLE custom_orders ADD COLUMN IF NOT EXISTS generated_image_filename VARCHAR(255);
ALTER TABLE custom_orders ADD COLUMN IF NOT EXISTS tryon_image_filename VARCHAR(255);
ALTER TABLE custom_orders ADD COLUMN IF NOT EXISTS generation_prompt TEXT;
DO $$
BEGIN
    IF EXISTS (
        SELECT 1 FROM pg_constraint
        WHERE conname = 'custom_order_files_file_kind_check'
          AND pg_get_constraintdef(oid) NOT LIKE '%generated%'
    ) THEN
        ALTER TABLE custom_order_files DROP CONSTRAINT custom_order_files_file_kind_check;
        ALTER TABLE custom_order_files ADD CONSTRAINT custom_order_files_file_kind_check
            CHECK (file_kind IN ('reference', 'design', 'generated', 'tryon'));
    END IF;
END $$;
"""

_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS users (
    id SERIAL PRIMARY KEY,
    session_token VARCHAR(64) UNIQUE NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS products (
    id SERIAL PRIMARY KEY,
    name VARCHAR(255) NOT NULL,
    category VARCHAR(100),
    color_hex VARCHAR(7),
    metadata JSONB,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS recommendations (
    id SERIAL PRIMARY KEY,
    user_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    skin_tone_hex VARCHAR(7),
    clothing_type VARCHAR(100),
    clothing_color_hex VARCHAR(7),
    openrouter_response JSONB,
    fal_image_url TEXT,
    snapshot_path TEXT,
    pdf_path TEXT,
    qr_path TEXT
);

CREATE INDEX IF NOT EXISTS idx_recommendations_created_at ON recommendations (created_at DESC);
CREATE INDEX IF NOT EXISTS idx_recommendations_user_id ON recommendations (user_id);
"""


def initialize_schema() -> None:
    """Create tables/indexes if they don't already exist. Safe to call
    on every app startup (idempotent, IF NOT EXISTS everywhere)."""
    with db_pool.get_cursor(commit=True, dict_cursor=False) as cur:
        cur.execute(_SCHEMA_SQL)
        # Store tables first (customer_profiles is referenced by the
        # ALTER below), then widen `recommendations` to link to them.
        cur.execute(_STORE_SCHEMA_SQL)
        cur.execute(_STORE_SCHEMA_ALTER_SQL)
        cur.execute(_SIZE_CHART_ALTER_SQL)
        cur.execute(_CUSTOM_ORDER_AI_ALTER_SQL)
    logger.info("Database schema verified/created (including SnapRetail Store tables)")


def get_or_create_user(session_token: str) -> int:
    with db_pool.get_cursor(commit=True) as cur:
        cur.execute(
            """
            INSERT INTO users (session_token)
            VALUES (%s)
            ON CONFLICT (session_token) DO UPDATE SET session_token = EXCLUDED.session_token
            RETURNING id
            """,
            (session_token,),
        )
        row = cur.fetchone()
        return row["id"]


def insert_product(name: str, category: str, color_hex: Optional[str], metadata: Optional[dict] = None) -> int:
    with db_pool.get_cursor(commit=True) as cur:
        cur.execute(
            """
            INSERT INTO products (name, category, color_hex, metadata)
            VALUES (%s, %s, %s, %s)
            RETURNING id
            """,
            (name, category, color_hex, json.dumps(metadata or {})),
        )
        row = cur.fetchone()
        return row["id"]


def insert_recommendation(
    user_id: Optional[int],
    skin_tone_hex: Optional[str],
    clothing_type: Optional[str],
    clothing_color_hex: Optional[str],
    openrouter_response: Optional[dict],
    fal_image_url: Optional[str] = None,
    snapshot_path: Optional[str] = None,
    pdf_path: Optional[str] = None,
    qr_path: Optional[str] = None,
    customer_id: Optional[int] = None,
    recommended_products: Optional[list] = None,
    complete_the_look: Optional[list] = None,
) -> int:
    with db_pool.get_cursor(commit=True) as cur:
        cur.execute(
            """
            INSERT INTO recommendations (
                user_id, skin_tone_hex, clothing_type, clothing_color_hex,
                openrouter_response, fal_image_url, snapshot_path, pdf_path, qr_path,
                customer_id, recommended_products, complete_the_look
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            RETURNING id
            """,
            (
                user_id, skin_tone_hex, clothing_type, clothing_color_hex,
                json.dumps(openrouter_response or {}), fal_image_url,
                snapshot_path, pdf_path, qr_path,
                customer_id, json.dumps(recommended_products or []),
                json.dumps(complete_the_look or []),
            ),
        )
        row = cur.fetchone()
        logger.info("Recommendation %s stored for user_id=%s customer_id=%s", row["id"], user_id, customer_id)
        return row["id"]


def update_recommendation_fal_url(recommendation_id: int, fal_image_url: str) -> None:
    with db_pool.get_cursor(commit=True) as cur:
        cur.execute(
            "UPDATE recommendations SET fal_image_url = %s WHERE id = %s",
            (fal_image_url, recommendation_id),
        )


def get_recent_recommendations(limit: int = 20) -> list[dict[str, Any]]:
    with db_pool.get_cursor() as cur:
        cur.execute(
            "SELECT * FROM recommendations ORDER BY created_at DESC LIMIT %s",
            (limit,),
        )
        return list(cur.fetchall())


def get_recommendation_history_for_user(user_id: int, limit: int = 50) -> list[dict[str, Any]]:
    with db_pool.get_cursor() as cur:
        cur.execute(
            "SELECT * FROM recommendations WHERE user_id = %s ORDER BY created_at DESC LIMIT %s",
            (user_id, limit),
        )
        return list(cur.fetchall())


# ========================================================================
# SnapRetail Store â€” product catalog CRUD
# ========================================================================
_PRODUCT_COLUMNS = (
    "product_id", "product_name", "category", "sub_category", "gender",
    "primary_color", "secondary_color", "style", "occasion", "season",
    "age_group", "price", "available_sizes", "stock_quantity",
    "image_path", "description", "is_active",
    "fabric", "pattern", "blouse_piece",
)


def list_products(
    only_active: bool = False,
    gender: Optional[str] = None,
    category: Optional[str] = None,
    search: Optional[str] = None,
    limit: int = 500,
    offset: int = 0,
) -> list[dict[str, Any]]:
    """Admin/product-listing query. Parameterized throughout â€” never
    interpolate user input into SQL text."""
    clauses: list[str] = []
    params: list[Any] = []

    if only_active:
        clauses.append("is_active = TRUE")
    if gender:
        clauses.append("(gender = %s OR gender = 'Unisex')")
        params.append(gender)
    if category:
        clauses.append("category = %s")
        params.append(category)
    if search:
        clauses.append("(product_name ILIKE %s OR product_id ILIKE %s)")
        like = f"%{search}%"
        params.extend([like, like])

    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    query = (
        f"SELECT * FROM store_products {where} "
        "ORDER BY created_at DESC LIMIT %s OFFSET %s"
    )
    params.extend([limit, offset])

    with db_pool.get_cursor() as cur:
        cur.execute(query, tuple(params))
        return list(cur.fetchall())


def list_products_for_recommendation(gender: str) -> list[dict[str, Any]]:
    """The exact eligible pool for the recommendation engine: active,
    in stock, and gender-compatible (a shopper's gender or Unisex)."""
    with db_pool.get_cursor() as cur:
        cur.execute(
            """
            SELECT * FROM store_products
            WHERE is_active = TRUE
              AND stock_quantity > 0
              AND (gender = %s OR gender = 'Unisex')
            ORDER BY product_id
            """,
            (gender,),
        )
        return list(cur.fetchall())


def get_product_by_product_id(product_id: str) -> Optional[dict[str, Any]]:
    with db_pool.get_cursor() as cur:
        cur.execute("SELECT * FROM store_products WHERE product_id = %s", (product_id,))
        return cur.fetchone()


def get_products_by_product_ids(product_ids: list[str]) -> list[dict[str, Any]]:
    if not product_ids:
        return []
    with db_pool.get_cursor() as cur:
        cur.execute(
            "SELECT * FROM store_products WHERE product_id = ANY(%s)",
            (list(product_ids),),
        )
        return list(cur.fetchall())


def get_size_chart(product_id: str) -> list[dict[str, Any]]:
    """Returns this product's own size chart rows (S/M/L/XL with their
    cm ranges), or an empty list if none have been set up for it yet â€”
    callers (ai.measurement_engine) fall back to a generic default
    chart in that case, so an empty result is a normal, expected case,
    not an error."""
    with db_pool.get_cursor() as cur:
        cur.execute(
            "SELECT size, chest_min_cm, chest_max_cm, waist_min_cm, waist_max_cm, "
            "hip_min_cm, hip_max_cm, shoulder_min_cm, shoulder_max_cm "
            "FROM product_size_charts WHERE product_id = %s",
            (product_id,),
        )
        return list(cur.fetchall())


def add_to_cart(customer_id: int, product_id: str, size: Optional[str], quantity: int = 1) -> dict[str, Any]:
    """Adds an item to the cart, or increments quantity if this exact
    (customer, product, size) combination is already in it."""
    with db_pool.get_cursor(commit=True) as cur:
        cur.execute(
            "INSERT INTO cart_items (customer_id, product_id, size, quantity) "
            "VALUES (%s, %s, %s, %s) "
            "ON CONFLICT (customer_id, product_id, size) "
            "DO UPDATE SET quantity = cart_items.quantity + EXCLUDED.quantity "
            "RETURNING *",
            (customer_id, product_id, size, quantity),
        )
        return cur.fetchone()


def get_cart_items(customer_id: int) -> list[dict[str, Any]]:
    """Cart rows joined with their product's current name/price/image,
    so the cart always reflects up-to-date product info rather than a
    stale snapshot from when the item was added."""
    with db_pool.get_cursor() as cur:
        cur.execute(
            "SELECT ci.id, ci.product_id, ci.size, ci.quantity, ci.added_at, "
            "p.product_name, p.price, p.image_path, p.is_active, p.stock_quantity "
            "FROM cart_items ci "
            "JOIN store_products p ON p.product_id = ci.product_id "
            "WHERE ci.customer_id = %s "
            "ORDER BY ci.added_at DESC",
            (customer_id,),
        )
        return list(cur.fetchall())


def update_cart_item_quantity(customer_id: int, item_id: int, quantity: int) -> Optional[dict[str, Any]]:
    """Setting quantity to 0 or less removes the item entirely."""
    with db_pool.get_cursor(commit=True) as cur:
        if quantity <= 0:
            cur.execute(
                "DELETE FROM cart_items WHERE id = %s AND customer_id = %s RETURNING id",
                (item_id, customer_id),
            )
            return cur.fetchone()
        cur.execute(
            "UPDATE cart_items SET quantity = %s WHERE id = %s AND customer_id = %s RETURNING *",
            (quantity, item_id, customer_id),
        )
        return cur.fetchone()


def remove_cart_item(customer_id: int, item_id: int) -> bool:
    with db_pool.get_cursor(commit=True) as cur:
        cur.execute(
            "DELETE FROM cart_items WHERE id = %s AND customer_id = %s RETURNING id",
            (item_id, customer_id),
        )
        return cur.fetchone() is not None


_STRING_PRODUCT_COLUMNS = (
    "product_id", "product_name", "category", "sub_category", "gender",
    "primary_color", "secondary_color", "style", "occasion", "season",
    "age_group", "description", "fabric", "pattern",
)


def _normalize_product_data(data: dict[str, Any]) -> dict[str, Any]:
    """Trims stray whitespace on free-text product fields before they
    reach SQL. `category`/`gender`/`primary_color` etc. are compared
    with exact equality elsewhere (the recommendation FILTER's
    `gender = %s`, Complete-the-Look's category match), so a value
    saved with leading/trailing whitespace â€” e.g. from a script or API
    call that doesn't go through the admin form's own validation â€”
    would silently fail those comparisons without this. Blank optional
    fields are normalized to NULL rather than stored as ''. Never
    changes casing: that's a display/business value, not whitespace
    noise, and gender/category values are already validated elsewhere."""
    normalized = dict(data)
    required = {"product_id", "product_name", "category", "gender", "primary_color"}
    for col in _STRING_PRODUCT_COLUMNS:
        if col in normalized and isinstance(normalized[col], str):
            value = normalized[col].strip()
            normalized[col] = value if (value or col in required) else None
    return normalized


def create_store_product(data: dict[str, Any]) -> dict[str, Any]:
    data = _normalize_product_data(data)
    columns = [c for c in _PRODUCT_COLUMNS if c in data]
    values = [data[c] for c in columns]
    placeholders = ", ".join(["%s"] * len(columns))
    with db_pool.get_cursor(commit=True) as cur:
        cur.execute(
            f"INSERT INTO store_products ({', '.join(columns)}) "
            f"VALUES ({placeholders}) RETURNING *",
            tuple(values),
        )
        row = cur.fetchone()
        logger.info("Product created: %s (%s)", row["product_id"], row["product_name"])
        return row


def update_store_product(product_id: str, data: dict[str, Any]) -> Optional[dict[str, Any]]:
    """Partial update â€” only columns present in `data` are touched.
    `product_id` (the business key) itself is never changed here."""
    data = _normalize_product_data(data)
    columns = [c for c in _PRODUCT_COLUMNS if c in data and c != "product_id"]
    if not columns:
        return get_product_by_product_id(product_id)

    set_clause = ", ".join(f"{c} = %s" for c in columns)
    values = [data[c] for c in columns]
    with db_pool.get_cursor(commit=True) as cur:
        cur.execute(
            f"UPDATE store_products SET {set_clause}, updated_at = NOW() "
            "WHERE product_id = %s RETURNING *",
            (*values, product_id),
        )
        row = cur.fetchone()
        if row:
            logger.info("Product updated: %s", product_id)
        return row


def set_product_active(product_id: str, is_active: bool) -> Optional[dict[str, Any]]:
    """Soft delete / reactivate. Preferred over a hard DELETE so order
    history and past recommendations stay valid."""
    with db_pool.get_cursor(commit=True) as cur:
        cur.execute(
            "UPDATE store_products SET is_active = %s, updated_at = NOW() "
            "WHERE product_id = %s RETURNING *",
            (is_active, product_id),
        )
        row = cur.fetchone()
        if row:
            logger.info("Product %s set is_active=%s", product_id, is_active)
        return row


def deactivate_all_except_category(category: str) -> int:
    """Soft-deactivates every currently-active product NOT in the given
    category (used to make the customer catalog saree-focused after an
    import). Never deletes anything â€” rows, order history, and past
    recommendations are all untouched; an admin can reactivate any
    individual product at any time via set_product_active /
    POST /api/admin/products/{id}/activate. Returns the number of rows
    deactivated."""
    with db_pool.get_cursor(commit=True) as cur:
        cur.execute(
            "UPDATE store_products SET is_active = FALSE, updated_at = NOW() "
            "WHERE category != %s AND is_active = TRUE "
            "RETURNING product_id",
            (category,),
        )
        rows = cur.fetchall()
        logger.info("Deactivated %d product(s) outside category %r", len(rows), category)
        return len(rows)


def hard_delete_product(product_id: str) -> bool:
    """True DELETE â€” only used if the admin explicitly confirms and the
    product has never been referenced by a recommendation. Prefer
    set_product_active(False) in the UI."""
    with db_pool.get_cursor(commit=True) as cur:
        cur.execute("DELETE FROM store_products WHERE product_id = %s", (product_id,))
        return cur.rowcount > 0


def get_product_stats() -> dict[str, int]:
    from config import settings

    with db_pool.get_cursor() as cur:
        cur.execute(
            """
            SELECT
                COUNT(*) AS total,
                COUNT(*) FILTER (WHERE is_active) AS active,
                COUNT(*) FILTER (WHERE is_active AND stock_quantity = 0) AS out_of_stock,
                COUNT(*) FILTER (
                    WHERE is_active AND stock_quantity > 0 AND stock_quantity <= %s
                ) AS low_stock
            FROM store_products
            """,
            (settings.catalog.low_stock_threshold,),
        )
        row = cur.fetchone()
        return {
            "total_products": row["total"],
            "active_products": row["active"],
            "low_stock": row["low_stock"],
            "out_of_stock": row["out_of_stock"],
        }


def list_categories() -> list[str]:
    with db_pool.get_cursor() as cur:
        cur.execute("SELECT DISTINCT category FROM store_products ORDER BY category")
        return [r["category"] for r in cur.fetchall()]


# ========================================================================
# Customer profiles
# ========================================================================
def create_customer_profile(name: str, age: int, gender: str) -> dict[str, Any]:
    with db_pool.get_cursor(commit=True) as cur:
        cur.execute(
            """
            INSERT INTO customer_profiles (name, age, gender)
            VALUES (%s, %s, %s)
            RETURNING *
            """,
            (name, age, gender),
        )
        row = cur.fetchone()
        logger.info("Customer profile created id=%s name=%s", row["id"], name)
        return row


def get_customer_profile(customer_id: int) -> Optional[dict[str, Any]]:
    with db_pool.get_cursor() as cur:
        cur.execute("SELECT * FROM customer_profiles WHERE id = %s", (customer_id,))
        return cur.fetchone()


# ========================================================================
# Admin users
# ========================================================================
def get_admin_by_username(username: str) -> Optional[dict[str, Any]]:
    with db_pool.get_cursor() as cur:
        cur.execute("SELECT * FROM admin_users WHERE username = %s", (username,))
        return cur.fetchone()


def get_admin_by_id(admin_id: int) -> Optional[dict[str, Any]]:
    with db_pool.get_cursor() as cur:
        cur.execute("SELECT * FROM admin_users WHERE id = %s", (admin_id,))
        return cur.fetchone()


def create_admin_user(username: str, password_hash: str) -> dict[str, Any]:
    with db_pool.get_cursor(commit=True) as cur:
        cur.execute(
            """
            INSERT INTO admin_users (username, password_hash)
            VALUES (%s, %s)
            ON CONFLICT (username) DO UPDATE SET password_hash = EXCLUDED.password_hash
            RETURNING *
            """,
            (username, password_hash),
        )
        row = cur.fetchone()
        logger.info("Admin user created/updated: %s", username)
        return row


def create_designer_user(username: str, password_hash: str) -> Optional[dict[str, Any]]:
    with db_pool.get_cursor(commit=True) as cur:
        cur.execute(
            """
            INSERT INTO designer_users (username, password_hash)
            VALUES (%s, %s)
            ON CONFLICT (username) DO NOTHING
            RETURNING id, username, created_at
            """,
            (username, password_hash),
        )
        row = cur.fetchone()
        if row:
            logger.info("Designer account created: %s", username)
        return row


def get_designer_by_username(username: str) -> Optional[dict[str, Any]]:
    with db_pool.get_cursor() as cur:
        cur.execute("SELECT * FROM designer_users WHERE username = %s", (username,))
        return cur.fetchone()


def list_designer_users() -> list[dict[str, Any]]:
    with db_pool.get_cursor() as cur:
        cur.execute("SELECT id, username, created_at FROM designer_users ORDER BY username")
        return list(cur.fetchall())


def create_custom_order(
    data: dict[str, Any], reference_files: list[tuple[str, bytes]],
    generated_file: Optional[tuple[str, bytes]] = None,
    tryon_file: Optional[tuple[str, bytes]] = None,
) -> dict[str, Any]:
    """Inserts the order and all of its files in ONE transaction, so a
    request is never saved half-complete. generated_file / tryon_file
    are (filename, jpeg_bytes) for the AI-assisted flow; both optional,
    so the original plain submission keeps working unchanged."""
    with db_pool.get_cursor(commit=True) as cur:
        cur.execute(
            """
            INSERT INTO custom_orders (
                customer_id, outfit_type, color, fabric, style, stones,
                embroidery, notes, reference_images,
                generated_image_filename, tryon_image_filename, generation_prompt
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s::jsonb, %s, %s, %s)
            RETURNING *
            """,
            (
                data["customer_id"], data["outfit_type"], data["color"], data["fabric"],
                data["style"], data["stones"], data["embroidery"], data["notes"],
                json.dumps(data["reference_images"]),
                generated_file[0] if generated_file else None,
                tryon_file[0] if tryon_file else None,
                data.get("generation_prompt") or None,
            ),
        )
        row = cur.fetchone()
        if reference_files:
            cur.executemany(
                """
                INSERT INTO custom_order_files (order_id, filename, file_kind, content)
                VALUES (%s, %s, 'reference', %s)
                """,
                [(row["id"], filename, content) for filename, content in reference_files],
            )
        for kind, item in (("generated", generated_file), ("tryon", tryon_file)):
            if item:
                cur.execute(
                    "INSERT INTO custom_order_files (order_id, filename, file_kind, content) "
                    "VALUES (%s, %s, %s, %s)",
                    (row["id"], item[0], kind, item[1]),
                )
        logger.info("Custom order submitted id=%s customer_id=%s", row["id"], data["customer_id"])
        return row


def list_custom_orders() -> list[dict[str, Any]]:
    with db_pool.get_cursor() as cur:
        cur.execute(
            """
            SELECT co.*, cp.name AS customer_name, du.username AS designer_username
            FROM custom_orders co
            JOIN customer_profiles cp ON cp.id = co.customer_id
            LEFT JOIN designer_users du ON du.id = co.designer_id
            ORDER BY co.created_at DESC
            """
        )
        return list(cur.fetchall())


def list_customer_custom_orders(customer_id: int) -> list[dict[str, Any]]:
    with db_pool.get_cursor() as cur:
        cur.execute(
            """
            SELECT co.*, cp.name AS customer_name, du.username AS designer_username
            FROM custom_orders co
            JOIN customer_profiles cp ON cp.id = co.customer_id
            LEFT JOIN designer_users du ON du.id = co.designer_id
            WHERE co.customer_id = %s
            ORDER BY co.created_at DESC
            """,
            (customer_id,),
        )
        return list(cur.fetchall())


def get_custom_order(order_id: int) -> Optional[dict[str, Any]]:
    with db_pool.get_cursor() as cur:
        cur.execute(
            """
            SELECT co.*, cp.name AS customer_name, du.username AS designer_username
            FROM custom_orders co
            JOIN customer_profiles cp ON cp.id = co.customer_id
            LEFT JOIN designer_users du ON du.id = co.designer_id
            WHERE co.id = %s
            """,
            (order_id,),
        )
        return cur.fetchone()


def get_custom_order_file(order_id: int, filename: str, file_kind: str) -> Optional[bytes]:
    with db_pool.get_cursor() as cur:
        cur.execute(
            "SELECT content FROM custom_order_files "
            "WHERE order_id = %s AND filename = %s AND file_kind = %s",
            (order_id, filename, file_kind),
        )
        row = cur.fetchone()
        return bytes(row["content"]) if row else None


def list_designer_custom_orders(designer_id: int) -> list[dict[str, Any]]:
    with db_pool.get_cursor() as cur:
        cur.execute(
            """
            SELECT co.*, cp.name AS customer_name, du.username AS designer_username
            FROM custom_orders co
            JOIN customer_profiles cp ON cp.id = co.customer_id
            JOIN designer_users du ON du.id = co.designer_id
            WHERE co.designer_id = %s
            ORDER BY co.updated_at DESC
            """,
            (designer_id,),
        )
        return list(cur.fetchall())


def assign_custom_order(order_id: int, designer_id: int) -> Optional[dict[str, Any]]:
    with db_pool.get_cursor(commit=True) as cur:
        cur.execute(
            """
            UPDATE custom_orders
            SET designer_id = %s, status = 'assigned', updated_at = NOW()
            WHERE id = %s AND status NOT IN ('submitted', 'approved')
            RETURNING *
            """,
            (designer_id, order_id),
        )
        return cur.fetchone()


def set_designer_order_status(order_id: int, designer_id: int, status: str) -> Optional[dict[str, Any]]:
    with db_pool.get_cursor(commit=True) as cur:
        cur.execute(
            """
            UPDATE custom_orders
            SET status = %s, updated_at = NOW()
            WHERE id = %s AND designer_id = %s
              AND status IN ('assigned', 'in_progress', 'revision_requested')
            RETURNING *
            """,
            (status, order_id, designer_id),
        )
        return cur.fetchone()


def submit_designer_order(
    order_id: int, designer_id: int, design_image_filename: str,
    design_image_content: bytes, designer_note: str,
) -> Optional[dict[str, Any]]:
    with db_pool.get_cursor(commit=True) as cur:
        cur.execute(
            """
            UPDATE custom_orders
            SET design_image_filename = %s, designer_note = %s,
                status = 'submitted', updated_at = NOW()
            WHERE id = %s AND designer_id = %s
              AND status IN ('assigned', 'in_progress', 'revision_requested')
            RETURNING *
            """,
            (design_image_filename, designer_note, order_id, designer_id),
        )
        row = cur.fetchone()
        if row:
            cur.execute(
                "DELETE FROM custom_order_files WHERE order_id = %s AND file_kind = 'design'",
                (order_id,),
            )
            cur.execute(
                """
                INSERT INTO custom_order_files (order_id, filename, file_kind, content)
                VALUES (%s, %s, 'design', %s)
                """,
                (order_id, design_image_filename, design_image_content),
            )
        return row


def review_custom_order(order_id: int, status: str, feedback: str) -> Optional[dict[str, Any]]:
    with db_pool.get_cursor(commit=True) as cur:
        cur.execute(
            """
            UPDATE custom_orders
            SET status = %s, admin_feedback = %s, updated_at = NOW()
            WHERE id = %s AND status = 'submitted'
            RETURNING *
            """,
            (status, feedback, order_id),
        )
        return cur.fetchone()


def count_admin_users() -> int:
    with db_pool.get_cursor() as cur:
        cur.execute("SELECT COUNT(*) AS n FROM admin_users")
        return cur.fetchone()["n"]
