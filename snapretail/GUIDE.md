# SnapRetail Smart Store — Guide

This is the "read first" overview. For the exact commands to run,
right now, in order, see **EXECUTION.md**. For deep architecture
details, see **README.md**.

## What this project is

A smart retail web app with two logins:

- **Customer**: enters name/age/gender -> takes a photo -> gets AI
  style recommendations pulled from a real product catalog -> can
  virtually try on any recommended item -> can download a PDF report.
- **Admin**: logs in separately -> manages the product catalog (add,
  edit, deactivate/reactivate, upload photos) -> sees stock/inventory
  dashboards.

## What you need before you start

| Requirement | Why |
|---|---|
| Python 3.10-3.12 | Runs the FastAPI backend |
| PostgreSQL 13+ | Stores the catalog, customer profiles, admin accounts |
| A webcam-capable browser | Only needed for the *customer* flow - admin work needs no camera |
| Internet access (first run only) | Downloads a small (~4.5MB) free background-removal model used for virtual try-on |

**No paid API keys are required to run this project.** An OpenRouter
key is optional (it upgrades recommendation quality with AI-written
reasons; without it, the app still returns full, real recommendations
using a built-in scoring system). Virtual try-on needs no key at all -
it runs 100% locally and free.

## The pieces, in one paragraph each

- **Backend** (`web/main.py`, FastAPI): serves the API and the
  frontend. Talks to Postgres for everything catalog/customer/admin
  related, and to the AI vision models for photo analysis.
- **Database** (`db/`, `database/repository.py`): PostgreSQL. The
  schema is created automatically the first time the app starts - you
  never write SQL by hand.
- **Product catalog**: seeded from `db/snapretail_products.csv` via
  one script. Every product gets a real, distinct image automatically
  (see `utils/catalog_image_gen.py`) even before any admin uploads a
  real photo.
- **Recommendations** (`ai/catalog_engine.py`): filters your real
  catalog by gender/stock, ranks by color/age/style fit, optionally
  asks an AI model to pick the best few and explain why - but it can
  only ever recommend products that actually exist in your catalog.
- **Virtual try-on** (`ai/free_tryon.py`): free, local, no API key.
  Cuts the garment out of its photo and warps it onto the shopper's
  photo using body pose detection.
- **Frontend** (`web/static/`): plain HTML/CSS/JS, no build step, no
  `npm install` needed to run the app itself.

## First-time setup vs. every-day running

You only do these **once** per machine:
1. Install PostgreSQL, create the database.
2. `pip install -r requirements-web.txt`
3. Copy `.env.example` to `.env`, fill in your database credentials and
   two generated secrets.
4. Run the two seed scripts (load the catalog, create the admin login).

After that, running the app is just **one command** every time:
```bash
uvicorn web.main:app --host 0.0.0.0 --port 8000 --reload
```

See **EXECUTION.md** for the exact commands for all of the above.

## If something doesn't work

- **"Could not connect to PostgreSQL"** - make sure Postgres is
  actually running (`pg_isready`, or check `service postgresql
  status`) and that `.env` has the right host/port/user/password.
- **Admin login fails** - you likely haven't run
  `python -m scripts.seed_admin` yet, or you're using the wrong
  username/password.
- **No products show up** - you likely haven't run
  `python -m scripts.seed_products` yet.
- **`pip install` fails on `torch`/`ultralytics`** - these are the
  large AI vision libraries; on slow connections this step can take a
  while. If it errors outright, tell me your OS and Python version.
- **Camera doesn't work** - browsers only allow camera access on
  `localhost` or over HTTPS, never over plain `http://` on a non-
  localhost address. Access the app via `http://localhost:8000`, not
  an IP address, unless you've set up HTTPS.
