# SnapRetail Store Database

This starter database is designed for the SnapRetail Mirror project.

## What it contains

- `store_products`: actual SnapRetail catalog products, including image path, gender, color, style, occasion, price, sizes and stock.
- `customer_profiles`: customer profile information for the current personalization flow.
- `admin_users`: admin accounts for the store dashboard.
- `designer_users`: password-hashed fashion designer accounts managed by admins.
- `custom_orders`: customer outfit specifications, reference-image filenames, assignment, status, designer submission, and admin review feedback.

Custom-order records and workflow state use the same PostgreSQL database
as the catalog. Validated reference and final-design image bytes are stored
in `custom_order_files` (`BYTEA`). FastAPI serves them only to the submitting
customer, an admin, or the order's assigned designer; local image files are
temporary validation staging and are removed after the database write.

## Files

- `schema.sql` - PostgreSQL table/index definitions.
- `seed_products.sql` - sample SnapRetail catalog data.
- `snapretail_products.csv` - easy-to-edit product catalog.

## PostgreSQL setup

1. Create a database, for example `snap_retail_mirror`.
2. Run `schema.sql`.
3. Run `seed_products.sql`.

Example:

psql -U postgres -d snap_retail_mirror -f schema.sql
psql -U postgres -d snap_retail_mirror -f seed_products.sql

## Product images

Create this folder in the web app's static/public assets:

`products/`

Then put the corresponding actual product photos there, for example:

`products/SR-F001.jpg`
`products/SR-F002.jpg`

The catalog intentionally starts with placeholder image paths. Replace them with your own SnapRetail product photos.

## Recommendation logic

The intended flow is:

Customer profile + camera analysis -> filter SnapRetail products -> rank suitable products -> show actual product image, price, sizes and reason.

The AI should recommend products from `store_products`; it should not invent products that are not in the catalog.

## Admin

For the real application, admin passwords must be stored using a secure password-hashing method (such as Argon2/bcrypt). Do not put plaintext passwords into the database or source code.

## MIRRORA clothing dataset (dresses, kurtis, tops, shirts, jackets, jeans...)

`db/dresses_dataset/` holds 40 garments (`MIRRORA_Dresses_Catalog.csv` + `images/`).
They are loaded into `store_products` automatically every time the app starts
(insert-only, so admin edits are never overwritten). To run it by hand:

    python -m scripts.import_dresses_dataset                    # add missing products
    python -m scripts.import_dresses_dataset --update-existing  # also refresh text fields from the CSV

Set `SEED_DRESSES_ON_STARTUP=false` in `.env` to turn the startup seed off.
Categories map to the try-on tabs: Dress (dresses, kurtis), Shirt (shirts, t-shirts),
Top (blouses, tops, crop tops, hoodies, jackets), Bottom (jeans/pants).
Names, prices, sizes and stock in the CSV are placeholders - edit them in the admin panel.
