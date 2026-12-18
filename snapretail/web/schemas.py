"""
web/schemas.py
Pydantic request models for the SnapRetail Smart Store API. Keeping
these separate from web/main.py keeps the route file focused on
wiring, and gives FastAPI's automatic validation a clear place to
reject malformed input before it ever reaches the database layer.
"""

from __future__ import annotations

from typing import Optional

from pydantic import BaseModel, Field, field_validator

VALID_GENDERS = ("Male", "Female", "Other", "Prefer not to say")
VALID_PRODUCT_GENDERS = ("Male", "Female", "Other", "Unisex")


class CustomerProfileIn(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    age: int = Field(ge=5, le=120)
    gender: str

    @field_validator("name")
    @classmethod
    def _strip_name(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("Name is required")
        return v

    @field_validator("gender")
    @classmethod
    def _check_gender(cls, v: str) -> str:
        if v not in VALID_GENDERS:
            raise ValueError(f"Gender must be one of {VALID_GENDERS}")
        return v


class AdminLoginIn(BaseModel):
    username: str = Field(min_length=1, max_length=80)
    password: str = Field(min_length=1, max_length=200)


class DesignerLoginIn(AdminLoginIn):
    pass


class DesignerCreateIn(BaseModel):
    username: str = Field(min_length=1, max_length=80)
    password: str = Field(min_length=8, max_length=200)

    @field_validator("username")
    @classmethod
    def _strip_username(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Username is required")
        return value


class CustomOrderIn(BaseModel):
    outfit_type: str = Field(min_length=1, max_length=100)
    color: str = Field(min_length=1, max_length=100)
    fabric: str = Field(min_length=1, max_length=120)
    style: str = Field(min_length=1, max_length=120)
    stones: str = Field(min_length=1, max_length=120)
    embroidery: str = Field(min_length=1, max_length=120)
    notes: str = Field(default="", max_length=2000)

    @field_validator("outfit_type", "color", "fabric", "style", "stones", "embroidery")
    @classmethod
    def _strip_order_text(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("This field is required")
        return value

    @field_validator("notes")
    @classmethod
    def _strip_notes(cls, value: str) -> str:
        return value.strip()


class CustomOrderAssignIn(BaseModel):
    designer_id: int = Field(gt=0)


class CustomOrderReviewIn(BaseModel):
    status: str
    feedback: str = Field(default="", max_length=2000)

    @field_validator("status")
    @classmethod
    def _check_status(cls, value: str) -> str:
        if value not in ("approved", "revision_requested"):
            raise ValueError("Status must be approved or revision_requested")
        return value


class DesignerStatusIn(BaseModel):
    status: str

    @field_validator("status")
    @classmethod
    def _check_status(cls, value: str) -> str:
        if value != "in_progress":
            raise ValueError("Designer status must be in_progress")
        return value


class CartAddIn(BaseModel):
    product_id: str = Field(min_length=1, max_length=30)
    size: Optional[str] = Field(default=None, max_length=10)
    quantity: int = Field(default=1, ge=1, le=20)


class CartUpdateIn(BaseModel):
    quantity: int = Field(ge=0, le=20)  # 0 removes the item (see repository.update_cart_item_quantity)


class ProductIn(BaseModel):
    product_id: str = Field(min_length=1, max_length=30)
    product_name: str = Field(min_length=1, max_length=150)
    category: str = Field(min_length=1, max_length=50)
    sub_category: Optional[str] = None
    gender: str
    primary_color: str = Field(min_length=1, max_length=50)
    secondary_color: Optional[str] = None
    style: Optional[str] = None
    occasion: Optional[str] = None
    season: Optional[str] = None
    age_group: Optional[str] = None
    price: float = Field(ge=0)
    available_sizes: list[str] = Field(default_factory=list)
    stock_quantity: int = Field(ge=0)
    description: Optional[str] = None
    # Saree-specific (nullable — irrelevant/unused for other categories)
    fabric: Optional[str] = Field(default=None, max_length=120)
    pattern: Optional[str] = Field(default=None, max_length=150)
    blouse_piece: Optional[bool] = None

    @field_validator("gender")
    @classmethod
    def _check_gender(cls, v: str) -> str:
        if v not in VALID_PRODUCT_GENDERS:
            raise ValueError(f"Gender must be one of {VALID_PRODUCT_GENDERS}")
        return v


class ProductUpdateIn(BaseModel):
    """All fields optional — partial update."""
    product_name: Optional[str] = Field(default=None, max_length=150)
    category: Optional[str] = Field(default=None, max_length=50)
    sub_category: Optional[str] = None
    gender: Optional[str] = None
    primary_color: Optional[str] = Field(default=None, max_length=50)
    secondary_color: Optional[str] = None
    style: Optional[str] = None
    occasion: Optional[str] = None
    season: Optional[str] = None
    age_group: Optional[str] = None
    price: Optional[float] = Field(default=None, ge=0)
    available_sizes: Optional[list[str]] = None
    stock_quantity: Optional[int] = Field(default=None, ge=0)
    description: Optional[str] = None
    is_active: Optional[bool] = None
    # Saree-specific (nullable — irrelevant/unused for other categories)
    fabric: Optional[str] = Field(default=None, max_length=120)
    pattern: Optional[str] = Field(default=None, max_length=150)
    blouse_piece: Optional[bool] = None

    @field_validator("gender")
    @classmethod
    def _check_gender(cls, v: Optional[str]) -> Optional[str]:
        if v is not None and v not in VALID_PRODUCT_GENDERS:
            raise ValueError(f"Gender must be one of {VALID_PRODUCT_GENDERS}")
        return v
