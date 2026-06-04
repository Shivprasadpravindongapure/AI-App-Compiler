"""
schemas/design_schema.py
─────────────────────────
Stage 2 output: high-level architectural blueprint.

Covers:
  • Pages    – named UI screens with route, description, and actor ownership
  • Entities – data objects with attribute sketches (pre-DB, semantic level)
  • Flows    – user journeys that cross pages and entities
  • Roles    – named actor types with capability summaries
  • Assumptions – design-time decisions (separate from intent assumptions)

Design rules:
  • All list fields default to [] — never null.
  • String fields are stripped and must be non-empty.
  • Closed enum for page type prevents LLM hallucination.
"""

from __future__ import annotations

from enum import Enum
from typing import Annotated

from pydantic import BaseModel, Field, field_validator


# ── Shared annotation ─────────────────────────────────────────────────────────

NonEmptyStr = Annotated[str, Field(min_length=1)]


# ── Sub-models ────────────────────────────────────────────────────────────────

class PageType(str, Enum):
    """Structural role of the page in the application."""
    landing     = "landing"
    dashboard   = "dashboard"
    list_view   = "list_view"
    detail_view = "detail_view"
    form        = "form"
    auth        = "auth"
    settings    = "settings"
    report      = "report"
    error       = "error"
    other       = "other"


class PageSchema(BaseModel):
    """One UI screen / route in the application."""

    model_config = {"str_strip_whitespace": True}

    name: NonEmptyStr = Field(..., description="Human-readable page name (e.g. 'Product Listing').")
    route: NonEmptyStr = Field(..., description="URL route (e.g. '/products', '/orders/:id').")
    page_type: PageType = Field(default=PageType.other, description="Structural page category.")
    description: NonEmptyStr = Field(..., description="What this page does and who it serves.")
    allowed_roles: list[NonEmptyStr] = Field(
        default_factory=list,
        description="Which roles can access this page. Empty means public.",
    )
    requires_auth: bool = Field(default=False, description="Whether this page is behind authentication.")

    @field_validator("allowed_roles", mode="before")
    @classmethod
    def coerce_list(cls, v: object) -> list:
        if v is None:
            return []
        if isinstance(v, str):
            return [v] if v.strip() else []
        return v if isinstance(v, list) else []


class EntityAttribute(BaseModel):
    """A single semantic attribute of a domain entity (design-level, pre-DB)."""

    model_config = {"str_strip_whitespace": True}

    name: NonEmptyStr = Field(..., description="Attribute name (e.g. 'email', 'price').")
    data_type: NonEmptyStr = Field(
        ...,
        description="Semantic data type (e.g. 'string', 'number', 'boolean', 'date', 'reference').",
    )
    required: bool = Field(default=True)
    description: str = Field(default="")


class EntitySchema(BaseModel):
    """A core domain object tracked by the system (e.g. User, Product, Order)."""

    model_config = {"str_strip_whitespace": True}

    name: NonEmptyStr = Field(..., description="Entity name, PascalCase (e.g. 'Product').")
    description: str = Field(default="", description="What this entity represents.")
    attributes: list[EntityAttribute] = Field(
        default_factory=list,
        description="Semantic attributes of the entity.",
    )
    relationships: list[NonEmptyStr] = Field(
        default_factory=list,
        description=(
            "Named relationships to other entities "
            "(e.g. 'Order belongs to User', 'Product has many Reviews')."
        ),
    )

    @field_validator("attributes", "relationships", mode="before")
    @classmethod
    def coerce_list(cls, v: object) -> list:
        if v is None:
            return []
        return v if isinstance(v, list) else []


class FlowStep(BaseModel):
    """One step in a user journey."""

    model_config = {"str_strip_whitespace": True}

    step: int = Field(..., ge=1, description="1-based ordinal position of this step.")
    actor: NonEmptyStr = Field(..., description="Role performing this step (e.g. 'buyer').")
    action: NonEmptyStr = Field(..., description="What the actor does (e.g. 'adds item to cart').")
    page: str = Field(default="", description="Page where this step happens (optional).")
    result: str = Field(default="", description="Outcome of this step.")


class FlowSchema(BaseModel):
    """A named end-to-end user journey (e.g. 'Checkout Flow', 'Onboarding Flow')."""

    model_config = {"str_strip_whitespace": True}

    name: NonEmptyStr = Field(..., description="Flow name (e.g. 'Purchase Flow').")
    description: str = Field(default="")
    trigger: str = Field(default="", description="Event that starts this flow.")
    steps: list[FlowStep] = Field(
        default_factory=list,
        description="Ordered list of flow steps.",
        min_length=1,
    )

    @field_validator("steps", mode="before")
    @classmethod
    def coerce_list(cls, v: object) -> list:
        if v is None:
            return []
        return v if isinstance(v, list) else []


class RoleSchema(BaseModel):
    """A named actor type and their high-level capabilities."""

    model_config = {"str_strip_whitespace": True}

    name: NonEmptyStr = Field(..., description="Role name, lowercase (e.g. 'admin', 'buyer').")
    description: str = Field(default="", description="Who this role represents.")
    capabilities: list[NonEmptyStr] = Field(
        default_factory=list,
        description=(
            "High-level actions this role can perform "
            "(e.g. 'can list products', 'can approve refunds')."
        ),
    )

    @field_validator("capabilities", mode="before")
    @classmethod
    def coerce_list(cls, v: object) -> list:
        if v is None:
            return []
        if isinstance(v, str):
            return [v] if v.strip() else []
        return v if isinstance(v, list) else []


# ── Top-level schema ──────────────────────────────────────────────────────────

class SystemDesignSchema(BaseModel):
    """
    High-level architectural blueprint produced by Stage 2.

    Produced by: pipeline/system_designer.py
    Consumed by: pipeline/schema_generator.py
    """

    model_config = {"str_strip_whitespace": True}

    pages: list[PageSchema] = Field(
        default_factory=list,
        description="All UI pages / screens in the application.",
        min_length=1,
    )

    entities: list[EntitySchema] = Field(
        default_factory=list,
        description="Core domain entities (semantic level, before DB normalisation).",
        min_length=1,
    )

    flows: list[FlowSchema] = Field(
        default_factory=list,
        description="Named end-to-end user journeys.",
    )

    roles: list[RoleSchema] = Field(
        default_factory=list,
        description="Actor types and their capabilities.",
        min_length=1,
    )

    assumptions: list[NonEmptyStr] = Field(
        default_factory=list,
        description="Design-time decisions made to fill gaps in the intent.",
    )

    @field_validator("pages", "entities", "flows", "roles", "assumptions", mode="before")
    @classmethod
    def coerce_list(cls, v: object) -> list:
        if v is None:
            return []
        return v if isinstance(v, list) else []
