"""
schemas/response_schema.py
───────────────────────────
HTTP-level request/response models for FastAPI endpoints,
plus the three pipeline-result envelopes:
  • ValidationResponse  – output of the validator
  • RepairResponse      – output of the repair engine
  • RuntimeSimulation   – output of the runtime simulator
"""

from __future__ import annotations

from typing import Any, Optional

from pydantic import BaseModel, Field, field_validator


def _coerce_list(v: object) -> list:
    if v is None:
        return []
    return v if isinstance(v, list) else []


# ═══════════════════════════════════════════════════════════════════════════════
#  HTTP request / response
# ═══════════════════════════════════════════════════════════════════════════════

class CompileRequest(BaseModel):
    """Body of POST /api/compile."""

    prompt: str = Field(
        ...,
        min_length=5,
        description="Natural language description of the application to compile.",
        examples=[
            "Build an e-commerce platform for handmade crafts with buyer, seller, and admin roles.",
            "Create a SaaS project management tool like Jira.",
        ],
    )


class CompileResponse(BaseModel):
    """
    Response envelope for POST /api/compile.

    All optional fields default to None / [] so the frontend never has to
    guard against missing keys on a partial pipeline run.
    """

    success: bool = Field(..., description="True if the full pipeline completed without fatal errors.")

    # Per-stage outputs (serialized dicts for JSON transport)
    intent: Optional[dict[str, Any]] = Field(default=None, description="Stage 1 output.")
    system_design: Optional[dict[str, Any]] = Field(default=None, description="Stage 2 output.")
    app_config: Optional[dict[str, Any]] = Field(default=None, description="Stage 3–4 merged config.")

    # Validation & repair
    validation_errors: list[str] = Field(default_factory=list)
    validation_warnings: list[str] = Field(default_factory=list)
    repair_logs: list[str] = Field(default_factory=list)

    # Simulation
    runtime_preview: Optional[dict[str, Any]] = Field(default=None)

    # Metrics for this run
    metrics: dict[str, Any] = Field(default_factory=dict)

    # Top-level error if the whole pipeline crashed
    error: Optional[str] = Field(default=None)

    @field_validator(
        "validation_errors", "validation_warnings", "repair_logs", mode="before"
    )
    @classmethod
    def coerce(cls, v: object) -> list:
        return _coerce_list(v)


class MetricsResponse(BaseModel):
    """Response for GET /api/metrics."""

    total_compilations: int
    success_count: int
    failure_count: int
    average_latency_ms: float
    average_retries: float
    total_repairs: int
    failure_types: dict[str, int] = Field(default_factory=dict)
    recent: list[dict[str, Any]] = Field(default_factory=list)


# ═══════════════════════════════════════════════════════════════════════════════
#  Validation Response  (Stage 5 output envelope)
# ═══════════════════════════════════════════════════════════════════════════════

class ValidationResponse(BaseModel):
    """
    Structured output of pipeline/validator.py.

    Distinguishes hard errors (block progress) from warnings (document but continue).
    """

    valid: bool = Field(
        ...,
        description="True only when errors list is empty and all validation rules pass.",
    )
    errors: list[str] = Field(
        default_factory=list,
        description=(
            "Fatal validation failures, each prefixed with the rule code "
            "e.g. '[V1] API endpoint …'."
        ),
    )
    warnings: list[str] = Field(
        default_factory=list,
        description=(
            "Non-fatal issues that were noted but did not block compilation "
            "(e.g. low API coverage, missing descriptions)."
        ),
    )

    @field_validator("errors", "warnings", mode="before")
    @classmethod
    def coerce(cls, v: object) -> list:
        return _coerce_list(v)

    @property
    def has_warnings(self) -> bool:
        return len(self.warnings) > 0

    @property
    def error_count(self) -> int:
        return len(self.errors)

    @property
    def is_valid(self) -> bool:
        """Backward-compatible alias for .valid (used by main.py)."""
        return self.valid


# ═══════════════════════════════════════════════════════════════════════════════
#  Repair Response  (Stage 6 output envelope)
# ═══════════════════════════════════════════════════════════════════════════════

class RepairResponse(BaseModel):
    """
    Structured output of pipeline/repair_engine.py.

    `repaired` is True only when repair_engine produced a config that passed
    validation. If all attempts were exhausted without success, `repaired` is
    False and `repaired_config` is the best attempt (may still have errors).
    """

    repaired: bool = Field(
        ...,
        description="True if the repaired config passes all validation rules.",
    )
    repair_logs: list[str] = Field(
        default_factory=list,
        description="One log entry per repair attempt describing what was fixed.",
    )
    repaired_config: Optional[dict[str, Any]] = Field(
        default=None,
        description=(
            "The best available config after repair. "
            "May still be invalid if all attempts failed."
        ),
    )
    attempts_used: int = Field(
        default=0,
        description="How many repair attempts were consumed.",
    )
    remaining_errors: list[str] = Field(
        default_factory=list,
        description="Validation errors still present after the final repair attempt.",
    )

    @field_validator("repair_logs", "remaining_errors", mode="before")
    @classmethod
    def coerce(cls, v: object) -> list:
        return _coerce_list(v)


# ═══════════════════════════════════════════════════════════════════════════════
#  Runtime Simulation  (Stage 7 output envelope)
# ═══════════════════════════════════════════════════════════════════════════════

class SimulatedPage(BaseModel):
    """One generated page in the runtime preview."""

    name: str = Field(default="")
    route: str = Field(default="")
    description: str = Field(default="")
    components: list[str] = Field(default_factory=list)
    requires_auth: bool = False
    allowed_roles: list[str] = Field(default_factory=list)

    @field_validator("components", "allowed_roles", mode="before")
    @classmethod
    def coerce(cls, v: object) -> list:
        return _coerce_list(v)


class SimulatedAPI(BaseModel):
    """One generated API entry in the runtime preview."""

    method: str = Field(default="")
    path: str = Field(default="")
    description: str = Field(default="")
    auth_required: bool = False
    allowed_roles: list[str] = Field(default_factory=list)

    @field_validator("allowed_roles", mode="before")
    @classmethod
    def coerce(cls, v: object) -> list:
        return _coerce_list(v)


class SimulatedTable(BaseModel):
    """One generated DB table in the runtime preview."""

    name: str = Field(default="")
    description: str = Field(default="")
    column_count: int = Field(default=0)
    columns: list[dict[str, Any]] = Field(default_factory=list)

    @field_validator("columns", mode="before")
    @classmethod
    def coerce(cls, v: object) -> list:
        return v if isinstance(v, list) else []


class SimulatedRole(BaseModel):
    """One generated role in the runtime preview."""

    name: str = Field(default="")
    permissions: list[str] = Field(default_factory=list)

    @field_validator("permissions", mode="before")
    @classmethod
    def coerce(cls, v: object) -> list:
        return _coerce_list(v)


class RuntimeSimulation(BaseModel):
    """
    Structured output of pipeline/runtime_simulator.py.

    Provides a proof-of-concept that the AppConfig can drive a real application.
    """

    status: str = Field(
        ...,
        description="'success' | 'partial' | 'failure'.",
    )
    generated_pages: list[SimulatedPage] = Field(
        default_factory=list,
        description="All rendered pages with their components.",
    )
    generated_apis: list[SimulatedAPI] = Field(
        default_factory=list,
        description="All API endpoints in the route table.",
    )
    generated_tables: list[SimulatedTable] = Field(
        default_factory=list,
        description="All database tables with column summaries.",
    )
    generated_roles: list[SimulatedRole] = Field(
        default_factory=list,
        description="All roles with their permission sets.",
    )
    sql_preview: list[str] = Field(
        default_factory=list,
        description="SQLite CREATE TABLE statements for every DB table.",
    )
    preview: dict[str, Any] = Field(
        default_factory=dict,
        description=(
            "High-level summary: app_name, category, coverage stats, "
            "business_rules, count of pages/APIs/tables/roles."
        ),
    )

    @field_validator(
        "generated_pages", "generated_apis",
        "generated_tables", "generated_roles",
        mode="before",
    )
    @classmethod
    def coerce(cls, v: object) -> list:
        return v if isinstance(v, list) else []
