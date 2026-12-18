"""
config.py
Central configuration for Snap Retail Mirror.

All tunables live here so the rest of the codebase never hardcodes
magic numbers or reads os.environ directly. Import this module and
use `settings` everywhere.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

try:
    # Optional: if python-dotenv is installed, load a local .env file.
    from dotenv import load_dotenv

    load_dotenv()
except ImportError:
    pass


BASE_DIR = Path(__file__).resolve().parent
ASSETS_DIR = BASE_DIR / "assets"
SNAPSHOTS_DIR = BASE_DIR / "snapshots"
LOGS_DIR = BASE_DIR / "logs"
QR_DIR = SNAPSHOTS_DIR / "qr"
PDF_DIR = SNAPSHOTS_DIR / "pdf"
TRYON_DIR = SNAPSHOTS_DIR / "tryon"

# Product images uploaded by the admin panel. Served at /uploads/products/...
UPLOADS_DIR = BASE_DIR / "web" / "static" / "uploads"
PRODUCT_IMAGES_DIR = UPLOADS_DIR / "products"
CUSTOM_ORDER_IMAGES_DIR = BASE_DIR / "uploads" / "custom_orders"

for _dir in (
    ASSETS_DIR, SNAPSHOTS_DIR, LOGS_DIR, QR_DIR, PDF_DIR, TRYON_DIR,
    PRODUCT_IMAGES_DIR, CUSTOM_ORDER_IMAGES_DIR,
):
    _dir.mkdir(parents=True, exist_ok=True)


def _env_bool(name: str, default: bool) -> bool:
    val = os.getenv(name)
    if val is None:
        return default
    return val.strip().lower() in ("1", "true", "yes", "on")


def _env_int(name: str, default: int) -> int:
    val = os.getenv(name)
    try:
        return int(val) if val is not None else default
    except ValueError:
        return default


def _env_float(name: str, default: float) -> float:
    val = os.getenv(name)
    try:
        return float(val) if val is not None else default
    except ValueError:
        return default


@dataclass(frozen=True)
class CameraConfig:
    device_index: int = _env_int("CAMERA_INDEX", 0)
    width: int = _env_int("CAMERA_WIDTH", 1280)
    height: int = _env_int("CAMERA_HEIGHT", 720)
    target_fps: int = _env_int("CAMERA_TARGET_FPS", 30)
    reconnect_delay_sec: float = 1.5
    max_reconnect_attempts: int = 0  # 0 = retry forever


@dataclass(frozen=True)
class ModelConfig:
    # Exactly two models are loaded by this application. Do not add more.
    pose_model_path: str = os.getenv("POSE_MODEL_PATH", "yolo11n-pose.pt")
    seg_model_path: str = os.getenv("SEG_MODEL_PATH", "yolo11n-seg.pt")

    pose_conf_threshold: float = _env_float("POSE_CONF_THRESHOLD", 0.5)
    seg_conf_threshold: float = _env_float("SEG_CONF_THRESHOLD", 0.45)
    seg_iou_threshold: float = _env_float("SEG_IOU_THRESHOLD", 0.5)

    # Force a device string ("cuda", "cuda:0", "cpu") or leave None to auto-detect.
    force_device: str | None = os.getenv("FORCE_DEVICE") or None

    # COCO-pose keypoint index for the nose, used for skin-tone sampling.
    nose_keypoint_index: int = 0
    skin_patch_size: int = 20  # 20x20 px crop around the nose

    # YOLO-Seg class names we treat as "garment" classes for clothing
    # classification / coloring. Anything else detected is ignored.
    garment_classes: tuple = (
        "shirt", "t-shirt", "tshirt", "hoodie", "sweater", "sweatshirt",
        "dress", "coat", "jacket", "blazer", "jeans", "pants", "trousers",
        "skirt", "shorts", "top", "blouse", "suit", "vest",
    )


@dataclass(frozen=True)
class ColorConfig:
    kmeans_clusters: int = _env_int("KMEANS_CLUSTERS", 3)
    kmeans_random_state: int = 42
    kmeans_max_iter: int = 100


@dataclass(frozen=True)
class OpenRouterConfig:
    api_key: str = os.getenv("OPENROUTER_API_KEY", "OPENROUTER_API_KEY")
    base_url: str = "https://openrouter.ai/api/v1/chat/completions"
    model: str = os.getenv("OPENROUTER_MODEL", "qwen/qwen-2.5-72b-instruct")
    timeout_sec: float = _env_float("OPENROUTER_TIMEOUT_SEC", 30.0)
    max_retries: int = 2
    temperature: float = 0.7
    max_tokens: int = 900


@dataclass(frozen=True)
class FalConfig:
    api_key: str = os.getenv("FAL_KEY", "FAL_KEY")
    tryon_model: str = os.getenv("FAL_TRYON_MODEL", "fal-ai/kling/v1-5/kolors-virtual-try-on")
    submit_url: str = "https://queue.fal.run/{model}"
    status_url: str = "https://queue.fal.run/{model}/requests/{request_id}/status"
    result_url: str = "https://queue.fal.run/{model}/requests/{request_id}"
    poll_interval_sec: float = _env_float("FAL_POLL_INTERVAL_SEC", 2.0)
    poll_timeout_sec: float = _env_float("FAL_POLL_TIMEOUT_SEC", 120.0)
    request_timeout_sec: float = _env_float("FAL_REQUEST_TIMEOUT_SEC", 30.0)


@dataclass(frozen=True)
class RealisticTryOnConfig:
    """Config for the 'Realistic AI Try-On' mode (Step D) — a
    PRETRAINED image-based VTON model (CatVTON / IDM-VTON) called on a
    FREE external GPU endpoint. Never run locally: this project
    targets a laptop with Intel integrated graphics only, no CUDA GPU.

    Everything here is env-driven and swappable — see ai/tryon_provider.py.
    Leaving TRYON_SPACE_ID blank keeps this mode disabled/"temporarily
    unavailable" without breaking anything else in the app.
    """
    enabled: bool = _env_bool("TRYON_REALISTIC_ENABLED", True)
    # Only "gradio_space" exists today; kept as a plain string (not an
    # enum) so a second backend can be added later without reshaping
    # this file.
    backend: str = os.getenv("TRYON_BACKEND", "gradio_space")

    # --- gradio_space backend ---
    # A public/community Hugging Face Space id (e.g. "yisol/IDM-VTON")
    # or your own deployed Space. Blank = Realistic Try-On disabled.
    space_id: str = os.getenv("TRYON_SPACE_ID", "")
    # Only needed if the Space requires a signed-in HF account (common
    # for ZeroGPU-backed demo Spaces). Free to create at
    # https://huggingface.co/settings/tokens
    hf_token: str = os.getenv("HF_TOKEN", "")
    # The exact predict endpoint name for your chosen Space — check
    # <space-url>?view=api. Commonly "/tryon" for IDM-VTON-style demos,
    # but this varies between forks.
    api_name: str = os.getenv("TRYON_SPACE_API_NAME", "/tryon")
    # Some forks expect the "human" image as a plain file; newer
    # Gradio ImageEditor-based forks expect
    # {"background": file, "layers": [], "composite": None}. Check the
    # Space's API page and flip this if a call fails on the image input.
    human_image_as_editor_dict: bool = _env_bool("TRYON_HUMAN_IMAGE_AS_EDITOR_DICT", True)
    garment_description: str = os.getenv("TRYON_GARMENT_DESCRIPTION", "")
    denoise_steps: int = _env_int("TRYON_DENOISE_STEPS", 30)
    seed: int = _env_int("TRYON_SEED", 42)
    auto_mask: bool = _env_bool("TRYON_AUTO_MASK", True)
    auto_crop: bool = _env_bool("TRYON_AUTO_CROP", False)

    request_timeout_sec: float = _env_float("TRYON_REALISTIC_TIMEOUT_SEC", 90.0)


@dataclass(frozen=True)
class SanaConfig:
    """Config for the Design Your Outfit garment generator: NVIDIA Sana
    (SANA-Sprint) via the official Hugging Face Space
    `Efficient-Large-Model/SanaSprint` (Gradio, ZeroGPU). The Space is
    TEXT-TO-IMAGE ONLY -- its /infer endpoint takes no image input, so
    customer reference images cannot be passed to the model; they are
    still saved with the request for the designer.

    The Hugging Face token is read from HF_TOKEN (same variable the
    try-on provider uses), is only ever used server-side, and is never
    returned to the browser or logged. Blank SANA_SPACE_ID disables the
    feature (the endpoint then reports "unavailable").
    """
    enabled: bool = _env_bool("SANA_ENABLED", True)
    space_id: str = os.getenv("SANA_SPACE_ID", "Efficient-Large-Model/SanaSprint")
    hf_token: str = os.getenv("HF_TOKEN", "")
    api_name: str = os.getenv("SANA_API_NAME", "/infer")
    model_size: str = os.getenv("SANA_MODEL_SIZE", "1.6B")  # "0.6B" or "1.6B"
    width: int = _env_int("SANA_WIDTH", 768)
    height: int = _env_int("SANA_HEIGHT", 1024)
    guidance_scale: float = _env_float("SANA_GUIDANCE_SCALE", 4.5)
    num_inference_steps: int = _env_int("SANA_STEPS", 2)
    request_timeout_sec: float = _env_float("SANA_TIMEOUT_SEC", 120.0)


@dataclass(frozen=True)
class DatabaseConfig:
    host: str = os.getenv("POSTGRES_HOST", "localhost")
    port: int = _env_int("POSTGRES_PORT", 5432)
    dbname: str = os.getenv("POSTGRES_DB", "snap_retail_mirror")
    user: str = os.getenv("POSTGRES_USER", "POSTGRES_USER")
    password: str = os.getenv("POSTGRES_PASSWORD", "POSTGRES_PASSWORD")
    min_connections: int = _env_int("POSTGRES_MIN_CONN", 1)
    max_connections: int = _env_int("POSTGRES_MAX_CONN", 8)
    connect_timeout_sec: int = _env_int("POSTGRES_CONNECT_TIMEOUT", 5)
    statement_timeout_ms: int = _env_int("POSTGRES_STATEMENT_TIMEOUT_MS", 8000)


@dataclass(frozen=True)
class AdminAuthConfig:
    # Secret used to sign admin session JWTs. MUST be overridden in
    # production via the ADMIN_JWT_SECRET env var — the fallback below
    # is only for local/dev convenience and is intentionally obvious.
    jwt_secret: str = os.getenv("ADMIN_JWT_SECRET", "dev-only-insecure-secret-change-me")
    jwt_algorithm: str = "HS256"
    token_expiry_minutes: int = _env_int("ADMIN_TOKEN_EXPIRY_MINUTES", 480)
    cookie_name: str = "snapretail_admin_token"
    # Used only by scripts/seed_admin.py to create/update the first
    # admin account. Never logged, never returned by any API response.
    bootstrap_username: str = os.getenv("ADMIN_BOOTSTRAP_USERNAME", "admin")
    bootstrap_password: str = os.getenv("ADMIN_BOOTSTRAP_PASSWORD", "")


@dataclass(frozen=True)
class CustomerSessionConfig:
    jwt_secret: str = os.getenv("CUSTOMER_SESSION_SECRET", "dev-only-insecure-secret-change-me-2")
    jwt_algorithm: str = "HS256"
    token_expiry_minutes: int = _env_int("CUSTOMER_SESSION_EXPIRY_MINUTES", 240)
    cookie_name: str = "snapretail_customer_session"


@dataclass(frozen=True)
class UploadConfig:
    max_bytes: int = _env_int("MAX_UPLOAD_BYTES", 5 * 1024 * 1024)  # 5MB
    allowed_extensions: tuple = (".jpg", ".jpeg", ".png", ".webp")
    allowed_mime_types: tuple = ("image/jpeg", "image/png", "image/webp")
    max_dimension_px: int = _env_int("MAX_UPLOAD_DIMENSION_PX", 2000)


@dataclass(frozen=True)
class CatalogConfig:
    low_stock_threshold: int = _env_int("LOW_STOCK_THRESHOLD", 5)
    max_llm_candidates: int = _env_int("MAX_LLM_CANDIDATES", 18)
    max_recommended_products: int = _env_int("MAX_RECOMMENDED_PRODUCTS", 5)


@dataclass(frozen=True)
class ExecutorConfig:
    max_workers: int = _env_int("EXECUTOR_MAX_WORKERS", 6)
    task_timeout_sec: float = _env_float("EXECUTOR_TASK_TIMEOUT_SEC", 90.0)


@dataclass(frozen=True)
class UIConfig:
    window_name: str = "Snap Retail Mirror"
    side_panel_width: int = 420
    font_scale: float = 0.55
    line_thickness: int = 2
    show_fps: bool = True
    recommend_key: str = "r"
    quit_key: str = "q"
    snapshot_key: str = "s"
    toggle_pose_key: str = "p"
    toggle_seg_key: str = "m"


@dataclass(frozen=True)
class LoggingConfig:
    log_file: Path = LOGS_DIR / "snap_retail_mirror.log"
    level: str = os.getenv("LOG_LEVEL", "INFO")
    max_bytes: int = 5 * 1024 * 1024
    backup_count: int = 5


@dataclass(frozen=True)
class Settings:
    camera: CameraConfig = field(default_factory=CameraConfig)
    models: ModelConfig = field(default_factory=ModelConfig)
    color: ColorConfig = field(default_factory=ColorConfig)
    openrouter: OpenRouterConfig = field(default_factory=OpenRouterConfig)
    fal: FalConfig = field(default_factory=FalConfig)
    realistic_tryon: RealisticTryOnConfig = field(default_factory=RealisticTryOnConfig)
    sana: SanaConfig = field(default_factory=SanaConfig)
    database: DatabaseConfig = field(default_factory=DatabaseConfig)
    admin_auth: AdminAuthConfig = field(default_factory=AdminAuthConfig)
    customer_session: CustomerSessionConfig = field(default_factory=CustomerSessionConfig)
    upload: UploadConfig = field(default_factory=UploadConfig)
    catalog: CatalogConfig = field(default_factory=CatalogConfig)
    executor: ExecutorConfig = field(default_factory=ExecutorConfig)
    ui: UIConfig = field(default_factory=UIConfig)
    logging: LoggingConfig = field(default_factory=LoggingConfig)


settings = Settings()
