# SnapRetail Smart Store — Setup Guide

Simple, step-by-step. For architecture/reference details see `README.md`.

## 1. Install PostgreSQL (skip if you already have it)

**macOS (Homebrew):**
```bash
brew install postgresql@16
brew services start postgresql@16
```

**Ubuntu/Debian:**
```bash
sudo apt-get update
sudo apt-get install -y postgresql postgresql-contrib
sudo service postgresql start
```

**Or Docker (any OS):**
```bash
docker run --name snapretail-db -e POSTGRES_PASSWORD=change-me \
  -p 5432:5432 -d postgres:16
```

## 2. Create the database

```bash
createdb snap_retail_mirror
# or, with Docker:
docker exec -it snapretail-db createdb -U postgres snap_retail_mirror
```

## 3. Set up Python

```bash
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements-web.txt
```

If you're on CPU-only hardware, the default `torch` install in
`requirements-web.txt` is already CPU-only — no extra steps.

## 4. Configure environment variables

```bash
cp .env.example .env
```

Open `.env` and set, at minimum:
- `POSTGRES_HOST`, `POSTGRES_PORT`, `POSTGRES_DB`, `POSTGRES_USER`, `POSTGRES_PASSWORD`
- `ADMIN_JWT_SECRET` and `CUSTOMER_SESSION_SECRET` — generate each with:
  ```bash
  python -c "import secrets; print(secrets.token_hex(32))"
  ```
- `OPENROUTER_API_KEY` (optional but recommended — without it the app
  still works, using heuristic-only recommendations)

Virtual try-on needs no API key at all — it runs entirely locally
(rembg + your existing pose model + OpenCV). Nothing to configure.

Then load the file into your shell (any of these work):
```bash
export $(grep -v '^#' .env | xargs)
# or: pip install python-dotenv && python -m dotenv run -- <command>
```

## 5. Seed the database

```bash
python -m scripts.seed_products
```
This creates the schema (if not already present) and loads all 15
products from `db/snapretail_products.csv`.

```bash
python -m scripts.seed_admin --username admin
```
You'll be prompted for a password (min. 8 characters) — it's bcrypt-hashed
before it touches the database.

## 6. Run the app

```bash
uvicorn web.main:app --host 0.0.0.0 --port 8000 --reload
```

Open **http://localhost:8000**.

## 7. Adding products through the admin panel

1. Landing page → **Admin Login** → sign in with the account from step 5.
2. **Add Product** tab → fill in the form (Product ID must be unique,
   e.g. `SR-F008`) → optionally upload a photo (JPEG/PNG/WEBP, ≤5MB) →
   **Add Product**.
3. The product appears immediately in the **Products** tab and becomes
   eligible for customer recommendations as soon as it's active and has
   stock > 0.

To edit: **Products** tab → **Edit** on any row → change fields (and
optionally replace the photo) → **Save Changes**. To remove a product
from sale without deleting its history: **Delete** (this deactivates it;
use **Reactivate** to bring it back).

## 8. Manual QA checklist

A quick pass to confirm everything works after any change:

1. **Landing page** loads, shows Customer/Admin Login buttons.
2. **Customer login**: submit with empty name → inline error. Submit
   age `999` → inline error. Submit valid data → advances to camera.
3. **Admin login**: wrong password → error message, stays on form.
   Correct password → dashboard.
4. **Admin auth protection**: open a private/incognito tab, try
   `fetch('/api/admin/products')` from devtools console (no login) →
   expect `401`.
5. **Add product**: fill the form, upload a real image → appears in the
   Products table with the photo, correct price/stock/sizes.
6. **Edit product**: change price and stock → table updates.
7. **Delete / reactivate**: delete a product → it disappears from
   `/api/products` (customer-facing) but stays in the admin table marked
   Inactive; reactivate → reappears.
8. **Invalid image upload**: try uploading a renamed `.txt` file as a
   product photo → rejected with a clear error, nothing saved.
9. **Inventory tab**: stock levels and In/Low/Out-of-Stock badges match
   the Products tab.
10. **Camera**: Start Camera → browser prompts for permission → grant →
    live preview appears.
11. **Capture & Analyze**: capture a photo of yourself → skin tone /
    garment color swatches and clothing type populate.
12. **Get My Recommendations**: navigates to the results page with a
    loading spinner, then real content.
13. **Recommended products are real**: every product card's "Product
    ID" matches something you can find in the admin Products tab.
14. **Prices/sizes/stock match the database**: spot-check one
    recommended product's price against the admin table.
15. **Images**: recommended products with no uploaded photo show the
    placeholder gracefully (no broken image icon).
16. **Complete the Look**: total price equals the sum of its item prices.
17. **Try This Look**: click on an in-stock product → modal opens
    (uploading a photo first if none was captured yet this session) →
    a generated preview appears within a few seconds. If the shopper's
    pose doesn't clearly show shoulders/hips, or the product has no
    photo, a specific friendly message appears instead of an error page.
18. **Download Report**: produces a PDF that opens and lists the
    customer's name and the recommended products.
19. **Two different customer profiles produce different
    recommendations**: create Customer A (e.g. 21, Female) and Customer
    B (e.g. 23, Male) with the same/similar photo — confirm the
    recommended product IDs differ and both sets are real catalog items.
20. **Try Another Outfit** returns to the camera view without losing the
    customer profile (no need to re-enter name/age/gender).
21. **Back to Home** returns to the landing page.
22. **Admin logout** then attempt `/api/admin/products` again → `401`.
23. **Customer session isolation**: while logged in as a customer, try
    hitting an admin endpoint from devtools → `401`, not a crash.
24. **Mobile responsiveness**: resize the browser to ~375px wide — the
    landing role cards stack, the admin sidebar becomes a horizontal
    bar, and the product grid reflows to one column.
25. **Database unavailable**: stop PostgreSQL and reload the app → API
    calls return a friendly "temporarily unavailable" message instead of
    a stack trace; the app doesn't hang.
