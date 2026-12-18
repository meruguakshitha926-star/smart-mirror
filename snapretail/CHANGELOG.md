# Changelog

## Update: free virtual try-on + fixed/generated product images

### Fixed
- **Product images**: audited the full pipeline (backend upload/
  storage/serving + frontend rendering) with a live Postgres instance
  and a headless DOM test executing the real `app.js`/`index.html` —
  no code bug found in either layer. The actual cause of "images not
  showing" was that most seeded catalog products only ever had
  placeholder CSV paths (never real files), so they correctly fell
  back to the generic placeholder graphic. Fixed by generating a real,
  distinct image per product (see Added, below) instead of leaving
  that as a documented limitation.

### Added
- `utils/catalog_image_gen.py` — generates a representative image for
  a catalog product (category-shaped silhouette in its actual color,
  labeled with its name) using Pillow only, no external assets.
- `scripts/seed_products.py` now calls this generator for any product
  that doesn't already have a real uploaded photo, and **never**
  overwrites a real admin-uploaded photo — verified explicitly: seeded
  a product, manually set its `image_path` to simulate an admin
  upload, re-ran the seeder, confirmed the path was untouched.
- `ai/free_tryon.py` — a completely free, local virtual try-on
  pipeline, replacing Fal.ai entirely for the web app:
  1. `rembg` (open-source, MIT-licensed, u2netp model) removes the
     background from the product photo.
  2. The existing YOLO11-Pose detector supplies shoulder/hip keypoints
     from the shopper's photo.
  3. OpenCV perspective-warps the garment cutout onto those keypoints
     and alpha-blends it in.
  No API key, no account, no per-call cost. The one-time ~4.5MB model
  download happens from GitHub releases; the `Dockerfile` now
  pre-downloads it at build time so production has no runtime
  dependency on that download.

### Changed
- `POST /api/tryon` (`web/main.py`) rewritten to call
  `ai/free_tryon.py` instead of `ai/fal_client.py`. Product photos are
  now read directly off local disk (or fetched if an admin set an
  external `http(s)://` URL) — **`PUBLIC_BASE_URL` is no longer
  needed for try-on at all**, since nothing has to be publicly
  reachable for a local process to read its own files.
- The try-on modal (`web/static/app.js`) now supports uploading a
  photo directly if none was captured yet in the session, rather than
  only working after a full camera capture — matches "select product →
  use its image automatically → upload/capture your photo → try-on →
  see the result."
- `requirements-web.txt` / `requirements.txt`: added `rembg`,
  `onnxruntime`; `Fal.ai` is no longer a web-app dependency (its client
  module remains, unused by the web app, only because the separate
  desktop app's own recommendation flow still imports it — see
  "Preserved" in the original CHANGELOG section below).
- `.env.example`, `render.yaml`: removed `FAL_KEY`/`PUBLIC_BASE_URL` as
  something you need to set for try-on — there's nothing to configure.

### Tested
Verified live, not just read through:
- Backend image pipeline: created a product with an uploaded photo,
  edited it with a *new* uploaded photo, confirmed the DB record and
  served file both updated correctly (real Postgres + real HTTP calls).
- Frontend rendering: executed the actual `app.js` against the actual
  `index.html` in a headless DOM (jsdom) with mocked API responses,
  confirmed both the admin table and customer product grid set correct
  `<img>` `src`/`onerror` values.
- Image generator: produced and visually inspected sample images across
  all five categories (dress/shirt/bottoms/footwear/accessory).
- Seed idempotency: re-running `seed_products.py` did not regenerate or
  duplicate any already-generated image; simulating an admin-uploaded
  photo and re-seeding confirmed it was never overwritten.
- Try-on pipeline: ran the *real* `rembg` background removal end-to-end
  on a synthetic garment image (confirmed a real alpha cutout, not a
  no-op) and the real OpenCV warp/composite step with mock body
  keypoints, then ran a full HTTP request through the live FastAPI
  `/api/tryon` route (only the pose *network* itself was mocked, since
  this sandbox has no GPU/torch install — rembg, the warp, the
  compositing, the JPEG encoding, and the API contract are all real),
  confirming a 200 response with a valid, decodable image.

---

## SnapRetail Smart Store (this transformation)

Built on top of the existing Snap Retail Mirror web prototype. Nothing
in the original vision/AI pipeline was removed — see "Preserved" below.

### Added

**Database**
- `store_products`, `customer_profiles`, `admin_users` tables, merged
  into the existing PostgreSQL database via `database/repository.py`
  (idempotent `CREATE TABLE IF NOT EXISTS`, runs on every startup).
- `recommendations` table extended with `customer_id`,
  `recommended_products` (JSONB), `complete_the_look` (JSONB).
- `scripts/seed_products.py` — loads `db/snapretail_products.csv` (from
  the uploaded SnapRetail Store Database package) into `store_products`.
- `scripts/seed_admin.py` — creates/resets the admin account with a
  bcrypt-hashed password (interactive prompt or env var).

**Authentication (`auth/security.py`)**
- bcrypt password hashing (via the `bcrypt` package) for admin accounts.
- JWT session tokens for admin (HttpOnly cookie) and a separate,
  password-less signed JWT for customer profile "sessions."

**Recommendation engine (`ai/catalog_engine.py`) — the core feature**
- Filters the real catalog (active + in stock + gender-compatible).
- Deterministic heuristic ranking (skin-tone/color harmony, age-group
  fit, complementing the currently worn garment) — always available,
  no external dependency.
- LLM-assisted selection layered on top via a new
  `ai/openrouter_client.py: get_catalog_recommendation()` call, with the
  candidate set passed explicitly and every returned product_id
  validated against it — any hallucinated ID is discarded before it
  ever reaches a response.
- "Complete the Look" bundling from the same eligible pool.
- Existing `get_style_recommendation()` (colors/outfit ideas/tips) is
  reused unchanged as a component of the combined response.

**API (`web/main.py`, `web/deps.py`, `web/schemas.py`)**
- Customer: `POST /api/customer/profile`, `GET /api/customer/me`,
  `POST /api/customer/logout`.
- Admin: `POST /api/admin/login`, `POST /api/admin/logout`,
  `GET /api/admin/me`, `GET /api/admin/stats`,
  `GET/POST /api/admin/products`, `PUT/DELETE /api/admin/products/{id}`,
  `POST /api/admin/products/{id}/activate`, `GET /api/admin/categories`.
- Public catalog: `GET /api/products`.
- `POST /recommend` rewritten to require a customer session, run the
  catalog engine, and persist the result.
- `POST /api/tryon` — wires the existing Fal.ai client to a chosen
  catalog product's image, with a friendly failure when no publicly
  reachable image URL is available.
- `POST /api/recommendations/{id}/report` + sanitized
  `GET /api/files/pdf/{filename}` and `/api/files/qr/{filename}`.

**Image handling**
- `utils/image_validate.py` — Pillow-based re-encode/validate/resize
  pipeline for admin product photo uploads (format check by decoding,
  not by trusting the filename; 5MB cap; 2000px cap; random filenames;
  path-traversal-guarded deletion).
- `web/static/assets/placeholder-product.svg` + `onerror` fallback on
  every product `<img>` in the frontend.

**Frontend (`web/static/`)** — rewritten as a multi-view single-page
app (still no build step): landing (role choice) -> customer profile
form -> camera (existing capture UI, reused) -> results page (greeting,
color palette, real product cards with images/price/sizes/stock/reason/
match score, Complete the Look, styling tips, try-on, PDF download) ->
admin login -> admin dashboard (stats, product table with search/filter,
add/edit form, inventory view). Same design tokens (Fraunces/Inter,
brass-on-charcoal palette) as the original prototype throughout.

**Docs**: this file, `SETUP_GUIDE.md`, rewritten `README.md`,
`.env.example` documenting every environment variable read by the app.

**Deployment**: `Dockerfile` now also copies `auth/`, `database/`,
`scripts/`, `db/`; `render.yaml` documents the additional required
environment variables (Postgres connection, session secrets, etc.).

### Changed
- `database/repository.py: insert_recommendation()` now accepts
  `customer_id`, `recommended_products`, `complete_the_look`.
- `ai/openrouter_client.py` refactored to share one low-level
  `_chat_completion_json()` call between the existing style-only
  recommendation and the new catalog-aware one; behavior of
  `get_style_recommendation()` is otherwise unchanged.
- `utils/pdf_generator.py: ReportData` gained optional
  `recommended_products` and `customer_name` fields; the PDF now lists
  actual recommended SnapRetail products when present (fully backward
  compatible — both fields default to empty/None).
- `requirements.txt` / `requirements-web.txt` — added `bcrypt`, `PyJWT`,
  `pydantic` (already a FastAPI dependency, pinned explicitly).

### Preserved (unchanged)
- `ai/web_pipeline.py` and the full YOLO11-Pose / YOLO11-Seg detection
  pipeline, including the honest "Unknown" clothing-type fallback.
- `models/*` (pose detector, segmentation detector, color detector,
  clothing classifier) — zero changes.
- `ai/fal_client.py` — the Fal.ai / Kolors virtual try-on integration,
  reused as-is by the new `/api/tryon` route.
- `utils/qr_generator.py` — reused as-is.
- `/analyze` route semantics (still detection-only, no catalog
  involvement) — unchanged aside from living alongside the new routes.
- The desktop OpenCV app (`app.py`) and its own PostgreSQL/PDF/QR flow —
  entirely untouched; see `DESKTOP_APP.md` (renamed from the original
  `README.md`).

### Security
- No secrets are hard-coded anywhere in this codebase; everything is
  read from environment variables (`config.py`), documented in
  `.env.example`, and `.gitignore` excludes `.env`, uploaded product
  photos, and generated PDF/QR/snapshot files.
- All new SQL is parameterized (`%s` placeholders) — no string-built
  queries.
- Admin routes are protected by a server-side JWT check on every
  request (`web/deps.py: require_admin`), not a client-side redirect.
