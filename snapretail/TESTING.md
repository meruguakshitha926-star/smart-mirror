# Virtual Try-On Upgrade — Testing Guide (Step F)

This covers the complete upgrade built across Steps A–E. Everything
below was verified automatically where possible (see "What was
verified automatically" at the bottom); the rest needs a human pass
with a real camera/browser/database, which this document walks
through.

## 0. One-time setup (fresh machine)

```powershell
cd path\to\SnapRetail_Smart_Store
pip install -r requirements-web.txt
copy .env.example .env
# edit .env: set POSTGRES_* to your local Postgres, ADMIN_JWT_SECRET,
# CUSTOMER_SESSION_SECRET. Leave TRYON_SPACE_ID blank for now — see
# Step D below for how to turn that on.
python -m scripts.seed_admin --username admin
python -m scripts.seed_products
uvicorn web.main:app --host 0.0.0.0 --port 8000 --reload
```

Open **http://localhost:8000** (must be `localhost`, not a raw IP, for
camera permission to work in most browsers).

## Step A — Live body-tracking skeleton (main camera view)

1. Log in as a customer → reach "Strike a pose" → **Start Camera**.
2. A brass skeleton should appear over your shoulders/arms/torso/legs
   within a couple of seconds, tracking you smoothly (no wild jitter).
3. **Capture & Analyze** → should behave exactly as before (skeleton
   disappears, existing recommendation flow completes normally).
4. **Stop Camera** → skeleton clears immediately.
5. Check the browser console (F12): no red errors. If the pose model
   ever fails to load, you'll see one `console.warn` and the camera
   still works — just without the skeleton.

## Step B — Size / Fit recommendation

1. From Results, click **Try This Look** on any product.
2. Leave height blank, click **Get Size Recommendation** → get a size
   + fit + **Confidence: Low**, with a note to enter your height.
3. Enter a real height (e.g. `170`), click again → confidence should
   improve to Medium/High if your shoulders/hips are clearly visible.
4. Confirm the existing quick try-on image below it still generates
   normally — untouched by this feature.

## Step C — Live AR garment preview (Try-On Studio)

1. Go to **Virtual Try-On Studio** → **Use Camera** (don't capture yet).
2. Tap any garment → status should read "Loading live preview…" then
   "Live preview — move around to see it follow you…".
3. The garment image should follow your torso as you move/tilt.
4. Tap a different garment → overlay swaps immediately.
5. **Capture Photo** → live preview disappears (camera stops); tapping
   a garment now calls the existing backend quick-preview instead —
   confirms the two modes are cleanly separated.

## Step D — Realistic AI Try-On (needs one manual setup step)

This mode calls a **free** external Hugging Face Space — nothing runs
locally. It ships **disabled by default** (blank `TRYON_SPACE_ID`) so
it never blocks anything else.

1. With `TRYON_SPACE_ID` still blank: click **Generate Realistic
   Try-On** anywhere it appears → should say "temporarily unavailable"
   and nothing else should break.
2. To actually enable it: pick a free Space (e.g. search "IDM-VTON" or
   "CatVTON" on huggingface.co/spaces), set `TRYON_SPACE_ID` in `.env`,
   then open `https://huggingface.co/spaces/<that id>?view=api` and
   confirm the endpoint name/parameter order matches
   `ai/tryon_provider.py` — adjust `TRYON_SPACE_API_NAME` /
   `TRYON_HUMAN_IMAGE_AS_EDITOR_DICT` in `.env` if not. Some Spaces
   also need a free `HF_TOKEN`.
3. Restart the server, click the button again → expect a spinner
   ("This can take up to a minute…"), then either a generated image or
   a clear, specific error — never a raw crash or a blank screen.

## Step E — Everything together in the Try-On Studio

1. Studio → **Use Camera** → live AR preview works (Step C).
2. **Capture Photo** → tap a garment → quick preview generates (existing).
3. The **Height + Get Size Recommendation** and **Generate Realistic
   Try-On** blocks should now also appear right there in the Studio —
   test both; same behavior as the product-grid modal.
4. **Use a Different Photo** → both new blocks disappear cleanly.
5. Back in the product grid, **Try This Look** should still show all
   three features (quick preview, size, realistic) exactly as before —
   confirms nothing regressed when the Studio was wired up.

## Step H — Saree catalog import

1. Run the import (see commands below). Expect: "10 saree(s) processed
   ... (10 inserted, 0 updated)", "Images: 10 saved", and "Deactivated
   N existing non-saree product(s)".
2. Re-run the exact same command again. Expect: "0 inserted, 10
   updated", "Images: 0 saved, 10 skipped (already present...)" — this
   confirms it's safe to re-run without creating duplicates or
   re-uploading the same photos.
3. Start the server, log in as a customer → the "Recommended For You"
   grid and Try-On Studio's asset drawer should now show real saree
   photos (not "Image coming soon"), each with Type / Fabric / Pattern
   / Blouse Piece shown on the card.
4. Confirm the old demo clothing (dresses, tops, etc.) no longer
   appears in the customer catalog. Log in as **admin** → Products tab
   → filter status "Inactive" → confirm those old products are still
   there, just deactivated (not deleted) — click "Activate" on one to
   confirm it's fully reversible.
5. Open "Try This Look" on a saree → confirm the "Get Size
   Recommendation" section is replaced with "This item is Free Size —
   no size recommendation needed", and **Add to Cart** works directly.
6. Add a saree to the cart → open the cart → confirm it shows "Free
   Size" rather than S/M/L/XL.
7. Confirm Realistic AI Try-On still works exactly as before (Step D)
   for a saree — it uses the product's real photo now instead of a
   missing one.
8. In the admin panel, go to **Add Product**, fill in Category="Saree"
   and the new Fabric / Pattern / Blouse Piece fields, save, then edit
   it again to confirm those values load back correctly.

## Step G — Cart (built after the original success-criteria review)

1. Log in as a customer, reach Results. A **🛍️ Cart** button should
   appear top-right of the header, badge hidden (empty cart).
2. Open **Try This Look** on a product → get a size recommendation →
   confirm the size dropdown below it auto-selects the recommended
   size → click **Add to Cart** → confirm the message "Added size M to
   your cart" (or similar) and the header badge updates to "1".
3. Click the **🛍️ Cart** button → confirm the item appears with image,
   name, size, quantity controls, and a subtotal.
4. Use **+ / −** to change quantity, confirm the subtotal updates;
   decrease to 0 → item should disappear from the list.
5. Add the same product+size again from the product page → confirm it
   increments the existing cart line rather than creating a duplicate.
6. Repeat from the **Try-On Studio**'s size block (Step E integration)
   → same behavior.
7. Log out and back in as a **different** customer → confirm their
   cart is empty (carts are per-customer, not shared).

## Original success criteria — where each one stands

| Criterion | Status |
|---|---|
| Existing project still works | ✅ nothing removed; every new route/file is additive |
| Live camera works | ✅ unchanged |
| Real-time body tracking | ✅ Step A, client-side, CPU-only |
| Body proportion/measurement estimation | ✅ Step B, reuses existing pose model |
| Product-specific S/M/L/XL recommendation | ✅ Step B, with a generic fallback chart |
| Live garment preview | ✅ Step C, torso-anchored, no occlusion masking (documented why) |
| 2D existing catalog garment images used | ✅ Steps C & D both use the product's own photo |
| Realistic AI Try-On mode | ✅ Step D, pretrained model via free external endpoint |
| No model training required | ✅ nothing trained anywhere |
| No heavy diffusion inference on the Intel laptop | ✅ Realistic Try-On always runs externally |
| AI service failure does not crash the app | ✅ every new route fails soft with a friendly message |
| Result appears inside SnapRetail | ✅ all results render in the existing modal/Studio |
| Cart receives the recommended/selected size | ✅ Step G — minimal cart built: add/list/update/remove, per customer, no checkout/payment (out of scope) |
| No unnecessary paid API | ✅ Fal.ai (pre-existing, unused paid code) was never touched or wired in; Step D uses only free options |
| No fake/mock output presented as AI output | ✅ every mode is honestly labeled (Quick preview vs Live preview vs Realistic) |

## What was verified automatically (this pass)

- Every `.py` file in the project byte-compiles cleanly (`py_compile`).
- `web.main` **imports successfully end-to-end** with its real
  dependencies (torch/ultralytics excluded — they lazy-load only when
  a pose/segmentation model is actually used, so their absence here
  doesn't hide a real bug).
- The FastAPI app's OpenAPI schema builds with all **21 routes**,
  no path collisions, no duplicate operation IDs.
- No duplicate HTML `id` attributes across `index.html` (123 unique).
- Every `$("...")` element reference in `app.js` resolves to a real
  HTML id (one exception, `tryonUploadInput`, is created dynamically
  at runtime — expected, pre-existing).
- `ai/measurement_engine.py` and `ai/tryon_provider.py` were exercised
  with synthetic/mocked inputs covering: normal operation, missing
  landmarks, no chart in the database, provider not configured,
  provider timeout, and malformed provider responses — all fail soft
  as designed.

What this *doesn't* replace: an actual click-through with a real
camera, a real Postgres database, and a real external Space. Please
run the manual steps above before considering this production-ready.
