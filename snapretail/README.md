# SnapRetail Smart Store

An AI-powered smart retail platform, built on top of the original **Snap
Retail Mirror** computer-vision prototype. A customer creates a lightweight
profile, takes a photo, and the app recommends **actual products from the
SnapRetail Store catalog** — real product IDs, images, prices, sizes, and
stock — matched to their skin tone, current outfit, age, and gender. An
admin manages that catalog from a dedicated dashboard.

> Looking for the original webcam desktop app (`app.py`, OpenCV window)?
> See [`DESKTOP_APP.md`](./DESKTOP_APP.md). This README covers the web app
> (`web/main.py`), which is the SnapRetail Smart Store deliverable and
> reuses the exact same detection/AI pipeline.

## 1. What's here

```
config.py               Central settings (env-var driven)
auth/security.py        bcrypt password hashing + admin/customer JWTs
database/repository.py  All SQL (parameterized) - catalog, profiles, admin users
db/                      schema.sql, seed_products.sql, snapretail_products.csv (source data)
ai/
  web_pipeline.py        Person/pose/segmentation detection (unchanged from prototype)
  catalog_engine.py       *** The core feature *** filter -> rank -> AI-select -> bundle
  openrouter_client.py    OpenRouter calls (styling commentary + catalog product selection)
  fal_client.py           Fal.ai virtual try-on
models/                  YOLO11 pose + segmentation wrappers, color extraction, classification
utils/                   image validation, PDF/QR generation, logging, etc.
web/
  main.py                 FastAPI app - all routes
  deps.py                 Auth dependencies + response serialization
  schemas.py               Pydantic request models
  static/                  Frontend (index.html / style.css / app.js) - no build step
scripts/
  seed_products.py         Load db/snapretail_products.csv into PostgreSQL
  seed_admin.py             Create/reset the admin account (bcrypt-hashed password)
```

## 2. Architecture at a glance

- **Vision pipeline** (`ai/web_pipeline.py`, `models/*`) is unchanged from
  the original prototype: YOLO11-Pose + YOLO11-Seg run once per capture,
  producing `person_detected`, `garment_detected`, `clothing_type`,
  `skin_tone_hex`, `garment_color_hex`. If no garment class is recognized,
  `clothing_type` is returned honestly as `"Unknown"` - nothing is
  fabricated.
- **Recommendation pipeline** (`ai/catalog_engine.py`) is new. It:
  1. **Filters** the SnapRetail catalog to active, in-stock, gender-
     compatible products (a straight SQL query, `database/repository.py`).
  2. **Ranks** them with a deterministic heuristic (skin-tone/color
     harmony, age-group fit, complementing the currently worn garment).
     This ranking alone is enough to serve a full response - the feature
     never fully depends on the LLM being reachable.
  3. **Asks the LLM** (OpenRouter) to pick + explain a shortlist from the
     top-ranked candidates *only*. Any product ID the model returns that
     wasn't in the candidate list it was given is discarded - the LLM can
     select and explain, but it can never invent a product.
  4. **Bundles** a small "Complete the Look" - a centerpiece garment plus
     complementary categories (accessory/footwear/etc.) pulled from the
     same eligible pool.
- Every product object returned to the browser is read fresh from
  PostgreSQL by `product_id` right before the response is sent - price,
  stock, sizes, and image are always current, never values echoed back
  from the AI.
- **Admin auth**: bcrypt-hashed passwords, JWT session in an HttpOnly
  cookie (`auth/security.py`). **Customer "sessions"** are not accounts -
  no password - just a signed JWT cookie holding name/age/gender so the
  frontend can't tamper with it between requests.
- **Frontend** (`web/static/`) is a single-page vanilla JS app (no build
  step) with view-based routing: landing -> customer login or admin
  login -> camera / dashboard -> results.

## 3. Prerequisites

- Python 3.10-3.12
- PostgreSQL 13+ (local install or Docker)
- A webcam-capable browser (customer flow) - no webcam needed for admin work
- API keys: [OpenRouter](https://openrouter.ai/keys) (required for AI
  styling commentary + catalog selection - the app still works without it,
  using the heuristic ranking, see section 9). Virtual try-on needs no
  API key at all - see section 10.

## 4. Install & run locally

```bash
git clone <your-repo-url> snapretail-smart-store
cd snapretail-smart-store
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements-web.txt
```

Create your database and copy the env template:

```bash
createdb snap_retail_mirror        # or however you provision Postgres
cp .env.example .env                # then edit .env with real values
```

At minimum, set `POSTGRES_*`, `ADMIN_JWT_SECRET`, and
`CUSTOMER_SESSION_SECRET` in `.env` (generate secrets with
`python -c "import secrets; print(secrets.token_hex(32))"`).

Load environment variables, then seed the catalog and create the admin
account (schema is created automatically on first run, but the seed
scripts also call it explicitly so they work standalone):

```bash
export $(grep -v '^#' .env | xargs)   # or use a tool like direnv / python-dotenv
python -m scripts.seed_products        # loads db/snapretail_products.csv
python -m scripts.seed_admin --username admin   # prompts for a password
```

Run the server:

```bash
uvicorn web.main:app --host 0.0.0.0 --port 8000 --reload
```

Open `http://localhost:8000`. Customer flow needs a webcam-capable
browser; admin flow doesn't.

## 5. Customer flow

```
Landing -> Customer Login (name/age/gender) -> Camera -> Capture & Analyze
       -> Get My Recommendations -> Results (real SnapRetail products,
          Complete the Look, styling tips, Try This Look, Download PDF)
```

- The profile form validates client-side (name required, age 5-120,
  gender required) and again server-side (`web/schemas.py`) - a request
  with an invalid age or missing name is rejected with `422` regardless
  of what the browser sent.
- The photo is analyzed in memory and never written to disk.
- The profile is stored in `customer_profiles` and signed into a session
  cookie so the customer isn't asked to re-enter it for a second photo in
  the same visit.

## 6. Admin flow

```
Landing -> Admin Login (username/password) -> Dashboard
  - Dashboard: total/active/low-stock/out-of-stock cards
  - Products: search, filter, edit, delete (deactivate) / reactivate
  - Add Product: full form incl. image upload
  - Inventory: stock levels with in/low/out-of-stock indicators
```

- `/admin*` routes on the frontend are just views inside the same SPA -
  the actual protection is server-side: every `/api/admin/*` route
  requires a valid admin JWT cookie (`web/deps.py: require_admin`), so
  there is no client-side gate to bypass.
- **Delete is a soft delete** (`is_active = false`) so past
  recommendations that referenced the product stay valid, and the admin
  can reactivate it later. A true hard-delete function exists in
  `database/repository.py` for completeness but isn't exposed in the UI.
- Uploaded product images are re-encoded (not saved verbatim) and capped
  at 5MB / 2000px - see section 8.

## 7. Database

`db/schema.sql` and `db/snapretail_products.csv` (from the uploaded
SnapRetail Store Database package) were merged into the same PostgreSQL
database as the original prototype's tables, rather than standing up a
second database. `database/repository.py: initialize_schema()` runs on
every app startup and is fully idempotent (`CREATE TABLE IF NOT EXISTS` /
`ADD COLUMN IF NOT EXISTS` throughout), so there is no separate migration
step to remember.

New tables:

| Table               | Purpose                                                  |
|---------------------|-----------------------------------------------------------|
| `store_products`    | The catalog. `product_id`, name, category, gender, colors, style/occasion/season/age_group, price, sizes, stock, image path, `is_active`. |
| `customer_profiles` | name / age / gender for each customer session.            |
| `admin_users`       | `username` + bcrypt `password_hash` - never plaintext.    |

`recommendations` (existing table) gained three columns: `customer_id`,
`recommended_products` (JSONB - the exact product_ids + reasons shown),
`complete_the_look` (JSONB) - so a past recommendation is fully
reproducible/auditable.

## 8. Product images

- **Every seeded product gets a real, distinct image automatically.**
  `scripts/seed_products.py` generates a representative image per
  product (a category-shaped silhouette - dress/top/bottoms/footwear/
  accessory - filled with the product's actual color, labeled with its
  name; see `utils/catalog_image_gen.py`) for any product that doesn't
  already have a real uploaded photo. It **never overwrites a real
  admin-uploaded photo** - it only fills in when there isn't one yet,
  checked by looking at whether `image_path` already points to
  `/uploads/products/...` (a real upload) versus being empty or still
  the placeholder-style path from the source CSV. Re-running the seed
  script is safe to do anytime.
- **Upload real photos through the admin panel** to replace any
  generated image with actual product photography whenever you have it.
- Admin uploads go through `utils/image_validate.py`: decoded and
  re-encoded with Pillow (not saved verbatim), format-checked (JPEG/PNG/
  WEBP only, regardless of filename/Content-Type), size-capped (5MB,
  configurable via `MAX_UPLOAD_BYTES`), downscaled if oversized, and
  always saved under a fresh random filename - never a filename derived
  from user input.
- Files live at `web/static/uploads/products/` and are served at
  `/uploads/products/<file>` through the same static mount as the rest of
  the frontend.
- **Missing/broken images never break the page**: every `<img>` tag has an
  `onerror` handler that swaps to `/assets/placeholder-product.svg`.

## 9. How recommendation matching works (no hard-coded gender rules)

See `ai/catalog_engine.py` for the full pipeline description at the top
of that file. In short: gender is one filter among several (and is
*skipped* entirely for "Other" / "Prefer not to say" - the full active,
in-stock catalog is offered and the other signals do the personalizing).
Color compatibility comes from a lightweight warm/cool/neutral estimate
of the detected skin tone against the product's color family; age
compatibility is a soft, distance-based score against the product's
`age_group`, not a hard cutoff; complementing the currently worn garment
gently favors variety and a differing color family over an exact repeat.

**If `OPENROUTER_API_KEY` is not set**, the endpoint still returns a full,
personalized result - the deterministic heuristic ranking is used
directly, and `message` in the response explains that AI styling
commentary specifically was unavailable. The feature is designed to
degrade, not fail.

## 10. Virtual try-on - 100% free, no API key, runs locally

Virtual try-on does **not** use Fal.ai or any paid API. It's a fully
local pipeline (`ai/free_tryon.py`):

1. [rembg](https://github.com/danielgatis/rembg) (open-source, MIT
   licensed) removes the background from the product's photo - a small
   (~4.5MB) model downloads once from GitHub releases the first time
   it's used, then is cached locally (`~/.rembg`); the Docker image
   pre-downloads it at build time so there's no runtime dependency on
   that download at all.
2. The existing YOLO11-Pose detector finds the shopper's shoulder/hip
   keypoints in their photo.
3. OpenCV warps the garment cutout to fit those keypoints and blends it
   onto the shopper's photo.

**Nothing to configure** - no API key, no account, no `PUBLIC_BASE_URL`.
It works identically for a locally-uploaded product photo, a
generated placeholder image (see section 8), or an external
`http(s)://` image URL.

**Honest scope**: this produces a fast, fully local "how would this
roughly look on me" preview - a proportional warp-and-blend, not a
photorealistic AI-generated render. True photorealistic try-on (e.g.
diffusion-model approaches like IDM-VTON/OOTDiffusion) needs
multi-gigabyte models and a GPU, which isn't a "completely free, no
credits" story on typical hardware - this trades some realism for
being genuinely free and running on any machine.

If a shopper's pose doesn't have clearly visible shoulders and hips,
or a product has no usable photo, try-on returns a friendly, specific
message rather than failing silently - the rest of the results page
keeps working either way.

## 11. PDF / QR report

`POST /api/recommendations/{id}/report` regenerates the existing PDF/QR
pipeline (`utils/pdf_generator.py`, `utils/qr_generator.py`) with the
customer's name and the actual recommended SnapRetail products (name, ID,
price, reason) added to the report. Files are served back through
sanitized, filename-only routes (`/api/files/pdf/...`, `/api/files/qr/...`)
rather than exposing the whole `snapshots/` directory.

## 12. Security notes

- Admin passwords: bcrypt via the `bcrypt` package directly (12 rounds).
  Login always runs `verify_password` against a dummy hash when the
  username doesn't exist, so a bad username doesn't respond measurably
  faster than a bad password.
- All SQL is parameterized (`%s` placeholders) - no string-built queries
  anywhere in `database/repository.py`.
- Uploaded images: validated as described in section 8; path-traversal-
  guarded filename handling on both upload and file-serving routes.
- Secrets (`ADMIN_JWT_SECRET`, `CUSTOMER_SESSION_SECRET`,
  `POSTGRES_PASSWORD`, `OPENROUTER_API_KEY`) are read from
  environment variables only - see `.env.example`. No secrets are baked
  into this repository or the frontend bundle. (Virtual try-on needs no
  secret at all - see section 10.)

## 13. Known limitations

- The seeded catalog's auto-generated images (section 8) are stylized
  category silhouettes, not real photography - upload real photos via
  the admin panel whenever you have them.
- Virtual try-on (section 10) is a fast local warp-and-blend preview,
  not a photorealistic AI render - see section 10 for why, and what a
  photorealistic alternative would cost in hardware/model size.
- Try-on needs a person's shoulders and hips to be clearly visible in
  their photo (the pose model's confidence gate) - a very tight crop or
  an unusual pose returns a friendly "couldn't see your shoulders and
  hips" message rather than a poor-quality result.
- The color-compatibility heuristic (`ai/catalog_engine.py`) is a
  deliberately simple warm/cool/neutral estimate from the detected skin
  tone hex, not a colorimetric skin-tone analysis.
- `CORS_ORIGINS=*` (the default) disables `allow_credentials`; if you
  need cross-origin cookie auth (e.g. a separately hosted frontend), set
  `CORS_ORIGINS` to explicit origin(s) instead.
- Single-process deployment: like the original prototype, this is
  designed for one Uvicorn worker per container (see `Dockerfile`) since
  the two YOLO models (plus the try-on background-removal model) are
  loaded once into process memory.

## 14. Testing this was done with

`CHANGELOG.md` lists what changed. The recommendation pipeline was
exercised end-to-end against a real PostgreSQL instance and the full
seeded catalog: two differently-profiled customers (21F warm skin tone /
23M cooler skin tone) reliably received different, always-real product
sets; a simulated LLM response containing a hallucinated product ID was
confirmed to be silently discarded rather than shown to a customer; admin
login/product CRUD/image validation/soft-delete/reactivate, customer
profile validation, PDF/QR generation, virtual try-on's friendly failure
path, and cross-role auth isolation (a customer session cannot reach
`/api/admin/*`) were all verified against the live app. See
`SETUP_GUIDE.md` for a step-by-step manual QA checklist covering the
full 25-item flow if you'd like to re-verify locally.
