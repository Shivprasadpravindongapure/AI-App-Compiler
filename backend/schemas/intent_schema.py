"""
schemas/intent_schema.py
─────────────────────────
Stage 1 output: structured intent extracted from a natural language prompt.

Design rules:
  • Every optional collection defaults to [] — never None / null in JSON output.
  • app_type is constrained to a closed enum to prevent hallucinations.
  • All string fields are stripped and must be non-empty after stripping.
"""

from __future__ import annotations

from enum import Enum
from typing import Annotated

from pydantic import BaseModel, Field, field_validator, model_validator


# ── Closed enumerations ───────────────────────────────────────────────────────

class AppType(str, Enum):
    """High-level domain category.  LLM must pick exactly one."""
    ecommerce      = "ecommerce"
    saas           = "saas"
    social         = "social"
    marketplace    = "marketplace"
    productivity   = "productivity"
    analytics      = "analytics"
    education      = "education"
    healthcare     = "healthcare"
    fintech        = "fintech"
    logistics      = "logistics"
    entertainment  = "entertainment"
    other          = "other"


# ── Re-usable annotation ──────────────────────────────────────────────────────

NonEmptyStr = Annotated[str, Field(min_length=1)]


# ── Main schema ───────────────────────────────────────────────────────────────

class IntentSchema(BaseModel):
    """
    Structured representation of WHAT the user wants to build.

    Produced by: pipeline/intent_extractor.py
    Consumed by: pipeline/system_designer.py
    """

    model_config = {"str_strip_whitespace": True}

    # ── Core identity ─────────────────────────────────────────────────────────
    app_name: NonEmptyStr = Field(
        ...,
        description="Short, human-readable application name (e.g. 'CraftShop').",
        examples=["CraftShop", "TalentLink", "MedBook"],
    )

    app_type: AppType = Field(
        ...,
        description="Domain category.  Must be one of the AppType enum values.",
    )

    description: NonEmptyStr = Field(
        ...,
        description="One-paragraph summary of the app's purpose and value proposition.",
    )

    # ── Functional inventory ──────────────────────────────────────────────────
    features: list[NonEmptyStr] = Field(
        default_factory=list,
        description=(
            "Distinct user-facing capabilities "
            "(e.g. 'Product listing', 'Cart checkout', 'Order tracking')."
        ),
        min_length=1,   # at least one feature must be identified
    )

    entities: list[NonEmptyStr] = Field(
        default_factory=list,
        description=(
            "Core data entities the app manages "
            "(e.g. 'User', 'Product', 'Order', 'Review')."
        ),
        min_length=1,
    )

    roles: list[NonEmptyStr] = Field(
        default_factory=list,
        description=(
            "User roles / actor types "
            "(e.g. 'buyer', 'seller', 'admin', 'guest')."
        ),
        # Note: min_length is enforced in model_validator after default injection
    )

    # ── Reasoning artifacts ───────────────────────────────────────────────────
    assumptions: list[NonEmptyStr] = Field(
        default_factory=list,
        description=(
            "Decisions made for underspecified requirements — "
            "each entry is one sentence documenting what was assumed and why."
        ),
    )

    ambiguities: list[NonEmptyStr] = Field(
        default_factory=list,
        description=(
            "Aspects of the prompt that are contradictory, unclear, or require "
            "clarification from the user before the app can be built reliably."
        ),
    )

    # ── Validators ────────────────────────────────────────────────────────────

    @field_validator("features", "entities", "roles", "assumptions", "ambiguities", mode="before")
    @classmethod
    def coerce_to_list(cls, v: object) -> list:
        """Accept a bare string as a single-element list; reject non-list non-str."""
        if v is None:
            return []
        if isinstance(v, str):
            return [v] if v.strip() else []
        if isinstance(v, list):
            return v
        raise ValueError(f"Expected list[str], got {type(v).__name__}")

    @field_validator("features", "entities", "roles", mode="after")
    @classmethod
    def deduplicate(cls, v: list[str]) -> list[str]:
        """Remove case-insensitive duplicates while preserving order."""
        seen: set[str] = set()
        out: list[str] = []
        for item in v:
            key = item.lower()
            if key not in seen:
                seen.add(key)
                out.append(item)
        return out

    @model_validator(mode="after")
    def roles_in_features_check(self) -> "IntentSchema":
        """Inject a default 'user' role when none were found; then enforce min_length=1."""
        if not self.roles:
            self.ambiguities.append(
                "No user roles were identified; defaulting to a single 'user' role. "
                "Please clarify who will use this application."
            )
            self.roles = ["user"]
        # Now enforce minimum — after potential injection
        if len(self.roles) < 1:
            raise ValueError("At least one role is required.")
        return self
