# SnapRetail Smart Store — Execution Steps

Copy-pasteable commands, in order, from a fresh unzip to a running app.
Commands are for macOS/Linux; Windows notes are called out where the
command differs.

---

## Step 0 — Unzip

```bash
unzip SnapRetail_Smart_Store.zip -d snapretail
cd snapretail
```

---

## Step 1 — Python environment

```bash
python3 -m venv .venv
source .venv/bin/activate
# Windows (PowerShell):  .venv\Scripts\Activate.ps1

pip install --upgrade pip
pip install -r requirements-web.txt
```

This installs FastAPI, the AI vision models (YOLO), the free
background-removal library for try-on (rembg), PostgreSQL driver, and
everything else needed. It can take a few minutes the first time.

---

## Step 2 — PostgreSQL

**If you don't have PostgreSQL installed yet**, pick one:

```bash
# macOS
brew install postgresql@16
brew services start postgresql@16

# Ubuntu/Debian
sudo apt-get update && sudo apt-get install -y postgresql postgresql-contrib
sudo service postgresql start

# Docker (any OS)
docker run --name snapretail-db -e POSTGRES_PASSWORD=change-me -p 5432:5432 -d postgres:16
```

**Create the database:**

```bash
createdb snap_retail_mirror
# Docker version:
# docker exec -it snapretail-db createdb -U postgres snap_retail_mirror
```

---

## Step 3 — Environment variables

```bash
cp .env.example .env
```

Open `.env` in any editor and set these five values (everything else
has a working default):

```env
POSTGRES_HOST=localhost
POSTGRES_PORT=5432
POSTGRES_DB=snap_retail_mirror
POSTGRES_USER=postgres
POSTGRES_PASSWORD=<your postgres password>
```

Generate two random secrets and paste them in:

```bash
python -c "import secrets; print(secrets.token_hex(32))"
```

Run it **twice** - once for `ADMIN_JWT_SECRET`, once for
`CUSTOMER_SESSION_SECRET` - and paste each result into `.env`.

Optional: add an `OPENROUTER_API_KEY` from https://openrouter.ai/keys
for AI-written recommendation reasons. Skip it and the app still fully
works, using its built-in scoring instead.

Now load `.env` into your current shell:

```bash
export $(grep -v '^#' .env | xargs)
```
*(Windows PowerShell: use `python -m dotenv run -- <command>` instead,
or set each variable manually with `$env:POSTGRES_HOST="localhost"` etc.)*

---

## Step 4 — Seed the database

```bash
python -m scripts.seed_products
```
Expected output: 15 lines like `Inserted SR-F001 - Emerald Elegance
Dress`, ending with `Done. 15 products processed`. This also creates
every table automatically.

```bash
python -m scripts.seed_admin --username admin
```
You'll be prompted to set (and confirm) an admin password -
choose one, at least 8 characters. Remember it; you'll use it to log
into the admin dashboard.

---

## Step 5 — Run the app

```bash
uvicorn web.main:app --host 0.0.0.0 --port 8000 --reload
```

Expected output ends with:
```
INFO:     Application startup complete.
INFO:     Uvicorn running on http://0.0.0.0:8000
```

Open **http://localhost:8000** in your browser.

---

## Step 6 — Try it

**Customer flow:**
1. Click **Customer Login** -> enter a name, age, gender -> Continue.
2. Click **Start Camera** -> allow the browser's camera permission
   prompt -> **Capture & Analyze**.
3. Click **Get My Recommendations** -> wait a few seconds -> see real
   products from the catalog with prices, sizes, and reasons.
4. Click **Try This Look** on any product to see the free virtual
   try-on preview.

**Admin flow:**
1. From the landing page, click **Admin Login** -> sign in with the
   username/password from Step 4.
2. **Dashboard** tab shows stock stats. **Products** tab lets you
   search/edit/deactivate. **Add Product** lets you create a new item
   with a photo upload.
3. Open **Custom Orders** to review customer design requests. Add a
   designer account in the Designer Team panel, then assign a request.
   Designers sign in from the landing page using the account credentials.

**Custom design flow:**
1. After recommendations load, submit **Design Your Outfit** with the
   outfit details and optional reference photos.
2. In Admin Dashboard → **Custom Orders**, assign the request to a
   designer.
3. The designer opens **Designer Login**, marks the project in progress,
   then uploads the completed design.
4. The admin reviews the upload and approves it or requests revisions.
   Customers can check their request status in the same recommendations
   view. Design references and deliverables are served only to the
   customer who submitted the request, an admin, and its assigned designer.

---

## Every time after this (no re-seeding needed)

```bash
cd snapretail
source .venv/bin/activate
export $(grep -v '^#' .env | xargs)
uvicorn web.main:app --host 0.0.0.0 --port 8000 --reload
```

---

## Quick health check (no browser needed)

```bash
curl http://localhost:8000/health
```
Expected: `{"status":"ok","models_loaded":false,"database":true}`
(`models_loaded` flips to `true` after your first photo capture - the
AI vision models load lazily on first use to keep startup fast.)
