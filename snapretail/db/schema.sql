-- SnapRetail Store Database
-- PostgreSQL 13+
-- Creates the catalog used by the SnapRetail recommendation engine.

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
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS idx_store_products_gender ON store_products(gender);
CREATE INDEX IF NOT EXISTS idx_store_products_category ON store_products(category);
CREATE INDEX IF NOT EXISTS idx_store_products_color ON store_products(primary_color);
CREATE INDEX IF NOT EXISTS idx_store_products_active ON store_products(is_active);

-- Optional customer profiles for the customer session/history.
CREATE TABLE IF NOT EXISTS customer_profiles (
    id SERIAL PRIMARY KEY,
    name VARCHAR(100) NOT NULL,
    age INTEGER NOT NULL CHECK (age BETWEEN 5 AND 120),
    gender VARCHAR(30) NOT NULL CHECK (gender IN ('Male','Female','Other','Prefer not to say')),
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
);

-- Admin accounts for the SnapRetail Store dashboard.
-- For a production system, store a properly hashed password, never plaintext.
CREATE TABLE IF NOT EXISTS admin_users (
    id SERIAL PRIMARY KEY,
    username VARCHAR(80) UNIQUE NOT NULL,
    password_hash TEXT NOT NULL,
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
);

-- Designer accounts are created by an authenticated admin.
CREATE TABLE IF NOT EXISTS designer_users (
    id SERIAL PRIMARY KEY,
    username VARCHAR(80) UNIQUE NOT NULL,
    password_hash TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- Customer custom-design workflow.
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

-- Validated custom-order image bytes are persisted in PostgreSQL and
-- served only after role/ownership checks in the FastAPI media route.
CREATE TABLE IF NOT EXISTS custom_order_files (
    id SERIAL PRIMARY KEY,
    order_id INTEGER NOT NULL REFERENCES custom_orders(id) ON DELETE CASCADE,
    filename VARCHAR(255) UNIQUE NOT NULL,
    file_kind VARCHAR(20) NOT NULL CHECK (file_kind IN ('reference', 'design')),
    content BYTEA NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_custom_order_files_order ON custom_order_files(order_id);
