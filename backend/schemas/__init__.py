"""
schemas/__init__.py
────────────────────
Re-exports all public schema types so pipeline modules can import with:

    from schemas import IntentSchema, AppConfig, ValidationResponse, ...

instead of navigating individual files.
"""

# ── Intent (Stage 1) ──────────────────────────────────────────────────────────
from schemas.intent_schema import (
    IntentSchema,
    AppType,
)

# ── System Design (Stage 2) ───────────────────────────────────────────────────
from schemas.design_schema import (
    SystemDesignSchema,
    PageSchema,
    PageType,
    EntitySchema,
    EntityAttribute,
    FlowSchema,
    FlowStep,
    RoleSchema,
)

# ── App Config (Stage 3) ──────────────────────────────────────────────────────
from schemas.app_config_schema import (
    AppConfig,
    AppInfo,
    # UI
    UISchema,
    UIPage,
    ComponentSchema,
    LayoutSchema,
    ApiBinding,
    # API
    APISchema,
    APIEndpoint,
    HttpMethod,
    RequestField,
    ResponseField,
    # DB
    DBSchema,
    DBTable,
    DBColumn,
    DBRelation,
    ColumnType,
    # Auth
    AuthSchema,
    Permission,
    AccessRule,
    # Business Logic
    BusinessLogicSchema,
    BusinessRule,
)

# ── HTTP / pipeline response envelopes ────────────────────────────────────────
from schemas.response_schema import (
    CompileRequest,
    CompileResponse,
    MetricsResponse,
    ValidationResponse,
    RepairResponse,
    RuntimeSimulation,
    SimulatedPage,
    SimulatedAPI,
    SimulatedTable,
    SimulatedRole,
)

__all__ = [
    # Intent
    "IntentSchema", "AppType",
    # Design
    "SystemDesignSchema", "PageSchema", "PageType",
    "EntitySchema", "EntityAttribute",
    "FlowSchema", "FlowStep", "RoleSchema",
    # Config
    "AppConfig", "AppInfo",
    "UISchema", "UIPage", "ComponentSchema", "LayoutSchema", "ApiBinding",
    "APISchema", "APIEndpoint", "HttpMethod", "RequestField", "ResponseField",
    "DBSchema", "DBTable", "DBColumn", "DBRelation", "ColumnType",
    "AuthSchema", "Permission", "AccessRule",
    "BusinessLogicSchema", "BusinessRule",
    # Response envelopes
    "CompileRequest", "CompileResponse", "MetricsResponse",
    "ValidationResponse", "RepairResponse",
    "RuntimeSimulation", "SimulatedPage", "SimulatedAPI",
    "SimulatedTable", "SimulatedRole",
]
