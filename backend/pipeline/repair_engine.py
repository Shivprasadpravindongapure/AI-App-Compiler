"""
pipeline/repair_engine.py
──────────────────────────
Stage 6 — Targeted Config Repair

Repairs ONLY the broken parts identified by the validator.  Does not
regenerate the entire config.  Operates on the serialised dict
representation and re-validates after each repair pass.

Supported repairs
─────────────────
  V5  — no primary key → add 'id' uuid column
  V6  — endpoint references missing role → add role to auth_schema
  V7  — page references missing role → add role to auth_schema
  V8  — page api_binding to missing endpoint → add stub GET endpoint
  V10 — relation references missing table → log only (unsafe to auto-create)
  V11 — duplicate endpoint → remove duplicate
  V12 — duplicate table → remove duplicate
  V13 — duplicate route → rename route by appending _2
  V14 — premium without subscriptions → add subscriptions table
  V15 — analytics without endpoint/page → add GET /api/analytics endpoint
  V16 — login without users table → add users table
  V17 — contacts without table/endpoint → add contacts table + endpoints
  V18 — auth-required page, no roles → add 'user' role
  V19 — auth-required endpoint, no roles → add 'user' role

Public API
──────────
  repair_config(config: AppConfig, validation_result: ValidationResponse) -> RepairResponse
"""

from __future__ import annotations

import logging
import re
from copy import deepcopy
from typing import Any

from schemas import AppConfig, ValidationResponse, RepairResponse
from pipeline.validator import validate_config

logger = logging.getLogger(__name__)

# ── Standard column templates ─────────────────────────────────────────────────

def _id_col() -> dict[str, Any]:
    return {"name": "id", "type": "uuid", "required": True, "primary_key": True,
            "unique": True, "default": None, "description": "Primary key"}

def _users_table() -> dict[str, Any]:
    return {
        "name": "users",
        "description": "Application user accounts (auto-repaired by repair_engine)",
        "columns": [
            _id_col(),
            {"name": "email",         "type": "string",   "required": True,  "primary_key": False, "unique": True,  "default": None,   "description": "User email"},
            {"name": "password_hash", "type": "string",   "required": True,  "primary_key": False, "unique": False, "default": None,   "description": "Password hash"},
            {"name": "role",          "type": "string",   "required": True,  "primary_key": False, "unique": False, "default": "user", "description": "User role"},
            {"name": "created_at",    "type": "datetime", "required": True,  "primary_key": False, "unique": False, "default": None,   "description": "Account created"},
        ],
        "relations": [],
    }

def _subscriptions_table() -> dict[str, Any]:
    return {
        "name": "subscriptions",
        "description": "User subscriptions (auto-repaired by repair_engine)",
        "columns": [
            _id_col(),
            {"name": "user_id",    "type": "string",   "required": True,  "primary_key": False, "unique": False, "default": None,     "description": "FK → users.id"},
            {"name": "plan",       "type": "string",   "required": True,  "primary_key": False, "unique": False, "default": "free",   "description": "Plan name"},
            {"name": "status",     "type": "string",   "required": True,  "primary_key": False, "unique": False, "default": "active", "description": "active | cancelled"},
            {"name": "created_at", "type": "datetime", "required": True,  "primary_key": False, "unique": False, "default": None,     "description": "Created at"},
        ],
        "relations": [
            {"from_table": "subscriptions", "from_column": "user_id",
             "to_table": "users", "to_column": "id", "relation_type": "many_to_one"},
        ],
    }

def _contacts_table() -> dict[str, Any]:
    return {
        "name": "contacts",
        "description": "Contact records (auto-repaired by repair_engine)",
        "columns": [
            _id_col(),
            {"name": "name",       "type": "string",   "required": True,  "primary_key": False, "unique": False, "default": None, "description": "Contact name"},
            {"name": "email",      "type": "string",   "required": False, "primary_key": False, "unique": False, "default": None, "description": "Contact email"},
            {"name": "phone",      "type": "string",   "required": False, "primary_key": False, "unique": False, "default": None, "description": "Phone number"},
            {"name": "user_id",    "type": "string",   "required": False, "primary_key": False, "unique": False, "default": None, "description": "FK → users.id"},
            {"name": "created_at", "type": "datetime", "required": True,  "primary_key": False, "unique": False, "default": None, "description": "Created at"},
        ],
        "relations": [
            {"from_table": "contacts", "from_column": "user_id",
             "to_table": "users", "to_column": "id", "relation_type": "many_to_one"},
        ],
    }

def _analytics_endpoint(roles: list[str]) -> dict[str, Any]:
    admin_roles = [r for r in roles if "admin" in r.lower()] or ["admin"]
    return {
        "method": "GET",
        "path": "/api/analytics",
        "description": "Analytics summary — admin only (auto-repaired)",
        "request_fields": [],
        "response_fields": [
            {"name": "summary",  "field_type": "object",  "nullable": False, "description": "Aggregated metrics"},
            {"name": "period",   "field_type": "string",  "nullable": False, "description": "Time period"},
        ],
        "auth_required": True,
        "allowed_roles": admin_roles,
    }

def _contacts_endpoints(roles: list[str]) -> list[dict[str, Any]]:
    return [
        {
            "method": "GET",
            "path": "/api/contacts",
            "description": "List all contacts (auto-repaired)",
            "request_fields": [],
            "response_fields": [
                {"name": "contacts", "field_type": "array",   "nullable": False, "description": "Contact list"},
                {"name": "total",    "field_type": "integer", "nullable": False, "description": "Total count"},
            ],
            "auth_required": True,
            "allowed_roles": roles,
        },
        {
            "method": "POST",
            "path": "/api/contacts",
            "description": "Create a contact (auto-repaired)",
            "request_fields": [
                {"name": "name",  "field_type": "string", "required": True,  "description": "Contact name"},
                {"name": "email", "field_type": "string", "required": False, "description": "Email"},
            ],
            "response_fields": [
                {"name": "id",   "field_type": "string", "nullable": False, "description": "New contact ID"},
                {"name": "name", "field_type": "string", "nullable": False, "description": "Name"},
            ],
            "auth_required": True,
            "allowed_roles": roles,
        },
    ]


# ── Error code parser ─────────────────────────────────────────────────────────

_CODE_RE = re.compile(r"\[([A-Z]\d+)\]")

def _parse_code(error_str: str) -> str:
    """Extract rule code from an error string like '[V5] db | ...'."""
    m = _CODE_RE.search(error_str)
    return m.group(1) if m else ""


# ── Repair engine ─────────────────────────────────────────────────────────────

async def repair_config(
    config: AppConfig,
    validation_result: ValidationResponse,
) -> RepairResponse:
    """
    Stage 6: Attempt to repair each validation error identified by the validator.

    The function loops up to len(errors) times (one repair per error), then
    does a final re-validation to check if the config is now valid.

    Returns
    -------
    RepairResponse
        repaired=True if the final validation passes.
        Always returns — never raises.
    """
    repair_logs: list[str] = []
    attempts_used: int = 0

    try:
        # Work on a mutable dict copy
        data: dict[str, Any] = config.model_dump(mode="python")
        data = _serialize_enums(data)
    except Exception as exc:
        logger.error("repair_engine: failed to dump config: %s", exc)
        return RepairResponse(
            repaired=False,
            repair_logs=[f"Failed to serialise config: {exc}"],
            repaired_config=None,
            attempts_used=0,
            remaining_errors=validation_result.errors,
        )

    errors_to_fix = list(validation_result.errors)

    for error_str in errors_to_fix:
        code = _parse_code(error_str)
        if not code:
            repair_logs.append(f"Cannot auto-repair (no error code): {error_str[:120]}")
            continue

        attempts_used += 1

        try:
            if code == "V5":
                data, log = _repair_v5(data, error_str)
                repair_logs.append(log)

            elif code == "V6":
                data, log = _repair_v6(data, error_str)
                repair_logs.append(log)

            elif code == "V7":
                data, log = _repair_v7(data, error_str)
                repair_logs.append(log)

            elif code == "V8":
                data, log = _repair_v8(data, error_str)
                repair_logs.append(log)

            elif code == "V10":
                repair_logs.append(
                    f"Cannot auto-repair V10 (missing relation target table): {error_str[:120]}"
                )

            elif code == "V11":
                data, log = _repair_v11(data, error_str)
                repair_logs.append(log)

            elif code == "V12":
                data, log = _repair_v12(data, error_str)
                repair_logs.append(log)

            elif code == "V13":
                data, log = _repair_v13(data, error_str)
                repair_logs.append(log)

            elif code == "V14":
                data, log = _repair_v14(data)
                repair_logs.append(log)

            elif code == "V15":
                data, log = _repair_v15(data)
                repair_logs.append(log)

            elif code == "V16":
                data, log = _repair_v16(data)
                repair_logs.append(log)

            elif code == "V17":
                data, log = _repair_v17(data, error_str)
                repair_logs.append(log)

            elif code in ("V18", "V19"):
                data, log = _repair_v18_v19(data, error_str, code)
                repair_logs.append(log)

            else:
                repair_logs.append(f"Cannot auto-repair [{code}]: {error_str[:120]}")

        except Exception as exc:
            repair_logs.append(f"Repair [{code}] raised unexpected error: {exc}")
            logger.warning("repair_engine: repair %s raised: %s", code, exc)

    # ── Final re-validation ───────────────────────────────────────────────────
    try:
        repaired_config_obj = AppConfig.model_validate(data)
        final_validation = validate_config(repaired_config_obj)
        is_repaired = final_validation.valid
        remaining = final_validation.errors
    except Exception as exc:
        logger.error("repair_engine: re-validation failed after repairs: %s", exc)
        repair_logs.append(f"Re-validation failed: {exc}")
        is_repaired = False
        remaining = [f"Re-validation exception: {exc}"]
        repaired_config_obj = None  # type: ignore

    repaired_dict = (
        repaired_config_obj.model_dump(mode="python")
        if repaired_config_obj is not None else data
    )

    logger.info(
        "Stage 6 [repair_engine]: repaired=%s attempts=%d remaining_errors=%d",
        is_repaired, attempts_used, len(remaining),
    )

    return RepairResponse(
        repaired=is_repaired,
        repair_logs=repair_logs,
        repaired_config=_serialize_enums(repaired_dict),
        attempts_used=attempts_used,
        remaining_errors=remaining,
    )


# ── Individual repair functions ───────────────────────────────────────────────

def _serialize_enums(data: Any) -> Any:
    if isinstance(data, dict):
        return {k: _serialize_enums(v) for k, v in data.items()}
    if isinstance(data, list):
        return [_serialize_enums(item) for item in data]
    if hasattr(data, "value"):
        return data.value
    return data


def _repair_v5(data: dict, error_str: str) -> tuple[dict, str]:
    """V5: Table has no primary key — add 'id' uuid PK column."""
    # Extract table name from error string
    match = re.search(r"Table '([^']+)'", error_str)
    tname = match.group(1) if match else None

    tables = data.get("db_schema", {}).get("tables", [])
    for table in tables:
        if tname and table.get("name") != tname:
            continue
        cols: list[dict] = table.get("columns", [])
        pk_cols = [c for c in cols if c.get("primary_key")]
        if not pk_cols:
            # Check if 'id' column exists without pk flag
            id_col = next((c for c in cols if c.get("name") == "id"), None)
            if id_col:
                id_col["primary_key"] = True
                id_col["type"] = "uuid"
                return data, f"V5 repaired: Promoted existing 'id' column to PK in '{table['name']}'"
            else:
                cols.insert(0, _id_col())
                table["columns"] = cols
                return data, f"V5 repaired: Added 'id' UUID PK column to table '{table['name']}'"
        elif len(pk_cols) > 1:
            # Demote all but the first PK
            for extra_pk in pk_cols[1:]:
                extra_pk["primary_key"] = False
            return data, f"V5 repaired: Demoted extra PK columns in table '{table['name']}'"
    return data, f"V5 repair: Could not locate table from error: {error_str[:80]}"


def _repair_v6(data: dict, error_str: str) -> tuple[dict, str]:
    """V6: Endpoint references unknown role → add role to auth_schema.roles."""
    match = re.search(r"unknown role '([^']+)'", error_str)
    if not match:
        return data, f"V6 repair: Could not extract role from error: {error_str[:80]}"
    role = match.group(1)
    roles: list[str] = data.get("auth_schema", {}).get("roles", [])
    if role not in roles:
        roles.append(role)
        data["auth_schema"]["roles"] = roles
        return data, f"V6 repaired: Added missing role '{role}' to auth_schema.roles"
    return data, f"V6 skip: Role '{role}' already exists in auth_schema.roles"


def _repair_v7(data: dict, error_str: str) -> tuple[dict, str]:
    """V7: Page references unknown role → add role to auth_schema.roles."""
    match = re.search(r"unknown role '([^']+)'", error_str)
    if not match:
        return data, f"V7 repair: Could not extract role from error: {error_str[:80]}"
    role = match.group(1)
    roles: list[str] = data.get("auth_schema", {}).get("roles", [])
    if role not in roles:
        roles.append(role)
        data["auth_schema"]["roles"] = roles
        return data, f"V7 repaired: Added missing role '{role}' to auth_schema.roles"
    return data, f"V7 skip: Role '{role}' already in auth_schema.roles"


def _repair_v8(data: dict, error_str: str) -> tuple[dict, str]:
    """V8: Page api_binding references missing endpoint → add stub GET endpoint."""
    match = re.search(r"non-existent endpoint '([^']+)'", error_str)
    if not match:
        return data, f"V8 repair: Could not extract path from error: {error_str[:80]}"
    missing_path = match.group(1)

    # Check if endpoint already exists (another repair may have added it)
    endpoints: list[dict] = data.get("api_schema", {}).get("endpoints", [])
    existing_paths = {ep.get("path") for ep in endpoints}
    if missing_path in existing_paths:
        return data, f"V8 skip: Endpoint '{missing_path}' already exists"

    # Get a safe role list
    roles: list[str] = data.get("auth_schema", {}).get("roles", ["user"])
    stub_ep = {
        "method": "GET",
        "path": missing_path,
        "description": f"Stub endpoint for '{missing_path}' (auto-repaired V8)",
        "request_fields": [],
        "response_fields": [
            {"name": "data", "field_type": "object", "nullable": True, "description": "Response data"},
        ],
        "auth_required": True,
        "allowed_roles": roles,
    }
    endpoints.append(stub_ep)
    data["api_schema"]["endpoints"] = endpoints
    return data, f"V8 repaired: Added stub GET endpoint '{missing_path}'"


def _repair_v11(data: dict, error_str: str) -> tuple[dict, str]:
    """V11: Duplicate endpoint method+path → remove the later duplicate."""
    endpoints: list[dict] = data.get("api_schema", {}).get("endpoints", [])
    seen: dict[str, int] = {}
    unique: list[dict] = []
    removed = 0
    for ep in endpoints:
        key = f"{ep.get('method')} {ep.get('path')}"
        if key not in seen:
            seen[key] = 1
            unique.append(ep)
        else:
            removed += 1
    data["api_schema"]["endpoints"] = unique
    return data, f"V11 repaired: Removed {removed} duplicate endpoint(s)"


def _repair_v12(data: dict, error_str: str) -> tuple[dict, str]:
    """V12: Duplicate table name → remove the later duplicate."""
    tables: list[dict] = data.get("db_schema", {}).get("tables", [])
    seen: set[str] = set()
    unique: list[dict] = []
    removed = 0
    for t in tables:
        name = t.get("name", "")
        if name not in seen:
            seen.add(name)
            unique.append(t)
        else:
            removed += 1
    data["db_schema"]["tables"] = unique
    return data, f"V12 repaired: Removed {removed} duplicate table(s)"


def _repair_v13(data: dict, error_str: str) -> tuple[dict, str]:
    """V13: Duplicate page route → rename the later one by appending _2."""
    pages: list[dict] = data.get("ui_schema", {}).get("pages", [])
    seen: dict[str, int] = {}
    for page in pages:
        route = page.get("route", "")
        if route not in seen:
            seen[route] = 1
        else:
            seen[route] += 1
            new_route = f"{route}_{seen[route]}"
            page["route"] = new_route
    data["ui_schema"]["pages"] = pages
    return data, "V13 repaired: Renamed duplicate page routes by appending _N suffix"


def _repair_v14(data: dict) -> tuple[dict, str]:
    """V14: Premium app without subscriptions table → add it."""
    tables: list[dict] = data.get("db_schema", {}).get("tables", [])
    names = {t.get("name") for t in tables}
    if "subscriptions" not in names:
        tables.append(_subscriptions_table())
        data["db_schema"]["tables"] = tables
        return data, "V14 repaired: Added 'subscriptions' table for premium/payment app"
    return data, "V14 skip: 'subscriptions' table already exists"


def _repair_v15(data: dict) -> tuple[dict, str]:
    """V15: Analytics feature without analytics endpoint → add GET /api/analytics."""
    endpoints: list[dict] = data.get("api_schema", {}).get("endpoints", [])
    paths = {ep.get("path") for ep in endpoints}
    if "/api/analytics" not in paths:
        roles: list[str] = data.get("auth_schema", {}).get("roles", ["admin"])
        endpoints.append(_analytics_endpoint(roles))
        data["api_schema"]["endpoints"] = endpoints
        return data, "V15 repaired: Added GET /api/analytics endpoint (admin-only)"
    return data, "V15 skip: Analytics endpoint already exists"


def _repair_v16(data: dict) -> tuple[dict, str]:
    """V16: Auth app without users table → add it."""
    tables: list[dict] = data.get("db_schema", {}).get("tables", [])
    names = {t.get("name") for t in tables}
    if "users" not in names:
        tables.insert(0, _users_table())
        data["db_schema"]["tables"] = tables
        return data, "V16 repaired: Added 'users' table for authentication app"
    return data, "V16 skip: 'users' table already exists"


def _repair_v17(data: dict, error_str: str) -> tuple[dict, str]:
    """V17: Contacts feature without table/endpoint → add both."""
    logs: list[str] = []

    tables: list[dict] = data.get("db_schema", {}).get("tables", [])
    names = {t.get("name") for t in tables}
    if "contacts" not in names:
        tables.append(_contacts_table())
        data["db_schema"]["tables"] = tables
        logs.append("Added 'contacts' table")

    endpoints: list[dict] = data.get("api_schema", {}).get("endpoints", [])
    paths = {ep.get("path") for ep in endpoints}
    roles: list[str] = data.get("auth_schema", {}).get("roles", ["user", "admin"])
    added_eps = []
    for ep in _contacts_endpoints(roles):
        if ep["path"] not in paths:
            endpoints.append(ep)
            added_eps.append(f"{ep['method']} {ep['path']}")
    data["api_schema"]["endpoints"] = endpoints
    if added_eps:
        logs.append(f"Added endpoints: {', '.join(added_eps)}")

    if logs:
        return data, "V17 repaired: " + "; ".join(logs)
    return data, "V17 skip: contacts table and endpoints already exist"


def _repair_v18_v19(data: dict, error_str: str, code: str) -> tuple[dict, str]:
    """V18/V19: auth_required with no allowed_roles → add 'user' role."""
    if code == "V18":
        # Fix pages
        pages: list[dict] = data.get("ui_schema", {}).get("pages", [])
        fixed = 0
        for page in pages:
            if page.get("requires_auth") and not page.get("allowed_roles"):
                page["allowed_roles"] = ["user"]
                fixed += 1
        return data, f"V18 repaired: Added 'user' role to {fixed} page(s) with empty allowed_roles"
    else:
        # Fix endpoints
        endpoints: list[dict] = data.get("api_schema", {}).get("endpoints", [])
        fixed = 0
        for ep in endpoints:
            if ep.get("auth_required") and not ep.get("allowed_roles"):
                ep["allowed_roles"] = ["user"]
                fixed += 1
        return data, f"V19 repaired: Added 'user' role to {fixed} endpoint(s) with empty allowed_roles"


# -- Backward-compatible alias for main.py -------------------------------------
# main.py calls: config, repair_logs = await repair(config, report)
# So we provide an async wrapper that returns (AppConfig, list[str])

async def repair(
    config: "AppConfig",
    validation_result: "ValidationResponse",
) -> tuple["AppConfig", list[str]]:
    """
    Backward-compatible async wrapper around repair_config().
    Returns (AppConfig, list[str]) tuple matching main.py's expected signature.
    """
    result = await repair_config(config, validation_result)
    # Re-hydrate repaired config if available
    repaired: AppConfig = config
    if result.repaired_config:
        try:
            from schemas import AppConfig as _AC
            repaired = _AC.model_validate(result.repaired_config)
        except Exception:
            pass
    return repaired, result.repair_logs
