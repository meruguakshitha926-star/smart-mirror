"""
web/deps.py
Shared FastAPI dependencies (admin/customer auth) and response
serialization helpers, used by web/main.py.
"""

from __future__ import annotations

from typing import Any, Optional

from fastapi import Cookie, HTTPException

from auth.security import (
    AdminPrincipal, CustomerPrincipal, DesignerPrincipal, decode_admin_token,
    decode_customer_token, decode_designer_token,
)
from config import settings

PLACEHOLDER_IMAGE = "/assets/placeholder-product.svg"


def require_admin(
    snapretail_admin_token: Optional[str] = Cookie(default=None, alias="snapretail_admin_token"),
) -> AdminPrincipal:
    """Route dependency: 401s if there is no valid admin session. Used
    on every /api/admin/* route so a customer session can never reach
    admin-only data or actions."""
    if not snapretail_admin_token:
        raise HTTPException(status_code=401, detail="Admin login required.")
    principal = decode_admin_token(snapretail_admin_token)
    if principal is None:
        raise HTTPException(status_code=401, detail="Your admin session has expired. Please log in again.")
    return principal


def require_designer(
    snapretail_designer_token: Optional[str] = Cookie(default=None, alias="snapretail_designer_token"),
) -> DesignerPrincipal:
    if not snapretail_designer_token:
        raise HTTPException(status_code=401, detail="Designer login required.")
    principal = decode_designer_token(snapretail_designer_token)
    if principal is None:
        raise HTTPException(status_code=401, detail="Your designer session has expired. Please log in again.")
    return principal


def optional_customer(
    snapretail_customer_session: Optional[str] = Cookie(default=None, alias="snapretail_customer_session"),
) -> Optional[CustomerPrincipal]:
    """Best-effort: returns the customer profile if a valid session
    cookie is present, otherwise None (customer flow degrades to
    'please create a profile first' rather than a hard 401, since a
    customer profile is not a security boundary)."""
    if not snapretail_customer_session:
        return None
    return decode_customer_token(snapretail_customer_session)


def require_customer(
    snapretail_customer_session: Optional[str] = Cookie(default=None, alias="snapretail_customer_session"),
) -> CustomerPrincipal:
    if not snapretail_customer_session:
        raise HTTPException(status_code=400, detail="Please create your profile before continuing.")
    principal = decode_customer_token(snapretail_customer_session)
    if principal is None:
        raise HTTPException(status_code=400, detail="Your session expired. Please create your profile again.")
    return principal


def _stock_status(stock_quantity: int, is_active: bool) -> str:
    if not is_active or stock_quantity <= 0:
        return "out_of_stock"
    if stock_quantity <= settings.catalog.low_stock_threshold:
        return "low_stock"
    return "in_stock"


def serialize_product(p: dict[str, Any]) -> dict[str, Any]:
    """The single place that turns a store_products DB row into the
    JSON shape the frontend (admin table + customer product cards)
    consumes. Price is always a plain float, image always resolves to
    something renderable (a real upload or the shared fallback)."""
    image_path = p.get("image_path")
    image_url = image_path if image_path else PLACEHOLDER_IMAGE

    return {
        "product_id": p["product_id"],
        "product_name": p["product_name"],
        "category": p["category"],
        "sub_category": p.get("sub_category"),
        "gender": p["gender"],
        "primary_color": p["primary_color"],
        "secondary_color": p.get("secondary_color"),
        "style": p.get("style"),
        "occasion": p.get("occasion"),
        "season": p.get("season"),
        "age_group": p.get("age_group"),
        "price": float(p["price"]),
        "available_sizes": list(p.get("available_sizes") or []),
        "stock_quantity": p["stock_quantity"],
        "stock_status": _stock_status(p["stock_quantity"], p.get("is_active", True)),
        "image_url": image_url,
        "description": p.get("description"),
        "is_active": p.get("is_active", True),
        "fabric": p.get("fabric"),
        "pattern": p.get("pattern"),
        "blouse_piece": p.get("blouse_piece"),
    }
