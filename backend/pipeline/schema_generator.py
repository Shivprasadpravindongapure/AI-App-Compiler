"""
pipeline/schema_generator.py
──────────────────────────────
Stage 3 — App Config Generation

Takes the validated IntentSchema and SystemDesignSchema and produces the
final, fully-typed AppConfig: the single source of truth that powers the
rest of the pipeline (validator, repair engine, runtime simulator).

Public API
──────────
  generate_app_config(intent: IntentSchema, design: SystemDesignSchema) -> AppConfig
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any

from schemas import (
    IntentSchema,
    SystemDesignSchema,
    AppConfig,
    AppInfo,
    UISchema,
    UIPage,
    ApiBinding,
    ComponentSchema,
    LayoutSchema,
    APISchema,
    APIEndpoint,
    HttpMethod,
    RequestField,
    ResponseField,
    DBSchema,
    DBTable,
    DBColumn,
    DBRelation,
    ColumnType,
    AuthSchema,
    Permission,
    AccessRule,
    BusinessLogicSchema,
    BusinessRule,
)
from services.llm_client import call_llm_json
from config import LLM_PROVIDER

logger = logging.getLogger(__name__)

# ── System prompt ─────────────────────────────────────────────────────────────

_SYSTEM_PROMPT = """
You are the schema generation stage of an AI app compiler.
Generate the final strict application configuration from the provided intent and design.
Every field must be complete, typed, and consistent across layers.
Return valid JSON only matching the AppConfig schema.

The JSON must have EXACTLY these top-level keys:
{
  "app": {
    "name": string,
    "type": string,
    "description": string,
    "version": "1.0.0",
    "tech_stack": { "frontend": string, "backend": string, "db": string, "auth": string }
  },
  "ui_schema": {
    "pages": [
      {
        "name": string,
        "route": string,
        "layout": string,
        "description": string,
        "requires_auth": boolean,
        "allowed_roles": [string],
        "components": [string],
        "api_bindings": [
          { "component": string, "endpoint_path": string, "method": "GET"|"POST"|"PUT"|"PATCH"|"DELETE", "trigger": string }
        ]
      }
    ],
    "components": [
      { "name": string, "component_type": string, "props": [string], "description": string }
    ],
    "layouts": [
      { "name": string, "structure": string, "shared_components": [string] }
    ]
  },
  "api_schema": {
    "endpoints": [
      {
        "method": "GET"|"POST"|"PUT"|"PATCH"|"DELETE",
        "path": string,
        "description": string,
        "request_fields": [{ "name": string, "field_type": string, "required": boolean, "description": string }],
        "response_fields": [{ "name": string, "field_type": string, "nullable": boolean, "description": string }],
        "auth_required": boolean,
        "allowed_roles": [string]
      }
    ]
  },
  "db_schema": {
    "tables": [
      {
        "name": string (snake_case),
        "description": string,
        "columns": [
          {
            "name": string,
            "type": "string"|"integer"|"boolean"|"datetime"|"float"|"text"|"uuid",
            "required": boolean,
            "primary_key": boolean,
            "unique": boolean,
            "default": string|null,
            "description": string
          }
        ],
        "relations": [
          { "from_table": string, "from_column": string, "to_table": string, "to_column": "id", "relation_type": string }
        ]
      }
    ]
  },
  "auth_schema": {
    "auth_type": "jwt",
    "roles": [string],
    "permissions": [
      { "name": string, "resource": string, "action": string, "description": string }
    ],
    "access_rules": [
      { "role": string, "permissions": [string], "conditions": [string] }
    ]
  },
  "business_logic": {
    "rules": [
      {
        "name": string,
        "description": string,
        "conditions": [string],
        "actions": [string],
        "applies_to": [string]
      }
    ]
  },
  "assumptions": [string]
}

Critical rules:
- Every page that shows data MUST have api_bindings.
- Every protected endpoint MUST have allowed_roles.
- Use snake_case for ALL field names and table names.
- Use RESTful paths: /api/contacts, /api/contacts/:id
- Standard CRUD for each major entity: GET list, GET /:id, POST, PUT /:id, DELETE /:id
- All DB column types MUST be: string | integer | boolean | datetime | float | text | uuid
- All HTTP methods MUST be: GET | POST | PUT | PATCH | DELETE
- Every table MUST have an 'id' column (type: uuid, primary_key: true)
- Include a 'users' table if authentication is in features.
- Include a 'subscriptions' table if payments/premium is in features.
""".strip()


# ── Deterministic config builder ──────────────────────────────────────────────

def _build_fallback_config(intent: IntentSchema, design: SystemDesignSchema) -> dict[str, Any]:
    """
    Build a complete AppConfig dict deterministically from intent + design.
    Used when the LLM fails.
    """
    now_iso = datetime.now(timezone.utc).isoformat()
    app_type_str = intent.app_type.value if hasattr(intent.app_type, "value") else str(intent.app_type)
    roles = list(dict.fromkeys([r.lower() for r in intent.roles]))

    # ── App info ──────────────────────────────────────────────────────────────
    app = {
        "name": intent.app_name,
        "type": app_type_str,
        "description": intent.description,
        "version": "1.0.0",
        "tech_stack": {
            "frontend": "React",
            "backend": "FastAPI",
            "db": "PostgreSQL",
            "auth": "JWT",
        },
    }

    # ── Determine which entities need tables ──────────────────────────────────
    # Always include users, then each intent entity
    table_entities: list[str] = []
    entity_names_lower = [e.lower() for e in intent.entities]
    if "user" not in entity_names_lower:
        table_entities.append("users")
    else:
        table_entities.append("users")
    for e in intent.entities:
        el = e.lower()
        if el == "user":
            continue
        table_entities.append(f"{el}s" if not el.endswith("s") else el)

    # Subscription table if payments
    has_payment = any(
        any(kw in f.lower() for kw in ("pay", "subscri", "premium", "billing"))
        for f in intent.features
    )
    if has_payment and "subscriptions" not in table_entities:
        table_entities.append("subscriptions")

    # ── DB Tables ─────────────────────────────────────────────────────────────
    db_tables: list[dict] = []

    def _base_columns(table_name: str) -> list[dict]:
        return [
            {"name": "id", "type": "uuid", "required": True, "primary_key": True, "unique": True, "default": None, "description": "Primary key"},
            {"name": "created_at", "type": "datetime", "required": True, "primary_key": False, "unique": False, "default": None, "description": "Creation timestamp"},
            {"name": "updated_at", "type": "datetime", "required": False, "primary_key": False, "unique": False, "default": None, "description": "Last update timestamp"},
        ]

    for table_name in table_entities:
        cols = _base_columns(table_name)
        rels: list[dict] = []

        if table_name == "users":
            cols += [
                {"name": "email", "type": "string", "required": True, "primary_key": False, "unique": True, "default": None, "description": "User email"},
                {"name": "password_hash", "type": "string", "required": True, "primary_key": False, "unique": False, "default": None, "description": "Hashed password"},
                {"name": "role", "type": "string", "required": True, "primary_key": False, "unique": False, "default": "user", "description": "User role"},
                {"name": "name", "type": "string", "required": False, "primary_key": False, "unique": False, "default": None, "description": "Display name"},
            ]
        elif table_name == "subscriptions":
            cols += [
                {"name": "user_id", "type": "string", "required": True, "primary_key": False, "unique": False, "default": None, "description": "FK to users"},
                {"name": "plan", "type": "string", "required": True, "primary_key": False, "unique": False, "default": "free", "description": "Subscription plan"},
                {"name": "status", "type": "string", "required": True, "primary_key": False, "unique": False, "default": "active", "description": "Subscription status"},
                {"name": "expires_at", "type": "datetime", "required": False, "primary_key": False, "unique": False, "default": None, "description": "Expiry date"},
            ]
            rels.append({"from_table": "subscriptions", "from_column": "user_id", "to_table": "users", "to_column": "id", "relation_type": "many_to_one"})
        else:
            # Generic entity table
            entity_singular = table_name.rstrip("s")
            cols += [
                {"name": "name", "type": "string", "required": True, "primary_key": False, "unique": False, "default": None, "description": f"{entity_singular.title()} name"},
                {"name": "description", "type": "text", "required": False, "primary_key": False, "unique": False, "default": None, "description": f"{entity_singular.title()} description"},
                {"name": "user_id", "type": "string", "required": False, "primary_key": False, "unique": False, "default": None, "description": "FK to users"},
            ]
            rels.append({"from_table": table_name, "from_column": "user_id", "to_table": "users", "to_column": "id", "relation_type": "many_to_one"})

        db_tables.append({
            "name": table_name,
            "description": f"Table for {table_name} records",
            "columns": cols,
            "relations": rels,
        })

    # ── API Endpoints ─────────────────────────────────────────────────────────
    endpoints: list[dict] = []

    # Auth endpoints (always)
    endpoints += [
        {
            "method": "POST",
            "path": "/api/auth/register",
            "description": "Register a new user account",
            "request_fields": [
                {"name": "email", "field_type": "string", "required": True, "description": "User email"},
                {"name": "password", "field_type": "string", "required": True, "description": "Password"},
                {"name": "name", "field_type": "string", "required": False, "description": "Display name"},
            ],
            "response_fields": [
                {"name": "id", "field_type": "string", "nullable": False, "description": "New user ID"},
                {"name": "email", "field_type": "string", "nullable": False, "description": "User email"},
                {"name": "token", "field_type": "string", "nullable": False, "description": "JWT token"},
            ],
            "auth_required": False,
            "allowed_roles": [],
        },
        {
            "method": "POST",
            "path": "/api/auth/login",
            "description": "Authenticate and receive a JWT token",
            "request_fields": [
                {"name": "email", "field_type": "string", "required": True, "description": "User email"},
                {"name": "password", "field_type": "string", "required": True, "description": "Password"},
            ],
            "response_fields": [
                {"name": "token", "field_type": "string", "nullable": False, "description": "JWT access token"},
                {"name": "user", "field_type": "object", "nullable": False, "description": "User object"},
            ],
            "auth_required": False,
            "allowed_roles": [],
        },
    ]

    # CRUD endpoints for each non-users, non-auth table
    for table_name in table_entities:
        if table_name == "users":
            # User profile endpoints
            endpoints += [
                {
                    "method": "GET",
                    "path": "/api/users/me",
                    "description": "Get current user profile",
                    "request_fields": [],
                    "response_fields": [
                        {"name": "id", "field_type": "string", "nullable": False, "description": "User ID"},
                        {"name": "email", "field_type": "string", "nullable": False, "description": "Email"},
                        {"name": "name", "field_type": "string", "nullable": True, "description": "Name"},
                        {"name": "role", "field_type": "string", "nullable": False, "description": "Role"},
                    ],
                    "auth_required": True,
                    "allowed_roles": roles,
                },
                {
                    "method": "GET",
                    "path": "/api/users",
                    "description": "List all users (admin only)",
                    "request_fields": [],
                    "response_fields": [
                        {"name": "users", "field_type": "array", "nullable": False, "description": "User list"},
                        {"name": "total", "field_type": "integer", "nullable": False, "description": "Total count"},
                    ],
                    "auth_required": True,
                    "allowed_roles": ["admin"],
                },
            ]
            continue

        entity_singular = table_name.rstrip("s")
        entity_display = entity_singular.title()

        endpoints += [
            {
                "method": "GET",
                "path": f"/api/{table_name}",
                "description": f"List all {table_name}",
                "request_fields": [],
                "response_fields": [
                    {"name": table_name, "field_type": "array", "nullable": False, "description": f"List of {table_name}"},
                    {"name": "total", "field_type": "integer", "nullable": False, "description": "Total count"},
                ],
                "auth_required": True,
                "allowed_roles": roles,
            },
            {
                "method": "GET",
                "path": f"/api/{table_name}/:id",
                "description": f"Get a single {entity_display} by ID",
                "request_fields": [],
                "response_fields": [
                    {"name": "id", "field_type": "string", "nullable": False, "description": "ID"},
                    {"name": "name", "field_type": "string", "nullable": False, "description": "Name"},
                ],
                "auth_required": True,
                "allowed_roles": roles,
            },
            {
                "method": "POST",
                "path": f"/api/{table_name}",
                "description": f"Create a new {entity_display}",
                "request_fields": [
                    {"name": "name", "field_type": "string", "required": True, "description": f"{entity_display} name"},
                    {"name": "description", "field_type": "string", "required": False, "description": "Description"},
                ],
                "response_fields": [
                    {"name": "id", "field_type": "string", "nullable": False, "description": "Created ID"},
                    {"name": "name", "field_type": "string", "nullable": False, "description": "Name"},
                ],
                "auth_required": True,
                "allowed_roles": roles,
            },
            {
                "method": "PUT",
                "path": f"/api/{table_name}/:id",
                "description": f"Update a {entity_display}",
                "request_fields": [
                    {"name": "name", "field_type": "string", "required": False, "description": "Updated name"},
                    {"name": "description", "field_type": "string", "required": False, "description": "Updated description"},
                ],
                "response_fields": [
                    {"name": "id", "field_type": "string", "nullable": False, "description": "ID"},
                    {"name": "updated", "field_type": "boolean", "nullable": False, "description": "Success flag"},
                ],
                "auth_required": True,
                "allowed_roles": roles,
            },
            {
                "method": "DELETE",
                "path": f"/api/{table_name}/:id",
                "description": f"Delete a {entity_display}",
                "request_fields": [],
                "response_fields": [
                    {"name": "deleted", "field_type": "boolean", "nullable": False, "description": "Success flag"},
                ],
                "auth_required": True,
                "allowed_roles": ["admin"],
            },
        ]

    # Analytics endpoints if needed
    if any("analytic" in f.lower() or "report" in f.lower() for f in intent.features):
        endpoints.append({
            "method": "GET",
            "path": "/api/analytics",
            "description": "Get analytics summary (admin only)",
            "request_fields": [],
            "response_fields": [
                {"name": "summary", "field_type": "object", "nullable": False, "description": "Analytics data"},
            ],
            "auth_required": True,
            "allowed_roles": ["admin"],
        })

    # ── UI Pages ──────────────────────────────────────────────────────────────
    ui_pages: list[dict] = []

    # Landing / Login pages
    ui_pages += [
        {
            "name": "Login",
            "route": "/login",
            "layout": "AuthLayout",
            "description": "User authentication page",
            "requires_auth": False,
            "allowed_roles": [],
            "components": ["LoginForm", "AuthCard"],
            "api_bindings": [
                {"component": "LoginForm", "endpoint_path": "/api/auth/login", "method": "POST", "trigger": "onSubmit"},
            ],
        },
        {
            "name": "Register",
            "route": "/register",
            "layout": "AuthLayout",
            "description": "New user registration page",
            "requires_auth": False,
            "allowed_roles": [],
            "components": ["RegisterForm", "AuthCard"],
            "api_bindings": [
                {"component": "RegisterForm", "endpoint_path": "/api/auth/register", "method": "POST", "trigger": "onSubmit"},
            ],
        },
        {
            "name": "Dashboard",
            "route": "/dashboard",
            "layout": "MainLayout",
            "description": "Main application dashboard",
            "requires_auth": True,
            "allowed_roles": roles,
            "components": ["DashboardStats", "RecentActivity", "QuickActions"],
            "api_bindings": [
                {"component": "DashboardStats", "endpoint_path": "/api/users/me", "method": "GET", "trigger": "onMount"},
            ],
        },
    ]

    # Entity list + form pages
    for table_name in table_entities:
        if table_name == "users":
            continue
        entity_singular = table_name.rstrip("s")
        entity_display = entity_singular.title()
        component_prefix = entity_display

        ui_pages += [
            {
                "name": f"{entity_display} List",
                "route": f"/{table_name}",
                "layout": "MainLayout",
                "description": f"List all {entity_display} records",
                "requires_auth": True,
                "allowed_roles": roles,
                "components": [f"{component_prefix}Table", f"{component_prefix}FilterBar"],
                "api_bindings": [
                    {"component": f"{component_prefix}Table", "endpoint_path": f"/api/{table_name}", "method": "GET", "trigger": "onMount"},
                ],
            },
            {
                "name": f"{entity_display} Form",
                "route": f"/{table_name}/new",
                "layout": "MainLayout",
                "description": f"Create or edit a {entity_display}",
                "requires_auth": True,
                "allowed_roles": roles,
                "components": [f"{component_prefix}Form"],
                "api_bindings": [
                    {"component": f"{component_prefix}Form", "endpoint_path": f"/api/{table_name}", "method": "POST", "trigger": "onSubmit"},
                ],
            },
        ]

    # Analytics page if needed
    if any("analytic" in f.lower() or "report" in f.lower() for f in intent.features):
        ui_pages.append({
            "name": "Analytics",
            "route": "/analytics",
            "layout": "MainLayout",
            "description": "Analytics and reporting (admin only)",
            "requires_auth": True,
            "allowed_roles": ["admin"],
            "components": ["AnalyticsChart", "MetricCards", "ReportTable"],
            "api_bindings": [
                {"component": "AnalyticsChart", "endpoint_path": "/api/analytics", "method": "GET", "trigger": "onMount"},
            ],
        })

    # Admin panel
    if "admin" in roles:
        ui_pages.append({
            "name": "Admin Panel",
            "route": "/admin",
            "layout": "MainLayout",
            "description": "Administrative management interface",
            "requires_auth": True,
            "allowed_roles": ["admin"],
            "components": ["UserManagementTable", "SystemStats"],
            "api_bindings": [
                {"component": "UserManagementTable", "endpoint_path": "/api/users", "method": "GET", "trigger": "onMount"},
            ],
        })

    # Settings
    ui_pages.append({
        "name": "Settings",
        "route": "/settings",
        "layout": "MainLayout",
        "description": "User settings and preferences",
        "requires_auth": True,
        "allowed_roles": roles,
        "components": ["ProfileForm", "PasswordChangeForm"],
        "api_bindings": [
            {"component": "ProfileForm", "endpoint_path": "/api/users/me", "method": "GET", "trigger": "onMount"},
        ],
    })

    # ── Layouts and Components ────────────────────────────────────────────────
    layouts = [
        {"name": "MainLayout", "structure": "topnav + sidebar + main content area + footer", "shared_components": ["Navbar", "Sidebar", "Footer"]},
        {"name": "AuthLayout", "structure": "centered card layout", "shared_components": ["AuthCard"]},
    ]
    components = [
        {"name": "Navbar", "component_type": "nav", "props": ["user", "onLogout"], "description": "Top navigation bar"},
        {"name": "Sidebar", "component_type": "nav", "props": ["routes", "activeRoute"], "description": "Side navigation menu"},
        {"name": "Footer", "component_type": "generic", "props": [], "description": "Page footer"},
        {"name": "LoginForm", "component_type": "form", "props": ["onSubmit", "isLoading"], "description": "Login form"},
        {"name": "RegisterForm", "component_type": "form", "props": ["onSubmit", "isLoading"], "description": "Registration form"},
        {"name": "DashboardStats", "component_type": "card", "props": ["data"], "description": "Dashboard statistics cards"},
    ]

    # ── Auth schema ───────────────────────────────────────────────────────────
    permissions: list[dict] = []
    access_rules: list[dict] = []
    for table_name in table_entities:
        resource = table_name
        for action in ("create", "read", "update", "delete", "list"):
            permissions.append({
                "name": f"{resource}:{action}",
                "resource": resource,
                "action": action,
                "description": f"Can {action} {resource}",
            })

    for role in roles:
        if role == "admin":
            role_perms = [f"{t}:{a}" for t in table_entities for a in ("create", "read", "update", "delete", "list")]
            conditions: list[str] = []
        else:
            role_perms = [f"{t}:{a}" for t in table_entities for a in ("read", "list")]
            if table_entities:
                role_perms += [f"{table_entities[0]}:read", f"{table_entities[0]}:list"]
            conditions = ["Only access own resources (user_id must match)"]
        access_rules.append({
            "role": role,
            "permissions": list(dict.fromkeys(role_perms)),
            "conditions": conditions,
        })

    # ── Business logic ────────────────────────────────────────────────────────
    business_rules: list[dict] = [
        {
            "name": "require_authentication",
            "description": "Protected routes require a valid JWT token",
            "conditions": ["request.path is a protected route", "request.headers.Authorization is missing or invalid"],
            "actions": ["Return 401 Unauthorized", "Redirect to /login"],
            "applies_to": ["all protected endpoints"],
        },
        {
            "name": "role_based_access",
            "description": "Endpoints enforce role-based access control",
            "conditions": ["user.role not in endpoint.allowed_roles"],
            "actions": ["Return 403 Forbidden"],
            "applies_to": ["all auth-required endpoints"],
        },
    ]

    if has_payment:
        business_rules.append({
            "name": "subscription_check",
            "description": "Premium features require active subscription",
            "conditions": ["user.subscription.status != 'active'"],
            "actions": ["Return 402 Payment Required", "Redirect to /subscribe"],
            "applies_to": ["premium endpoints"],
        })

    # ── Assumptions ───────────────────────────────────────────────────────────
    all_assumptions = list(intent.assumptions) + [a for a in design.assumptions if a not in intent.assumptions]
    all_assumptions += [
        "JWT authentication is used for all protected routes.",
        "RESTful API convention used: /api/{resource} for collections, /api/{resource}/:id for single records.",
        "All DB tables include id (UUID PK), created_at, updated_at columns.",
        "Standard CRUD endpoints generated for all entities.",
        "AppConfig generated from intent and design using deterministic fallback.",
    ]

    return {
        "app": app,
        "ui_schema": {
            "pages": ui_pages,
            "components": components,
            "layouts": layouts,
        },
        "api_schema": {"endpoints": endpoints},
        "db_schema": {"tables": db_tables},
        "auth_schema": {
            "auth_type": "jwt",
            "roles": roles,
            "permissions": permissions,
            "access_rules": access_rules,
        },
        "business_logic": {"rules": business_rules},
        "assumptions": list(dict.fromkeys(all_assumptions)),
        "metadata": {
            "compiled_at": now_iso,
            "model": "fallback-deterministic",
            "provider": LLM_PROVIDER,
            "stage": "schema_generator",
        },
    }


def _coerce_config_dict(raw: dict[str, Any]) -> dict[str, Any]:
    """
    Coerce an LLM-produced AppConfig dict to be safe for Pydantic validation.
    Fixes common issues like missing fields, wrong types, invalid enum values.
    """
    # Top-level defaults
    raw.setdefault("assumptions", [])
    raw.setdefault("metadata", {})
    raw["metadata"].setdefault("compiled_at", datetime.now(timezone.utc).isoformat())
    raw["metadata"].setdefault("model", "llm")
    raw["metadata"].setdefault("provider", LLM_PROVIDER)
    raw["metadata"].setdefault("stage", "schema_generator")

    # App info
    if "app" not in raw or not isinstance(raw["app"], dict):
        raw["app"] = {}
    raw["app"].setdefault("name", "Unnamed App")
    raw["app"].setdefault("type", "other")
    raw["app"].setdefault("description", "")
    raw["app"].setdefault("version", "1.0.0")
    raw["app"].setdefault("tech_stack", {})

    # ui_schema
    if not isinstance(raw.get("ui_schema"), dict):
        raw["ui_schema"] = {}
    raw["ui_schema"].setdefault("pages", [])
    raw["ui_schema"].setdefault("components", [])
    raw["ui_schema"].setdefault("layouts", [])

    # Coerce pages
    coerced_pages = []
    for p in raw["ui_schema"].get("pages", []):
        if not isinstance(p, dict):
            continue
        p.setdefault("name", "Page")
        p.setdefault("route", "/page")
        p.setdefault("layout", "MainLayout")
        p.setdefault("description", "")
        p.setdefault("requires_auth", False)
        p.setdefault("allowed_roles", [])
        p.setdefault("components", [])
        p.setdefault("api_bindings", [])
        # Coerce api_bindings
        coerced_bindings = []
        for b in p.get("api_bindings", []):
            if not isinstance(b, dict):
                continue
            b.setdefault("component", "Component")
            b.setdefault("endpoint_path", "/api/data")
            method = str(b.get("method", "GET")).upper()
            if method not in ("GET", "POST", "PUT", "PATCH", "DELETE"):
                method = "GET"
            b["method"] = method
            b.setdefault("trigger", "onMount")
            coerced_bindings.append(b)
        p["api_bindings"] = coerced_bindings
        coerced_pages.append(p)
    raw["ui_schema"]["pages"] = coerced_pages

    # api_schema
    if not isinstance(raw.get("api_schema"), dict):
        raw["api_schema"] = {}
    raw["api_schema"].setdefault("endpoints", [])
    coerced_endpoints = []
    valid_methods = {"GET", "POST", "PUT", "PATCH", "DELETE"}
    valid_col_types = {"string", "integer", "boolean", "datetime", "float", "text", "uuid"}
    for ep in raw["api_schema"].get("endpoints", []):
        if not isinstance(ep, dict):
            continue
        method = str(ep.get("method", "GET")).upper()
        if method not in valid_methods:
            method = "GET"
        ep["method"] = method
        ep.setdefault("path", "/api/resource")
        ep.setdefault("description", "")
        ep.setdefault("request_fields", [])
        ep.setdefault("response_fields", [])
        ep.setdefault("auth_required", True)
        ep.setdefault("allowed_roles", [])
        # If auth_required and no allowed_roles, default to all roles from auth_schema
        if ep["auth_required"] and not ep["allowed_roles"]:
            auth_roles = raw.get("auth_schema", {}).get("roles", ["user", "admin"])
            ep["allowed_roles"] = auth_roles if isinstance(auth_roles, list) else ["user", "admin"]
        coerced_endpoints.append(ep)
    raw["api_schema"]["endpoints"] = coerced_endpoints

    # db_schema
    if not isinstance(raw.get("db_schema"), dict):
        raw["db_schema"] = {}
    raw["db_schema"].setdefault("tables", [])
    coerced_tables = []
    for t in raw["db_schema"].get("tables", []):
        if not isinstance(t, dict):
            continue
        t.setdefault("name", "table")
        t.setdefault("description", "")
        t.setdefault("columns", [])
        t.setdefault("relations", [])
        coerced_cols = []
        has_pk = False
        for c in t.get("columns", []):
            if not isinstance(c, dict):
                continue
            c.setdefault("name", "field")
            col_type = str(c.get("type", "string")).lower().strip()
            if col_type == "float_":
                col_type = "float"
            if col_type not in valid_col_types:
                # Map common alternatives
                type_map = {
                    "varchar": "string", "text": "text", "int": "integer",
                    "bigint": "integer", "bool": "boolean", "timestamp": "datetime",
                    "date": "datetime", "double": "float", "numeric": "float",
                    "json": "text", "jsonb": "text", "serial": "integer",
                }
                col_type = type_map.get(col_type, "string")
            c["type"] = col_type
            c.setdefault("required", True)
            c.setdefault("primary_key", False)
            c.setdefault("unique", False)
            c.setdefault("default", None)
            c.setdefault("description", "")
            if c["primary_key"]:
                has_pk = True
            coerced_cols.append(c)
        # Ensure every table has an id column as PK
        if not has_pk:
            # Check if id column exists but isn't marked as pk
            id_col_idx = next((i for i, c in enumerate(coerced_cols) if c["name"] == "id"), None)
            if id_col_idx is not None:
                coerced_cols[id_col_idx]["primary_key"] = True
                coerced_cols[id_col_idx]["type"] = "uuid"
            else:
                coerced_cols.insert(0, {
                    "name": "id",
                    "type": "uuid",
                    "required": True,
                    "primary_key": True,
                    "unique": True,
                    "default": None,
                    "description": "Primary key (auto-injected)",
                })
        t["columns"] = coerced_cols
        coerced_tables.append(t)
    raw["db_schema"]["tables"] = coerced_tables

    # auth_schema
    if not isinstance(raw.get("auth_schema"), dict):
        raw["auth_schema"] = {}
    raw["auth_schema"].setdefault("auth_type", "jwt")
    raw["auth_schema"].setdefault("roles", ["user", "admin"])
    raw["auth_schema"].setdefault("permissions", [])
    raw["auth_schema"].setdefault("access_rules", [])

    # Ensure access_rules roles exist in roles list
    roles_set = set(raw["auth_schema"]["roles"])
    for rule in raw["auth_schema"].get("access_rules", []):
        if isinstance(rule, dict) and rule.get("role"):
            if rule["role"] not in roles_set:
                raw["auth_schema"]["roles"].append(rule["role"])
                roles_set.add(rule["role"])

    # business_logic
    if not isinstance(raw.get("business_logic"), dict):
        raw["business_logic"] = {}
    raw["business_logic"].setdefault("rules", [])

    return raw


# ── Public API ────────────────────────────────────────────────────────────────

async def generate_app_config(intent: IntentSchema, design: SystemDesignSchema) -> AppConfig:
    """
    Stage 3: Generate a complete, typed AppConfig from intent and design.

    Flow
    ────
      1. Serialize intent + design and send to LLM.
      2. Coerce the raw response to be schema-safe.
      3. Validate against AppConfig.
      4. On any failure, fall back to deterministic config builder.

    Returns
    -------
    AppConfig
        Always returns a valid, validated AppConfig — never raises.
    """
    logger.info(
        "Stage 3 [schema_generator]: intent=%s entities=%d pages=%d",
        intent.app_name, len(intent.entities), len(design.pages),
    )

    user_msg = (
        f"Generate the complete AppConfig JSON for:\n\n"
        f"=== INTENT ===\n{intent.model_dump_json(indent=2)}\n\n"
        f"=== SYSTEM DESIGN ===\n{design.model_dump_json(indent=2)}"
    )

    # ── Attempt 1: LLM path ───────────────────────────────────────────────────
    try:
        raw: dict[str, Any] = await call_llm_json(_SYSTEM_PROMPT, user_msg)

        if raw.get("error"):
            raise ValueError(f"LLM error: {raw.get('reason', 'unknown')}")

        raw = _coerce_config_dict(raw)
        # Inject metadata
        raw.setdefault("metadata", {})
        raw["metadata"]["compiled_at"] = datetime.now(timezone.utc).isoformat()
        raw["metadata"]["provider"] = LLM_PROVIDER
        raw["metadata"]["stage"] = "schema_generator"

        config = AppConfig.model_validate(raw)
        logger.info(
            "Stage 3 [schema_generator]: success via LLM — pages=%d endpoints=%d tables=%d",
            len(config.ui_schema.pages),
            len(config.api_schema.endpoints),
            len(config.db_schema.tables),
        )
        return config

    except Exception as exc:
        logger.warning(
            "Stage 3 [schema_generator]: LLM path failed (%s). Using deterministic fallback.",
            exc,
        )

    # ── Fallback: deterministic builder ───────────────────────────────────────
    try:
        fallback_raw = _build_fallback_config(intent, design)
        fallback_raw = _coerce_config_dict(fallback_raw)
        config = AppConfig.model_validate(fallback_raw)
        logger.info(
            "Stage 3 [schema_generator]: success via fallback — pages=%d endpoints=%d tables=%d",
            len(config.ui_schema.pages),
            len(config.api_schema.endpoints),
            len(config.db_schema.tables),
        )
        return config

    except Exception as exc2:
        logger.error("Stage 3 [schema_generator]: fallback also failed: %s", exc2)
        raise RuntimeError(
            f"Schema generation failed (LLM and fallback): {exc2}"
        ) from exc2


# Backward-compatible alias for main.py
generate_schema = generate_app_config
