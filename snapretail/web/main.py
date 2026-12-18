"""
web/main.py
FastAPI backend for SnapRetail Smart Store.

Builds on the original Snap Retail Mirror web prototype (kept: YOLO
pose/seg pipeline, /analyze, OpenCV image handling, no images written
to disk for a shopper's own capture) and adds:

  - Admin auth (bcrypt + JWT cookie) and product catalog CRUD
  - Customer profile "sessions" (JWT cookie, no password)
  - /recommend now runs the real filter -> rank -> AI-select pipeline
    against the SnapRetail Store catalog (ai/catalog_engine.py) instead
    of generic styling text only
  - PDF report + QR code generation for a completed recommendation
  - Virtual try-on: 100% free, local pipeline (ai/free_tryon.py), with
    a friendly failure path — no paid API, no API key

Design constraints carried over unchanged:
  - Both YOLO models loaded once at startup, reused per request.
  - No camera images from a shopper's own capture are ever written to
    disk (admin PRODUCT photos are the only images persisted).
  - Friendly, non-technical error messages only; tracebacks -> log.
"""

from __future__ import annotations

import asyncio
import base64
import os
import threading
from pathlib import Path
from typing import Optional

import cv2
import numpy as np
import requests
from fastapi import Depends, FastAPI, File, Form, HTTPException, Request, Response, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import ValidationError

from ai.web_pipeline import run_detection
from ai.catalog_engine import describe_recommendation_eligibility, run_catalog_recommendation
from ai.free_tryon import TryOnError, run_free_tryon
from ai.measurement_engine import MeasurementError, estimate_proportions, recommend_size
from ai.sana_client import SanaError, build_prompt, generate_garment_image, sana_available
from ai.tryon_provider import TryOnProviderError, get_provider
from auth.security import (
    create_admin_token, create_customer_token, create_designer_token,
    decode_admin_token, decode_customer_token, decode_designer_token, hash_password,
    verify_password,
)
from config import CUSTOM_ORDER_IMAGES_DIR, PDF_DIR, PRODUCT_IMAGES_DIR, QR_DIR, settings
from database import repository
from database.postgres_pool import db_pool
from models.pose_detector import PoseDetector
from models.segmentation_detector import SegmentationDetector
from utils.image_validate import (
    ImageValidationError, delete_product_image, validate_and_save_custom_order_image,
    validate_and_save_product_image,
)
from utils.logger import get_logger
from utils.pdf_generator import ReportData, generate_pdf_report
from utils.qr_generator import generate_qr
from web.deps import (
    PLACEHOLDER_IMAGE, optional_customer, require_admin, require_customer,
    require_designer, serialize_product,
)
from web.schemas import (
    AdminLoginIn, CartAddIn, CartUpdateIn, CustomOrderAssignIn, CustomOrderIn, CustomOrderReviewIn,
    CustomerProfileIn, DesignerCreateIn, DesignerLoginIn, DesignerStatusIn,
    ProductIn, ProductUpdateIn,
)

logger = get_logger("web_main")

WEB_DIR = Path(__file__).resolve().parent
STATIC_DIR = WEB_DIR / "static"

MAX_IMAGE_SIDE = int(os.getenv("MAX_IMAGE_SIDE", "960"))

_cors_env = os.getenv("CORS_ORIGINS", "*")
CORS_ORIGINS = ["*"] if _cors_env.strip() == "*" else [o.strip() for o in _cors_env.split(",") if o.strip()]
ALLOW_CREDENTIALS = CORS_ORIGINS != ["*"]  # browsers reject wildcard-origin + credentials together

FRIENDLY_SERVER_ERROR = "Unable to connect to the AI service. Please try again."
FRIENDLY_INVALID_IMAGE = "Please make sure a person is clearly visible."
FRIENDLY_DB_ERROR = "The store service is temporarily unavailable. Please try again shortly."

COOKIE_SECURE = os.getenv("COOKIE_SECURE", "false").strip().lower() in ("1", "true", "yes")


class ModelState:
    def __init__(self) -> None:
        self.pose_detector: Optional[PoseDetector] = None
        self.seg_detector: Optional[SegmentationDetector] = None
        self.lock = threading.Lock()

    @property
    def ready(self) -> bool:
        return self.pose_detector is not None and self.seg_detector is not None


model_state = ModelState()


def _ensure_models_loaded() -> None:
    if model_state.ready:
        return
    with model_state.lock:
        if model_state.ready:
            return
        logger.info("Loading YOLO models on first request...")
        model_state.pose_detector = PoseDetector()
        model_state.seg_detector = SegmentationDetector()
        logger.info("Models loaded and ready.")


app = FastAPI(title="SnapRetail Smart Store", version="2.0.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=CORS_ORIGINS,
    allow_credentials=ALLOW_CREDENTIALS,
    allow_methods=["GET", "POST", "PUT", "DELETE"],
    allow_headers=["*"],
)


@app.on_event("startup")
def _startup() -> None:
    # DB is required for the store/admin features but the process must
    # still boot (and /health must still report something useful) if
    # PostgreSQL isn't reachable yet.
    try:
        if db_pool.initialize():
            repository.initialize_schema()
            logger.info("Database ready.")
            # Auto-seed the bundled MIRRORA clothing dataset (insert-only:
            # never overwrites admin edits). Disable with
            # SEED_DRESSES_ON_STARTUP=false.
            if os.getenv("SEED_DRESSES_ON_STARTUP", "true").strip().lower() not in ("0", "false", "no"):
                try:
                    from scripts.import_dresses_dataset import load_dataset
                    stats = load_dataset(quiet=True)
                    logger.info("MIRRORA dataset seed: %s", stats)
                except Exception:
                    logger.exception("MIRRORA dataset auto-seed failed (app continues)")
        else:
            logger.error("Database unavailable at startup; store features will return friendly errors until it is.")
    except Exception:
        logger.exception("Unexpected error during startup DB initialization")


# ----------------------------------------------------------------------
# Helpers
# ----------------------------------------------------------------------
def _decode_upload(raw: bytes) -> Optional[np.ndarray]:
    if not raw:
        return None
    arr = np.frombuffer(raw, dtype=np.uint8)
    return cv2.imdecode(arr, cv2.IMREAD_COLOR)


def _resize_if_needed(frame: np.ndarray, max_side: int = MAX_IMAGE_SIDE) -> np.ndarray:
    h, w = frame.shape[:2]
    longest = max(h, w)
    if longest <= max_side:
        return frame
    scale = max_side / float(longest)
    return cv2.resize(frame, (int(w * scale), int(h * scale)), interpolation=cv2.INTER_AREA)


async def _read_frame(file: UploadFile) -> np.ndarray:
    if file.content_type and not file.content_type.startswith("image/"):
        raise HTTPException(status_code=400, detail=FRIENDLY_INVALID_IMAGE)
    raw = await file.read()
    # Guard against extremely large uploads before decoding (cheap
    # length check; decoding a huge image is the expensive/DoS-prone
    # part). Reuses the same cap already defined for admin product
    # image uploads (settings.upload.max_bytes) rather than
    # introducing a second, possibly-inconsistent limit.
    if len(raw) > settings.upload.max_bytes:
        max_mb = settings.upload.max_bytes / (1024 * 1024)
        raise HTTPException(status_code=413, detail=f"That photo is too large (max {max_mb:.0f}MB). Please use a smaller image.")
    frame = _decode_upload(raw)
    if frame is None:
        raise HTTPException(status_code=400, detail=FRIENDLY_INVALID_IMAGE)
    return _resize_if_needed(frame)


def _require_db():
    if not db_pool.available and not db_pool.initialize():
        raise HTTPException(status_code=503, detail=FRIENDLY_DB_ERROR)


def _safe_filename(name: str) -> str:
    base = Path(name).name
    if base in ("", ".", "..") or "/" in base or "\\" in base:
        raise HTTPException(status_code=400, detail="Invalid filename.")
    return base


def _load_garment_bytes(product: dict) -> bytes:
    """Loads the raw bytes of a product's photo for try-on. Try-on runs
    entirely locally now (no external API), so a locally-uploaded or
    generated product image is read straight off disk — no public URL
    needed at all. An admin who set an external http(s) image URL is
    still supported via a direct fetch. Raises TryOnError with a
    shopper-safe message if there's no usable photo."""
    image_path = (product.get("image_path") or "").strip()

    if image_path.startswith("/uploads/products/"):
        filename = _safe_filename(image_path)
        local_path = PRODUCT_IMAGES_DIR / filename
        if not local_path.exists():
            raise TryOnError("This product's photo is missing. Please ask an admin to re-upload it.")
        return local_path.read_bytes()

    if image_path.startswith("http://") or image_path.startswith("https://"):
        try:
            resp = requests.get(image_path, timeout=10)
            resp.raise_for_status()
            return resp.content
        except requests.RequestException:
            raise TryOnError("Could not fetch this product's photo right now.")

    raise TryOnError("This product doesn't have a photo yet, so try-on isn't available for it.")


# ----------------------------------------------------------------------
# Health
# ----------------------------------------------------------------------
@app.get("/health")
def health() -> dict:
    return {"status": "ok", "models_loaded": model_state.ready, "database": db_pool.available}


# ----------------------------------------------------------------------
# Vision: /analyze (unchanged detection-only pass)
# ----------------------------------------------------------------------
@app.post("/analyze")
async def analyze(file: UploadFile = File(...)) -> JSONResponse:
    try:
        _ensure_models_loaded()
    except Exception:
        logger.exception("Model loading failed in /analyze")
        return JSONResponse(status_code=500, content={"ok": False, "message": FRIENDLY_SERVER_ERROR})

    try:
        frame = await _read_frame(file)
    except HTTPException as exc:
        return JSONResponse(status_code=exc.status_code, content={"ok": False, "message": exc.detail})

    try:
        with model_state.lock:
            detection = run_detection(frame, model_state.pose_detector, model_state.seg_detector)
    except Exception:
        logger.exception("Detection failed in /analyze")
        return JSONResponse(status_code=500, content={"ok": False, "message": FRIENDLY_SERVER_ERROR})

    if not detection.person_detected:
        return JSONResponse(
            status_code=200,
            content={
                "ok": False, "person_detected": False, "garment_detected": False,
                "clothing_type": detection.clothing_type, "skin_tone": detection.skin_tone_hex,
                "garment_color": detection.garment_color_hex, "message": FRIENDLY_INVALID_IMAGE,
            },
        )

    return JSONResponse(
        status_code=200,
        content={
            "ok": True, "person_detected": detection.person_detected,
            "garment_detected": detection.garment_detected, "clothing_type": detection.clothing_type,
            "skin_tone": detection.skin_tone_hex, "garment_color": detection.garment_color_hex,
            "message": None if detection.garment_detected else "Person detected. Move closer so your outfit is fully visible.",
        },
    )


# ----------------------------------------------------------------------
# Customer profile "session"
# ----------------------------------------------------------------------
@app.post("/api/customer/profile")
def create_customer_profile(payload: CustomerProfileIn, response: Response) -> dict:
    _require_db()
    try:
        row = repository.create_customer_profile(payload.name, payload.age, payload.gender)
    except Exception:
        logger.exception("Failed to create customer profile")
        raise HTTPException(status_code=503, detail=FRIENDLY_DB_ERROR)

    token = create_customer_token(row["id"], row["name"], row["age"], row["gender"])
    response.set_cookie(
        key=settings.customer_session.cookie_name, value=token, httponly=True, samesite="lax",
        secure=COOKIE_SECURE, max_age=settings.customer_session.token_expiry_minutes * 60,
    )
    return {"ok": True, "customer": {"id": row["id"], "name": row["name"], "age": row["age"], "gender": row["gender"]}}


@app.get("/api/customer/me")
def get_customer_me(customer=Depends(optional_customer)) -> dict:
    if customer is None:
        return {"ok": False}
    return {"ok": True, "customer": {"id": customer.customer_id, "name": customer.name, "age": customer.age, "gender": customer.gender}}


@app.post("/api/customer/logout")
def customer_logout(response: Response) -> dict:
    response.delete_cookie(settings.customer_session.cookie_name)
    return {"ok": True}


# ----------------------------------------------------------------------
# Customer custom design requests and protected order media
# ----------------------------------------------------------------------
def _custom_order_media_url(order_id: int, kind: str, filename: str) -> str:
    return f"/api/custom-orders/{order_id}/media/{kind}/{filename}"


def _delete_staged_custom_order_image(filename: str) -> None:
    safe = Path(filename).name
    if safe in ("", ".", "..") or "/" in safe or "\\" in safe:
        return
    path = CUSTOM_ORDER_IMAGES_DIR / safe
    try:
        if path.is_file():
            path.unlink()
    except OSError:
        logger.warning("Could not delete custom order image %s", path)


def _serialize_custom_order(row: dict) -> dict:
    order_id = row["id"]
    return {
        "id": order_id,
        "customer_id": row["customer_id"],
        "customer_name": row.get("customer_name"),
        "outfit_type": row["outfit_type"],
        "color": row["color"],
        "fabric": row["fabric"],
        "style": row["style"],
        "stones": row["stones"],
        "embroidery": row["embroidery"],
        "notes": row["notes"],
        "reference_images": [
            _custom_order_media_url(order_id, "reference", name)
            for name in (row.get("reference_images") or [])
        ],
        "designer_id": row.get("designer_id"),
        "designer_username": row.get("designer_username"),
        "design_image": (
            _custom_order_media_url(order_id, "design", row["design_image_filename"])
            if row.get("design_image_filename") else None
        ),
        "generated_image": (
            _custom_order_media_url(order_id, "generated", row["generated_image_filename"])
            if row.get("generated_image_filename") else None
        ),
        "tryon_image": (
            _custom_order_media_url(order_id, "tryon", row["tryon_image_filename"])
            if row.get("tryon_image_filename") else None
        ),
        "generation_prompt": row.get("generation_prompt"),
        "designer_note": row.get("designer_note"),
        "admin_feedback": row.get("admin_feedback"),
        "status": row["status"],
        "created_at": row["created_at"].isoformat(),
        "updated_at": row["updated_at"].isoformat(),
    }


async def _stage_optional_image(upload: Optional[UploadFile]):
    """Validates + re-encodes one optional image upload (generated
    garment / try-on result) with the same checks as reference images.
    Returns SavedImage or None."""
    if upload is None or not upload.filename:
        return None
    raw = await upload.read(settings.upload.max_bytes + 1)
    return validate_and_save_custom_order_image(raw)


@app.post("/api/custom-orders")
async def submit_custom_order(
    outfit_type: str = Form(...), color: str = Form(...), fabric: str = Form(...),
    style: str = Form(...), stones: str = Form(...), embroidery: str = Form(...),
    notes: str = Form(""), reference_images: list[UploadFile] = File(default=[]),
    # AI-assisted flow (all optional, so the plain form post still works):
    generated_garment: Optional[UploadFile] = File(default=None),
    tryon_result: Optional[UploadFile] = File(default=None),
    generation_prompt: str = Form(""),
    customer=Depends(require_customer),
) -> dict:
    _require_db()
    try:
        payload = CustomOrderIn(
            outfit_type=outfit_type, color=color, fabric=fabric, style=style,
            stones=stones, embroidery=embroidery, notes=notes,
        )
    except ValidationError as exc:
        raise HTTPException(
            status_code=422,
            detail=exc.errors(include_context=False, include_input=False),
        )
    uploads = [image for image in reference_images if image.filename]
    if len(uploads) > 5:
        raise HTTPException(status_code=400, detail="Please upload no more than 5 reference images.")

    saved_images = []
    generated_saved = tryon_saved = None
    try:
        for image in uploads:
            raw = await image.read(settings.upload.max_bytes + 1)
            saved_images.append(validate_and_save_custom_order_image(raw))
        generated_saved = await _stage_optional_image(generated_garment)
        tryon_saved = await _stage_optional_image(tryon_result)
        if tryon_saved and not generated_saved:
            raise HTTPException(status_code=400, detail="A try-on result needs its generated garment image.")
        row = repository.create_custom_order({
            **payload.model_dump(),
            "customer_id": customer.customer_id,
            "reference_images": [image.filename for image in saved_images],
            "generation_prompt": generation_prompt.strip()[:1500],
        }, [(image.filename, image.path.read_bytes()) for image in saved_images],
            (generated_saved.filename, generated_saved.path.read_bytes()) if generated_saved else None,
            (tryon_saved.filename, tryon_saved.path.read_bytes()) if tryon_saved else None,
        )
    except ImageValidationError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except HTTPException:
        raise
    except Exception:
        logger.exception("Failed to submit custom design request")
        raise HTTPException(status_code=503, detail=FRIENDLY_DB_ERROR)
    finally:
        for image in [*saved_images, generated_saved, tryon_saved]:
            if image is not None:
                _delete_staged_custom_order_image(image.filename)

    return {"ok": True, "order": _serialize_custom_order(row)}


# ----------------------------------------------------------------------
# Design Your Outfit -- AI generation + try-on steps. Both are STATELESS
# previews (nothing is written to the database); the images only
# persist if the customer finally clicks Send to Designer, which posts
# them to /api/custom-orders above.
# ----------------------------------------------------------------------
_generating_customers: set[int] = set()  # one in-flight generation/try-on per customer (protects HF GPU quota)
FULL_LENGTH_OUTFITS = {"saree", "lehenga", "gown"}
CUSTOM_TRYON_UNAVAILABLE = "Virtual try-on is temporarily unavailable right now. You can still send your design to the designer."


def _jpeg_data_url(raw: bytes) -> str:
    return "data:image/jpeg;base64," + base64.b64encode(raw).decode("ascii")


@app.post("/api/custom-orders/generate")
async def generate_custom_outfit(
    outfit_type: str = Form(...), color: str = Form(...), fabric: str = Form(...),
    style: str = Form(...), stones: str = Form(...), embroidery: str = Form(...),
    notes: str = Form(""), customer=Depends(require_customer),
) -> JSONResponse:
    try:
        payload = CustomOrderIn(
            outfit_type=outfit_type, color=color, fabric=fabric, style=style,
            stones=stones, embroidery=embroidery, notes=notes,
        )
    except ValidationError as exc:
        raise HTTPException(status_code=422, detail=exc.errors(include_context=False, include_input=False))
    if not sana_available():
        return JSONResponse(content={"ok": False, "unavailable": True,
                                     "message": "Outfit generation isn't configured right now."})
    if customer.customer_id in _generating_customers:
        return JSONResponse(status_code=429, content={"ok": False, "message": "Your previous request is still running. Please wait a moment."})

    prompt = build_prompt(**payload.model_dump())
    _generating_customers.add(customer.customer_id)
    try:
        loop = asyncio.get_event_loop()
        image_bytes, seed = await loop.run_in_executor(None, generate_garment_image, prompt, None)
    except SanaError as exc:
        logger.warning("Sana generation failed: %s", exc)
        return JSONResponse(content={"ok": False, "unavailable": True, "message": str(exc)})
    except Exception:
        logger.exception("Unexpected outfit generation failure")
        return JSONResponse(content={"ok": False, "unavailable": True, "message": "Outfit generation is temporarily unavailable. Please try again."})
    finally:
        _generating_customers.discard(customer.customer_id)

    return JSONResponse(content={
        "ok": True, "image_url": _jpeg_data_url(image_bytes), "prompt": prompt, "seed": seed,
        "model": "NVIDIA Sana (SANA-Sprint)",
    })


@app.post("/api/custom-orders/tryon")
async def tryon_custom_outfit(
    file: UploadFile = File(...), garment: UploadFile = File(...),
    outfit_type: str = Form(""), fabric: str = Form(""), style: str = Form(""),
    customer=Depends(require_customer),
) -> JSONResponse:
    """Runs the EXISTING IDM-VTON provider (ai/tryon_provider.py) with the
    shopper's camera photo and the Sana-generated garment."""
    provider = get_provider()
    if provider is None:
        return JSONResponse(content={"ok": False, "unavailable": True, "message": CUSTOM_TRYON_UNAVAILABLE})
    try:
        frame = await _read_frame(file)  # same validation/size cap as /api/tryon
    except HTTPException as exc:
        return JSONResponse(status_code=exc.status_code, content={"ok": False, "message": exc.detail})
    try:
        garment_saved = validate_and_save_custom_order_image(await garment.read(settings.upload.max_bytes + 1))
    except ImageValidationError as exc:
        return JSONResponse(status_code=400, content={"ok": False, "message": str(exc)})
    try:
        garment_bytes = garment_saved.path.read_bytes()
    finally:
        _delete_staged_custom_order_image(garment_saved.filename)

    ok, buf = cv2.imencode(".jpg", frame, [int(cv2.IMWRITE_JPEG_QUALITY), 92])
    if not ok:
        return JSONResponse(status_code=500, content={"ok": False, "message": FRIENDLY_SERVER_ERROR})

    if customer.customer_id in _generating_customers:
        return JSONResponse(status_code=429, content={"ok": False, "message": "Your previous request is still running. Please wait a moment."})
    description = " ".join(p.strip() for p in (style, fabric, outfit_type) if p.strip()).lower()[:120] or "garment"
    _generating_customers.add(customer.customer_id)
    try:
        loop = asyncio.get_event_loop()
        result_bytes = await loop.run_in_executor(None, provider.generate, buf.tobytes(), garment_bytes, description)
    except TryOnProviderError as exc:
        logger.warning("Custom outfit try-on unavailable: %s", exc)
        return JSONResponse(content={"ok": False, "unavailable": True, "message": str(exc) or CUSTOM_TRYON_UNAVAILABLE})
    except Exception:
        logger.exception("Unexpected custom outfit try-on failure")
        return JSONResponse(content={"ok": False, "unavailable": True, "message": CUSTOM_TRYON_UNAVAILABLE})
    finally:
        _generating_customers.discard(customer.customer_id)

    note = None
    if outfit_type.strip().lower() in FULL_LENGTH_OUTFITS:
        note = "Try-on is designed mainly for tops and dresses, so full-length outfits like this may not look accurate."
    return JSONResponse(content={"ok": True, "image_url": _jpeg_data_url(result_bytes), "note": note})


@app.get("/api/customer/custom-orders")
def customer_custom_orders(customer=Depends(require_customer)) -> dict:
    _require_db()
    rows = repository.list_customer_custom_orders(customer.customer_id)
    return {"ok": True, "orders": [_serialize_custom_order(row) for row in rows]}


@app.get("/api/custom-orders/{order_id}/media/{kind}/{filename}")
def get_custom_order_media(order_id: int, kind: str, filename: str, request: Request) -> FileResponse:
    _require_db()
    safe = _safe_filename(filename)
    row = repository.get_custom_order(order_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Custom order not found.")

    admin = decode_admin_token(request.cookies.get(settings.admin_auth.cookie_name, ""))
    designer = decode_designer_token(request.cookies.get("snapretail_designer_token", ""))
    customer = decode_customer_token(request.cookies.get(settings.customer_session.cookie_name, ""))
    authorized = bool(admin) or bool(designer and designer.designer_id == row.get("designer_id")) or bool(
        customer and customer.customer_id == row["customer_id"]
    )
    if not authorized:
        raise HTTPException(status_code=403, detail="You do not have access to these design files.")

    if kind == "reference" and safe in (row.get("reference_images") or []):
        file_kind = "reference"
    elif kind == "design" and safe == row.get("design_image_filename"):
        file_kind = "design"
    elif kind == "generated" and safe == row.get("generated_image_filename"):
        file_kind = "generated"
    elif kind == "tryon" and safe == row.get("tryon_image_filename"):
        file_kind = "tryon"
    else:
        raise HTTPException(status_code=404, detail="Design file not found.")
    content = repository.get_custom_order_file(order_id, safe, file_kind)
    if content is None:
        raise HTTPException(status_code=404, detail="Design file not found.")
    return Response(
        content=content,
        media_type="image/jpeg",
        headers={"Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff"},
    )


# ----------------------------------------------------------------------
# Cart — this project had no cart/billing at all before this (flagged
# in the original inspection report). Deliberately minimal: add,
# list, change quantity, remove. No checkout/payment — that's a
# separate feature this upgrade was never asked to build.
# ----------------------------------------------------------------------
def _serialize_cart_item(row: dict) -> dict:
    image_path = row.get("image_path")
    return {
        "id": row["id"],
        "product_id": row["product_id"],
        "product_name": row["product_name"],
        "size": row["size"],
        "quantity": row["quantity"],
        "price": float(row["price"]),
        "line_total": round(float(row["price"]) * row["quantity"], 2),
        "image_url": image_path if image_path else PLACEHOLDER_IMAGE,
        "is_active": row.get("is_active", True),
        "stock_quantity": row.get("stock_quantity"),
    }


@app.post("/api/cart")
def add_to_cart(payload: CartAddIn, customer=Depends(require_customer)) -> dict:
    _require_db()
    product = repository.get_product_by_product_id(payload.product_id)
    if not product or not product.get("is_active"):
        raise HTTPException(status_code=404, detail="That product is no longer available.")
    try:
        repository.add_to_cart(customer.customer_id, payload.product_id, payload.size, payload.quantity)
    except Exception:
        logger.exception("Failed to add to cart")
        raise HTTPException(status_code=503, detail=FRIENDLY_DB_ERROR)
    items = [_serialize_cart_item(r) for r in repository.get_cart_items(customer.customer_id)]
    return {"ok": True, "items": items, "count": sum(i["quantity"] for i in items)}


@app.get("/api/cart")
def get_cart(customer=Depends(require_customer)) -> dict:
    _require_db()
    try:
        items = [_serialize_cart_item(r) for r in repository.get_cart_items(customer.customer_id)]
    except Exception:
        logger.exception("Failed to load cart")
        raise HTTPException(status_code=503, detail=FRIENDLY_DB_ERROR)
    return {
        "ok": True,
        "items": items,
        "count": sum(i["quantity"] for i in items),
        "subtotal": round(sum(i["line_total"] for i in items), 2),
    }


@app.put("/api/cart/{item_id}")
def update_cart_item(item_id: int, payload: CartUpdateIn, customer=Depends(require_customer)) -> dict:
    _require_db()
    try:
        repository.update_cart_item_quantity(customer.customer_id, item_id, payload.quantity)
    except Exception:
        logger.exception("Failed to update cart item")
        raise HTTPException(status_code=503, detail=FRIENDLY_DB_ERROR)
    items = [_serialize_cart_item(r) for r in repository.get_cart_items(customer.customer_id)]
    return {
        "ok": True,
        "items": items,
        "count": sum(i["quantity"] for i in items),
        "subtotal": round(sum(i["line_total"] for i in items), 2),
    }


@app.delete("/api/cart/{item_id}")
def delete_cart_item(item_id: int, customer=Depends(require_customer)) -> dict:
    _require_db()
    try:
        repository.remove_cart_item(customer.customer_id, item_id)
    except Exception:
        logger.exception("Failed to remove cart item")
        raise HTTPException(status_code=503, detail=FRIENDLY_DB_ERROR)
    items = [_serialize_cart_item(r) for r in repository.get_cart_items(customer.customer_id)]
    return {
        "ok": True,
        "items": items,
        "count": sum(i["quantity"] for i in items),
        "subtotal": round(sum(i["line_total"] for i in items), 2),
    }


# ----------------------------------------------------------------------
# Public catalog (read-only, active products only)
# ----------------------------------------------------------------------
@app.get("/api/products")
def public_products(gender: Optional[str] = None, category: Optional[str] = None) -> dict:
    _require_db()
    try:
        rows = repository.list_products(only_active=True, gender=gender, category=category, limit=100)
    except Exception:
        logger.exception("Failed to list public products")
        raise HTTPException(status_code=503, detail=FRIENDLY_DB_ERROR)
    return {"ok": True, "products": [serialize_product(p) for p in rows if p["stock_quantity"] > 0]}


# ----------------------------------------------------------------------
# /recommend — the core personalized, catalog-backed pipeline
# ----------------------------------------------------------------------
@app.post("/recommend")
async def recommend(file: UploadFile = File(...), customer=Depends(require_customer)) -> JSONResponse:
    _require_db()
    try:
        _ensure_models_loaded()
    except Exception:
        logger.exception("Model loading failed in /recommend")
        return JSONResponse(status_code=500, content={"ok": False, "message": FRIENDLY_SERVER_ERROR})

    try:
        frame = await _read_frame(file)
    except HTTPException as exc:
        return JSONResponse(status_code=exc.status_code, content={"ok": False, "message": exc.detail})

    try:
        with model_state.lock:
            detection = run_detection(frame, model_state.pose_detector, model_state.seg_detector)
    except Exception:
        logger.exception("Detection failed in /recommend")
        return JSONResponse(status_code=500, content={"ok": False, "message": FRIENDLY_SERVER_ERROR})

    if not detection.person_detected:
        return JSONResponse(status_code=422, content={"ok": False, "message": FRIENDLY_INVALID_IMAGE})

    try:
        result = run_catalog_recommendation(
            customer_name=customer.name, customer_age=customer.age, customer_gender=customer.gender,
            skin_tone_hex=detection.skin_tone_hex, clothing_type=detection.clothing_type,
            garment_color_hex=detection.garment_color_hex,
        )
    except Exception:
        logger.exception("Catalog recommendation pipeline crashed")
        return JSONResponse(status_code=502, content={"ok": False, "message": "We couldn't generate recommendations right now. Please try again."})

    if not result.ok:
        return JSONResponse(status_code=422, content={"ok": False, "message": result.message})

    recommended_products = [
        {**serialize_product(p.product), "reason": p.reason, "match_score": p.match_score, "source": p.source}
        for p in result.recommended_products
    ]
    complete_the_look_items = [serialize_product(p) for p in result.complete_the_look]

    recommendation_id = None
    try:
        recommendation_id = repository.insert_recommendation(
            user_id=None,
            skin_tone_hex=detection.skin_tone_hex,
            clothing_type=detection.clothing_type,
            clothing_color_hex=detection.garment_color_hex,
            openrouter_response={
                "recommended_colors": result.recommended_colors,
                "outfit_ideas": result.outfit_ideas,
                "styling_tips": result.styling_tips,
            },
            customer_id=customer.customer_id,
            recommended_products=[{"product_id": p["product_id"], "reason": p["reason"], "match_score": p["match_score"]} for p in recommended_products],
            complete_the_look=[p["product_id"] for p in complete_the_look_items],
        )
    except Exception:
        logger.exception("Failed to persist recommendation (non-fatal, continuing)")

    return JSONResponse(status_code=200, content={
        "ok": True,
        "recommendation_id": recommendation_id,
        "customer": {"name": customer.name, "age": customer.age, "gender": customer.gender},
        "clothing_type": detection.clothing_type,
        "skin_tone": detection.skin_tone_hex,
        "garment_color": detection.garment_color_hex,
        "greeting": result.greeting,
        "recommended_colors": result.recommended_colors,
        "outfit_ideas": result.outfit_ideas,
        "styling_tips": result.styling_tips,
        "recommended_products": recommended_products,
        "complete_the_look": {
            "items": complete_the_look_items,
            "total_price": result.complete_the_look_total,
        },
        "message": result.message,
    })


# ----------------------------------------------------------------------
# Virtual try-on — 100% free, local, no API key (ai/free_tryon.py)
#
# Multi-category: the garment's own catalog category/sub_category
# (Dress / Shirt / Top / Bottom / Accessory-Earrings) drives which
# compositing strategy ai/free_tryon.run_free_tryon() uses — see that
# module's docstring. `category` is an optional override so a caller
# can force a specific pipeline (e.g. a product mis-filed in the
# catalog); it is NOT required, and existing callers that only send
# `file` + `product_id` are unaffected.
# ----------------------------------------------------------------------
@app.post("/api/tryon")
async def tryon(
    file: UploadFile = File(...),
    product_id: str = Form(...),
    category: Optional[str] = Form(None),
) -> JSONResponse:
    _require_db()
    try:
        _ensure_models_loaded()
    except Exception:
        logger.exception("Model loading failed in /api/tryon")
        return JSONResponse(status_code=500, content={"ok": False, "message": FRIENDLY_SERVER_ERROR})

    try:
        frame = await _read_frame(file)
    except HTTPException as exc:
        return JSONResponse(status_code=exc.status_code, content={"ok": False, "message": exc.detail})

    product = repository.get_product_by_product_id(product_id)
    if not product or not product.get("is_active"):
        return JSONResponse(status_code=404, content={"ok": False, "message": "That product is no longer available."})

    try:
        garment_bytes = _load_garment_bytes(product)
    except TryOnError as exc:
        return JSONResponse(status_code=422, content={"ok": False, "message": str(exc)})

    effective_category = category or product.get("category")
    sub_category = product.get("sub_category")

    try:
        with model_state.lock:
            result_bgr = run_free_tryon(
                frame, garment_bytes, model_state.pose_detector,
                category=effective_category, sub_category=sub_category,
            )
    except TryOnError as exc:
        return JSONResponse(status_code=422, content={"ok": False, "message": str(exc)})
    except Exception:
        logger.exception("Unexpected virtual try-on failure")
        return JSONResponse(status_code=500, content={"ok": False, "message": "Virtual try-on isn't available right now. You can still view the product details."})

    ok, buf = cv2.imencode(".jpg", result_bgr, [int(cv2.IMWRITE_JPEG_QUALITY), 90])
    if not ok:
        return JSONResponse(status_code=500, content={"ok": False, "message": FRIENDLY_SERVER_ERROR})

    # Returned as a data URL rather than written to disk — consistent
    # with never persisting a shopper's own photo, and it means no
    # extra file-serving route or PUBLIC_BASE_URL is needed for this.
    b64 = base64.b64encode(buf.tobytes()).decode("ascii")
    return JSONResponse(status_code=200, content={
        "ok": True,
        "image_url": f"data:image/jpeg;base64,{b64}",
        "product_id": product_id,
        "category": effective_category,
    })


# ----------------------------------------------------------------------
# Size / Fit recommendation — Step B of the try-on upgrade.
#
# Reuses the EXISTING pose model (model_state.pose_detector) — no new
# vision model is loaded for this. Reads a product's own size chart
# from product_size_charts when one exists (repository.get_size_chart),
# otherwise ai.measurement_engine falls back to a documented generic
# chart. `height_cm` is optional: without it the engine still returns
# a best-effort size, just capped at "Low" confidence.
# ----------------------------------------------------------------------
@app.post("/api/size-recommend")
async def size_recommend(
    file: UploadFile = File(...),
    product_id: str = Form(...),
    height_cm: Optional[float] = Form(None),
) -> JSONResponse:
    _require_db()
    try:
        _ensure_models_loaded()
    except Exception:
        logger.exception("Model loading failed in /api/size-recommend")
        return JSONResponse(status_code=500, content={"ok": False, "message": FRIENDLY_SERVER_ERROR})

    try:
        frame = await _read_frame(file)
    except HTTPException as exc:
        return JSONResponse(status_code=exc.status_code, content={"ok": False, "message": exc.detail})

    product = repository.get_product_by_product_id(product_id)
    if not product or not product.get("is_active"):
        return JSONResponse(status_code=404, content={"ok": False, "message": "That product is no longer available."})

    if height_cm is not None and not (100.0 <= height_cm <= 230.0):
        return JSONResponse(status_code=400, content={"ok": False, "message": "Please enter a height between 100cm and 230cm, or leave it blank."})

    try:
        with model_state.lock:
            pose_result = model_state.pose_detector.infer(frame)
    except Exception:
        logger.exception("Pose inference failed in /api/size-recommend")
        return JSONResponse(status_code=500, content={"ok": False, "message": FRIENDLY_SERVER_ERROR})

    primary_person = pose_result.primary_person
    if primary_person is None:
        return JSONResponse(status_code=200, content={"ok": False, "message": FRIENDLY_INVALID_IMAGE})

    try:
        proportions = estimate_proportions(primary_person, height_cm)
    except MeasurementError as exc:
        return JSONResponse(status_code=200, content={"ok": False, "message": str(exc)})

    try:
        chart_rows = repository.get_size_chart(product_id)
    except Exception:
        logger.exception("Could not load product size chart; falling back to default chart")
        chart_rows = []

    recommendation = recommend_size(proportions, chart_rows, chart_is_product_specific=bool(chart_rows))

    return JSONResponse(status_code=200, content={
        "ok": True,
        "product_id": product_id,
        "recommended_size": recommendation.recommended_size,
        "expected_fit": recommendation.expected_fit,
        "confidence": recommendation.confidence,
        "chart_source": recommendation.chart_source,
        "calibrated_with_height": proportions.calibrated_with_height,
        "measurements_cm": {
            "shoulder_width": proportions.shoulder_width_cm,
            "chest": proportions.chest_cm,
            "waist": proportions.waist_cm,
            "hip": proportions.hip_cm,
            "torso_length": proportions.torso_length_cm,
            "leg_length": proportions.leg_length_cm,
        },
        "message": None if proportions.calibrated_with_height else
            "Enter your height for a more accurate size recommendation.",
    })


# ----------------------------------------------------------------------
# Realistic AI Try-On — Step D of the try-on upgrade.
#
# This is the SECOND, clearly separate try-on mode alongside the
# existing free/local /api/tryon above:
#   /api/tryon            = fast, local, geometric compositing (unchanged)
#   /api/tryon/realistic  = pretrained IDM-VTON/CatVTON model, run on a
#                            FREE external GPU endpoint (ai/tryon_provider.py)
#
# No heavy model is ever loaded or run on this machine for this route.
# If no free endpoint is configured yet, or it's unreachable/slow, this
# returns a friendly "temporarily unavailable" response with ok=False
# — it never raises a 500 or crashes the app, and the rest of
# SnapRetail (including the Live AR Preview from Step C) is completely
# unaffected either way.
# ----------------------------------------------------------------------
UNAVAILABLE_MESSAGE = "Realistic Try-On is temporarily unavailable right now. You can still use the Live Preview."


@app.post("/api/tryon/realistic")
async def tryon_realistic(
    file: UploadFile = File(...),
    product_id: str = Form(...),
    category: Optional[str] = Form(None),
) -> JSONResponse:
    _require_db()

    provider = get_provider()
    if provider is None:
        return JSONResponse(status_code=200, content={"ok": False, "unavailable": True, "message": UNAVAILABLE_MESSAGE})

    try:
        frame = await _read_frame(file)  # reuses the exact same validation/size-cap as /api/tryon
    except HTTPException as exc:
        return JSONResponse(status_code=exc.status_code, content={"ok": False, "message": exc.detail})

    product = repository.get_product_by_product_id(product_id)
    if not product or not product.get("is_active"):
        return JSONResponse(status_code=404, content={"ok": False, "message": "That product is no longer available."})

    try:
        garment_bytes = _load_garment_bytes(product)  # same helper /api/tryon already uses
    except TryOnError as exc:
        return JSONResponse(status_code=422, content={"ok": False, "message": str(exc)})

    ok, buf = cv2.imencode(".jpg", frame, [int(cv2.IMWRITE_JPEG_QUALITY), 92])
    if not ok:
        return JSONResponse(status_code=500, content={"ok": False, "message": FRIENDLY_SERVER_ERROR})
    person_bytes = buf.tobytes()

    effective_category = (category or product.get("category") or "top").strip().lower()

    try:
        loop = asyncio.get_event_loop()
        result_bytes = await loop.run_in_executor(None, provider.generate, person_bytes, garment_bytes, effective_category)
    except TryOnProviderError as exc:
        logger.warning("Realistic try-on unavailable: %s", exc)
        return JSONResponse(status_code=200, content={"ok": False, "unavailable": True, "message": str(exc) or UNAVAILABLE_MESSAGE})
    except Exception:
        logger.exception("Unexpected realistic try-on failure")
        return JSONResponse(status_code=200, content={"ok": False, "unavailable": True, "message": UNAVAILABLE_MESSAGE})

    b64 = base64.b64encode(result_bytes).decode("ascii")
    return JSONResponse(status_code=200, content={
        "ok": True,
        "image_url": f"data:image/jpeg;base64,{b64}",
        "product_id": product_id,
        "category": effective_category,
    })


# ----------------------------------------------------------------------
# PDF / QR report for a completed recommendation
# ----------------------------------------------------------------------
@app.post("/api/recommendations/{recommendation_id}/report")
def generate_report(recommendation_id: int, customer=Depends(require_customer)) -> dict:
    _require_db()
    with db_pool.get_cursor() as cur:
        cur.execute("SELECT * FROM recommendations WHERE id = %s", (recommendation_id,))
        rec = cur.fetchone()

    if not rec or rec.get("customer_id") != customer.customer_id:
        raise HTTPException(status_code=404, detail="Recommendation not found.")

    products_json = rec.get("recommended_products") or []
    product_ids = [p["product_id"] for p in products_json if isinstance(p, dict) and "product_id" in p]
    products = repository.get_products_by_product_ids(product_ids)
    by_id = {p["product_id"]: p for p in products}
    reason_by_id = {p["product_id"]: p.get("reason", "") for p in products_json if isinstance(p, dict)}

    style = rec.get("openrouter_response") or {}
    report_products = [
        {"product_id": pid, "name": by_id[pid]["product_name"], "price": float(by_id[pid]["price"]), "reason": reason_by_id.get(pid, "")}
        for pid in product_ids if pid in by_id
    ]

    try:
        qr_path = generate_qr(f"SnapRetail recommendation #{recommendation_id} for {customer.name}")
    except Exception:
        logger.exception("QR generation failed")
        qr_path = None

    try:
        report = ReportData(
            timestamp=str(rec["created_at"]),
            skin_tone_hex=rec.get("skin_tone_hex") or "N/A",
            clothing_type=rec.get("clothing_type") or "Unknown",
            clothing_color_hex=rec.get("clothing_color_hex") or "N/A",
            recommended_colors=style.get("recommended_colors", []),
            recommended_outfits=style.get("outfit_ideas", []),
            styling_tips=style.get("styling_tips", []),
            qr_code_path=qr_path,
            recommended_products=report_products,
            customer_name=customer.name,
        )
        pdf_path = generate_pdf_report(report)
    except Exception:
        logger.exception("PDF generation failed")
        raise HTTPException(status_code=500, detail="Could not generate the PDF report right now.")

    try:
        with db_pool.get_cursor(commit=True) as cur:
            cur.execute(
                "UPDATE recommendations SET pdf_path = %s, qr_path = %s WHERE id = %s",
                (str(pdf_path), str(qr_path) if qr_path else None, recommendation_id),
            )
    except Exception:
        logger.exception("Failed to record report paths (non-fatal)")

    return {
        "ok": True,
        "pdf_url": f"/api/files/pdf/{pdf_path.name}",
        "qr_url": f"/api/files/qr/{qr_path.name}" if qr_path else None,
    }


@app.get("/api/files/pdf/{filename}")
def get_pdf_file(filename: str):
    safe = _safe_filename(filename)
    path = PDF_DIR / safe
    if not path.exists():
        raise HTTPException(status_code=404, detail="Report not found.")
    return FileResponse(path, media_type="application/pdf", filename=safe)


@app.get("/api/files/qr/{filename}")
def get_qr_file(filename: str):
    safe = _safe_filename(filename)
    path = QR_DIR / safe
    if not path.exists():
        raise HTTPException(status_code=404, detail="QR code not found.")
    return FileResponse(path, media_type="image/png", filename=safe)


# ----------------------------------------------------------------------
# Admin auth
# ----------------------------------------------------------------------
@app.post("/api/admin/login")
def admin_login(payload: AdminLoginIn, response: Response) -> dict:
    _require_db()
    admin = repository.get_admin_by_username(payload.username)
    # Always run verify_password (even against a dummy hash) so a
    # nonexistent username doesn't respond measurably faster than a
    # wrong password — a basic timing-attack mitigation.
    dummy_hash = "$2b$12$CywvA1r6R.0i6Y0Xz7l3z.4b0m8G7t0y3q0f5l9m1o2p3q4r5s6t7"
    stored_hash = admin["password_hash"] if admin else dummy_hash
    valid = verify_password(payload.password, stored_hash)

    if not admin or not valid:
        raise HTTPException(status_code=401, detail="Invalid username or password.")

    token = create_admin_token(admin["id"], admin["username"])
    response.set_cookie(
        key=settings.admin_auth.cookie_name, value=token, httponly=True, samesite="lax",
        secure=COOKIE_SECURE, max_age=settings.admin_auth.token_expiry_minutes * 60,
    )
    return {"ok": True, "username": admin["username"]}


@app.post("/api/admin/logout")
def admin_logout(response: Response) -> dict:
    response.delete_cookie(settings.admin_auth.cookie_name)
    return {"ok": True}


@app.get("/api/admin/me")
def admin_me(admin=Depends(require_admin)) -> dict:
    return {"ok": True, "username": admin.username}


# ----------------------------------------------------------------------
# Fashion designer authentication and workspace
# ----------------------------------------------------------------------
@app.post("/api/designer/login")
def designer_login(payload: DesignerLoginIn, response: Response) -> dict:
    _require_db()
    designer = repository.get_designer_by_username(payload.username)
    dummy_hash = "$2b$12$CywvA1r6R.0i6Y0Xz7l3z.4b0m8G7t0y3q0f5l9m1o2p3q4r5s6t7"
    stored_hash = designer["password_hash"] if designer else dummy_hash
    valid = verify_password(payload.password, stored_hash)
    if not designer or not valid:
        raise HTTPException(status_code=401, detail="Invalid username or password.")

    token = create_designer_token(designer["id"], designer["username"])
    response.set_cookie(
        key="snapretail_designer_token", value=token, httponly=True, samesite="lax",
        secure=COOKIE_SECURE, max_age=settings.admin_auth.token_expiry_minutes * 60,
    )
    return {"ok": True, "username": designer["username"]}


@app.post("/api/designer/logout")
def designer_logout(response: Response) -> dict:
    response.delete_cookie("snapretail_designer_token")
    return {"ok": True}


@app.get("/api/designer/me")
def designer_me(designer=Depends(require_designer)) -> dict:
    return {"ok": True, "username": designer.username}


@app.get("/api/designer/orders")
def designer_orders(designer=Depends(require_designer)) -> dict:
    _require_db()
    rows = repository.list_designer_custom_orders(designer.designer_id)
    return {"ok": True, "orders": [_serialize_custom_order(row) for row in rows]}


@app.patch("/api/designer/orders/{order_id}/status")
def designer_update_order_status(
    order_id: int, payload: DesignerStatusIn, designer=Depends(require_designer),
) -> dict:
    _require_db()
    row = repository.set_designer_order_status(order_id, designer.designer_id, payload.status)
    if row is None:
        raise HTTPException(status_code=409, detail="This project is no longer available for a status update.")
    return {"ok": True, "order": _serialize_custom_order(row)}


@app.post("/api/designer/orders/{order_id}/design")
async def designer_upload_design(
    order_id: int, image: UploadFile = File(...), note: str = Form(""),
    designer=Depends(require_designer),
) -> dict:
    _require_db()
    existing = repository.get_custom_order(order_id)
    if existing is None or existing.get("designer_id") != designer.designer_id:
        raise HTTPException(status_code=404, detail="Assigned project not found.")
    if existing["status"] not in ("assigned", "in_progress", "revision_requested"):
        raise HTTPException(status_code=409, detail="This project is not accepting a design upload.")
    try:
        saved = validate_and_save_custom_order_image(await image.read(settings.upload.max_bytes + 1))
    except ImageValidationError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    try:
        row = repository.submit_designer_order(
            order_id, designer.designer_id, saved.filename, saved.path.read_bytes(), note.strip(),
        )
    except Exception:
        logger.exception("Failed to save designer submission")
        raise HTTPException(status_code=503, detail=FRIENDLY_DB_ERROR)
    finally:
        _delete_staged_custom_order_image(saved.filename)
    if row is None:
        raise HTTPException(status_code=409, detail="This project changed while the design was uploading. Refresh and try again.")
    return {"ok": True, "order": _serialize_custom_order(row)}


# ----------------------------------------------------------------------
# Admin: dashboard stats
# ----------------------------------------------------------------------
@app.get("/api/admin/designers")
def admin_list_designers(admin=Depends(require_admin)) -> dict:
    _require_db()
    return {"ok": True, "designers": repository.list_designer_users()}


@app.post("/api/admin/designers")
def admin_create_designer(payload: DesignerCreateIn, admin=Depends(require_admin)) -> dict:
    _require_db()
    row = repository.create_designer_user(payload.username, hash_password(payload.password))
    if row is None:
        raise HTTPException(status_code=409, detail="That designer username already exists.")
    return {"ok": True, "designer": row}


@app.get("/api/admin/custom-orders")
def admin_list_custom_orders(admin=Depends(require_admin)) -> dict:
    _require_db()
    rows = repository.list_custom_orders()
    return {"ok": True, "orders": [_serialize_custom_order(row) for row in rows]}


@app.post("/api/admin/custom-orders/{order_id}/assign")
def admin_assign_custom_order(
    order_id: int, payload: CustomOrderAssignIn, admin=Depends(require_admin),
) -> dict:
    _require_db()
    designer_ids = {row["id"] for row in repository.list_designer_users()}
    if payload.designer_id not in designer_ids:
        raise HTTPException(status_code=404, detail="Designer account not found.")
    row = repository.assign_custom_order(order_id, payload.designer_id)
    if row is None:
        if repository.get_custom_order(order_id) is None:
            raise HTTPException(status_code=404, detail="Custom order not found.")
        raise HTTPException(status_code=409, detail="Submitted or approved projects cannot be reassigned.")
    return {"ok": True, "order": _serialize_custom_order(row)}


@app.post("/api/admin/custom-orders/{order_id}/review")
def admin_review_custom_order(
    order_id: int, payload: CustomOrderReviewIn, admin=Depends(require_admin),
) -> dict:
    _require_db()
    row = repository.review_custom_order(order_id, payload.status, payload.feedback.strip())
    if row is None:
        if repository.get_custom_order(order_id) is None:
            raise HTTPException(status_code=404, detail="Custom order not found.")
        raise HTTPException(status_code=409, detail="Only submitted designs can be reviewed.")
    return {"ok": True, "order": _serialize_custom_order(row)}


@app.get("/api/admin/stats")
def admin_stats(admin=Depends(require_admin)) -> dict:
    _require_db()
    return {"ok": True, "stats": repository.get_product_stats()}


# ----------------------------------------------------------------------
# Admin: product catalog CRUD
# ----------------------------------------------------------------------
@app.get("/api/admin/products")
def admin_list_products(
    search: Optional[str] = None, category: Optional[str] = None, gender: Optional[str] = None,
    status: Optional[str] = None,  # active | inactive | all
    admin=Depends(require_admin),
) -> dict:
    _require_db()
    only_active = status == "active"
    rows = repository.list_products(only_active=only_active, gender=gender, category=category, search=search, limit=500)
    if status == "inactive":
        rows = [r for r in rows if not r["is_active"]]
    return {"ok": True, "products": [serialize_product(p) for p in rows]}


@app.get("/api/admin/categories")
def admin_categories(admin=Depends(require_admin)) -> dict:
    _require_db()
    return {"ok": True, "categories": repository.list_categories()}


def _parse_sizes_field(raw: Optional[str]) -> list[str]:
    if not raw:
        return []
    return [s.strip() for s in raw.split(",") if s.strip()]


@app.post("/api/admin/products")
async def admin_create_product(
    product_id: str = Form(...), product_name: str = Form(...), category: str = Form(...),
    gender: str = Form(...), primary_color: str = Form(...), price: float = Form(...),
    stock_quantity: int = Form(...), sub_category: Optional[str] = Form(None),
    secondary_color: Optional[str] = Form(None), style: Optional[str] = Form(None),
    occasion: Optional[str] = Form(None), season: Optional[str] = Form(None),
    age_group: Optional[str] = Form(None), available_sizes: Optional[str] = Form(None),
    description: Optional[str] = Form(None), image: Optional[UploadFile] = File(None),
    fabric: Optional[str] = Form(None), pattern: Optional[str] = Form(None),
    blouse_piece: Optional[bool] = Form(None),
    admin=Depends(require_admin),
) -> dict:
    _require_db()

    payload = ProductIn(
        product_id=product_id, product_name=product_name, category=category, sub_category=sub_category,
        gender=gender, primary_color=primary_color, secondary_color=secondary_color, style=style,
        occasion=occasion, season=season, age_group=age_group, price=price,
        available_sizes=_parse_sizes_field(available_sizes), stock_quantity=stock_quantity, description=description,
        fabric=fabric, pattern=pattern, blouse_piece=blouse_piece,
    )

    if repository.get_product_by_product_id(payload.product_id):
        raise HTTPException(status_code=409, detail=f"Product ID '{payload.product_id}' already exists.")

    image_path = None
    if image is not None and image.filename:
        raw = await image.read()
        try:
            saved = validate_and_save_product_image(raw, image.content_type)
        except ImageValidationError as exc:
            raise HTTPException(status_code=400, detail=str(exc))
        image_path = saved.url_path

    data = payload.model_dump()
    data["is_active"] = True
    if image_path:
        data["image_path"] = image_path

    row = repository.create_store_product(data)
    return {
        "ok": True,
        "product": serialize_product(row),
        "recommendation_eligibility": describe_recommendation_eligibility(row),
    }


@app.put("/api/admin/products/{product_id}")
async def admin_update_product(
    product_id: str, product_name: Optional[str] = Form(None), category: Optional[str] = Form(None),
    gender: Optional[str] = Form(None), primary_color: Optional[str] = Form(None), price: Optional[float] = Form(None),
    stock_quantity: Optional[int] = Form(None), sub_category: Optional[str] = Form(None),
    secondary_color: Optional[str] = Form(None), style: Optional[str] = Form(None),
    occasion: Optional[str] = Form(None), season: Optional[str] = Form(None),
    age_group: Optional[str] = Form(None), available_sizes: Optional[str] = Form(None),
    description: Optional[str] = Form(None), is_active: Optional[bool] = Form(None),
    fabric: Optional[str] = Form(None), pattern: Optional[str] = Form(None),
    blouse_piece: Optional[bool] = Form(None),
    image: Optional[UploadFile] = File(None), admin=Depends(require_admin),
) -> dict:
    _require_db()

    existing = repository.get_product_by_product_id(product_id)
    if not existing:
        raise HTTPException(status_code=404, detail="Product not found.")

    payload = ProductUpdateIn(
        product_name=product_name, category=category, sub_category=sub_category, gender=gender,
        primary_color=primary_color, secondary_color=secondary_color, style=style, occasion=occasion,
        season=season, age_group=age_group, price=price,
        available_sizes=_parse_sizes_field(available_sizes) if available_sizes is not None else None,
        stock_quantity=stock_quantity, description=description, is_active=is_active,
        fabric=fabric, pattern=pattern, blouse_piece=blouse_piece,
    )
    data = {k: v for k, v in payload.model_dump().items() if v is not None}

    if image is not None and image.filename:
        raw = await image.read()
        try:
            saved = validate_and_save_product_image(raw, image.content_type)
        except ImageValidationError as exc:
            raise HTTPException(status_code=400, detail=str(exc))
        delete_product_image(existing.get("image_path"))
        data["image_path"] = saved.url_path

    row = repository.update_store_product(product_id, data)
    if not row:
        raise HTTPException(status_code=404, detail="Product not found.")
    return {
        "ok": True,
        "product": serialize_product(row),
        "recommendation_eligibility": describe_recommendation_eligibility(row),
    }


@app.delete("/api/admin/products/{product_id}")
def admin_delete_product(product_id: str, admin=Depends(require_admin)) -> dict:
    """Soft delete (deactivate) — preferred so past recommendations and
    order history stay valid. The product simply stops being offered."""
    _require_db()
    row = repository.set_product_active(product_id, False)
    if not row:
        raise HTTPException(status_code=404, detail="Product not found.")
    return {"ok": True, "product": serialize_product(row)}


@app.post("/api/admin/products/{product_id}/activate")
def admin_activate_product(product_id: str, admin=Depends(require_admin)) -> dict:
    _require_db()
    row = repository.set_product_active(product_id, True)
    if not row:
        raise HTTPException(status_code=404, detail="Product not found.")
    return {"ok": True, "product": serialize_product(row)}


# Serve the frontend last so it never shadows the API routes above.
app.mount("/", StaticFiles(directory=str(STATIC_DIR), html=True), name="static")
