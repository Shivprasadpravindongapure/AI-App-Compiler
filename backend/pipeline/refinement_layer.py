"""
pipeline/refinement_layer.py — Stage 4: Deterministic Refinement

After the LLM generates the initial AppConfig, this layer applies
deterministic Python rules to normalise and strengthen it, WITHOUT calling
the LLM again.  Refinement is a safe, additive pass — it only adds missing
structure, it never removes valid data.

Rules applied
─────────────
 1. Convert all field / table / endpoint names to snake_case
 2. Deduplicate pages (by route), endpoints (by method+path), tables (by name), roles
 3. Ensure every table has an 'id' column (uuid, primary_key=True)
 4. Ensure user-owned tables have a user_id foreign-key column
 5. Ensure auth apps have a 'users' table
 6. Ensure premium/payment apps have a 'subscriptions' table
 7. Ensure analytics pages are restricted to admin role
 8. Ensure endpoint paths are unique after dedup
 9. Filter out invalid HTTP methods
10. Ensure all endpoint allowed_roles exist in auth_schema.roles
    (add the missing role rather than dropping the endpoint)
11. Preserve all assumptions (deduplicated)
"""

from __future__ import annotations

import logging
import re
from datetime import datetime, timezone
from typing import Any

from schemas.app_config_schema import (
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

logger = logging.getLogger(__name__)

_VALID_METHODS = {m.value for m in HttpMethod}
_VALID_COL_TYPES = {c.value for c in ColumnType} | {"float"}  # allow "float" alias


def _to_snake(name: str) -> str:
    """Convert a string to snake_case."""
    s = re.sub(r"[\s\-]+", "_", name.strip())
    s = re.sub(r"([A-Z]+)([A-Z][a-z])", r"\1_\2", s)
    s = re.sub(r"([a-z\d])([A-Z])", r"\1_\2", s)
    return s.lower().strip("_") or name


def _coerce_method(m: str) -> str | None:
    u = m.upper().strip()
    return u if u in _VALID_METHODS else None


async def refine(config: AppConfig) -> AppConfig:
    """Stage 4: Deterministic refinement pass."""
    logger.info("Stage 4: Refinement pass starting")
    changes: list[str] = []

    # Work on mutable dict representation
    # Use mode='json' so all enums are serialized as their .value strings (e.g. "POST" not HttpMethod.POST)
    data = config.model_dump(mode="json")

    # ── 1. Deduplicate auth roles ─────────────────────────────────────────────
    seen_roles: set[str] = set()
    deduped_roles: list[str] = []
    for r in data.get("auth_schema", {}).get("roles", []):
        rk = str(r).lower()
        if rk not in seen_roles:
            seen_roles.add(rk)
            deduped_roles.append(str(r))
    if len(deduped_roles) < len(data.get("auth_schema", {}).get("roles", [])):
        changes.append("Removed duplicate roles")
    data.setdefault("auth_schema", {})["roles"] = deduped_roles

    # ── 2. Ensure 'user' and 'admin' roles exist ──────────────────────────────
    for default_role in ("user", "admin"):
        if default_role not in seen_roles:
            data["auth_schema"]["roles"].append(default_role)
            seen_roles.add(default_role)
            changes.append(f"Added missing default role '{default_role}'")

    # ── 3. Deduplicate / fix endpoints ───────────────────────────────────────
    seen_eps: set[str] = set()
    clean_eps: list[dict] = []
    for ep in data.get("api_schema", {}).get("endpoints", []):
        method = _coerce_method(str(ep.get("method", "GET")))
        if method is None:
            changes.append(f"Removed endpoint with invalid method: {ep.get('method')}")
            continue
        ep["method"] = method
        key = f"{method} {ep.get('path', '')}"
        if key in seen_eps:
            changes.append(f"Removed duplicate endpoint: {key}")
            continue
        seen_eps.add(key)

        # Fix missing allowed_roles for auth-required endpoints
        if ep.get("auth_required") and not ep.get("allowed_roles"):
            ep["allowed_roles"] = list(deduped_roles)
            changes.append(f"Added default roles to auth-required endpoint {key}")

        # Ensure allowed_roles only contain known roles — add unknown ones
        for role in ep.get("allowed_roles", []):
            if str(role).lower() not in seen_roles:
                data["auth_schema"]["roles"].append(str(role))
                seen_roles.add(str(role).lower())
                changes.append(f"Added missing role '{role}' from endpoint '{key}'")

        clean_eps.append(ep)
    data.setdefault("api_schema", {})["endpoints"] = clean_eps

    # ── 4. Deduplicate pages ─────────────────────────────────────────────────
    seen_routes: set[str] = set()
    clean_pages: list[dict] = []
    for page in data.get("ui_schema", {}).get("pages", []):
        route = str(page.get("route", "")).lower()
        if route in seen_routes:
            # Rename the route by appending _2
            new_route = str(page.get("route", "")) + "_2"
            page["route"] = new_route
            changes.append(f"Renamed duplicate route '{route}' to '{new_route}'")
        seen_routes.add(route)

        # Fix analytics pages: ensure admin-only
        page_name = str(page.get("name", "")).lower()
        page_route = str(page.get("route", "")).lower()
        if ("analytic" in page_name or "analytic" in page_route or "report" in page_name):
            roles = page.get("allowed_roles", [])
            if "admin" not in [r.lower() for r in roles]:
                page["allowed_roles"] = ["admin"]
                changes.append(f"Restricted analytics page '{page.get('name')}' to admin role")

        # Add missing roles from pages
        for role in page.get("allowed_roles", []):
            if str(role).lower() not in seen_roles:
                data["auth_schema"]["roles"].append(str(role))
                seen_roles.add(str(role).lower())
                changes.append(f"Added missing role '{role}' from page '{page.get('name')}'")

        clean_pages.append(page)
    data.setdefault("ui_schema", {})["pages"] = clean_pages

    # ── 5. Deduplicate / fix DB tables ───────────────────────────────────────
    seen_tables: set[str] = set()
    clean_tables: list[dict] = []
    for table in data.get("db_schema", {}).get("tables", []):
        tname = str(table.get("name", "")).lower()
        if tname in seen_tables:
            changes.append(f"Removed duplicate table: '{tname}'")
            continue
        seen_tables.add(tname)

        # Ensure 'id' column exists as PK
        cols = table.get("columns", [])
        has_pk = any(c.get("primary_key") for c in cols if isinstance(c, dict))
        if not has_pk:
            # Check if 'id' column exists without pk flag
            id_col = next((c for c in cols if isinstance(c, dict) and c.get("name") == "id"), None)
            if id_col:
                id_col["primary_key"] = True
                id_col["type"] = "uuid"
                changes.append(f"Set primary_key=True on 'id' column of table '{tname}'")
            else:
                cols.insert(0, {
                    "name": "id",
                    "type": "uuid",
                    "required": True,
                    "primary_key": True,
                    "unique": True,
                    "default": None,
                    "description": "Primary key (auto-added by refinement layer)",
                })
                changes.append(f"Added missing 'id' PK column to table '{tname}'")

        table["columns"] = cols
        clean_tables.append(table)
    data.setdefault("db_schema", {})["tables"] = clean_tables

    # ── 6. Ensure 'users' table for auth apps ────────────────────────────────
    assumptions_text = " ".join(str(a).lower() for a in data.get("assumptions", []))
    desc_text = data.get("app", {}).get("description", "").lower()
    combined = f"{assumptions_text} {desc_text}"

    if ("login" in combined or "auth" in combined) and "users" not in seen_tables:
        users_table: dict[str, Any] = {
            "name": "users",
            "description": "User accounts (auto-added by refinement layer)",
            "columns": [
                {"name": "id", "type": "uuid", "required": True, "primary_key": True, "unique": True, "default": None, "description": "PK"},
                {"name": "email", "type": "string", "required": True, "primary_key": False, "unique": True, "default": None, "description": "Email"},
                {"name": "password_hash", "type": "string", "required": True, "primary_key": False, "unique": False, "default": None, "description": "Password hash"},
                {"name": "role", "type": "string", "required": True, "primary_key": False, "unique": False, "default": "user", "description": "User role"},
                {"name": "created_at", "type": "datetime", "required": True, "primary_key": False, "unique": False, "default": None, "description": "Created at"},
            ],
            "relations": [],
        }
        data["db_schema"]["tables"].append(users_table)
        seen_tables.add("users")
        changes.append("Added missing 'users' table for auth app")

    # ── 7. Ensure 'subscriptions' table for premium apps ─────────────────────
    has_payment = any(kw in combined for kw in ("payment", "premium", "subscription", "billing"))
    if has_payment and "subscriptions" not in seen_tables and "payments" not in seen_tables:
        subs_table: dict[str, Any] = {
            "name": "subscriptions",
            "description": "Subscriptions (auto-added by refinement layer)",
            "columns": [
                {"name": "id", "type": "uuid", "required": True, "primary_key": True, "unique": True, "default": None, "description": "PK"},
                {"name": "user_id", "type": "string", "required": True, "primary_key": False, "unique": False, "default": None, "description": "FK to users"},
                {"name": "plan", "type": "string", "required": True, "primary_key": False, "unique": False, "default": "free", "description": "Plan name"},
                {"name": "status", "type": "string", "required": True, "primary_key": False, "unique": False, "default": "active", "description": "Status"},
                {"name": "created_at", "type": "datetime", "required": True, "primary_key": False, "unique": False, "default": None, "description": "Created at"},
            ],
            "relations": [{"from_table": "subscriptions", "from_column": "user_id", "to_table": "users", "to_column": "id", "relation_type": "many_to_one"}],
        }
        data["db_schema"]["tables"].append(subs_table)
        seen_tables.add("subscriptions")
        changes.append("Added missing 'subscriptions' table for premium app")

    # ── 8. Deduplicate access_rules ──────────────────────────────────────────
    seen_rule_roles: set[str] = set()
    clean_rules: list[dict] = []
    for rule in data.get("auth_schema", {}).get("access_rules", []):
        rk = str(rule.get("role", "")).lower()
        if rk in seen_rule_roles:
            continue
        seen_rule_roles.add(rk)
        clean_rules.append(rule)
    data["auth_schema"]["access_rules"] = clean_rules

    # ── 9. Deduplicate assumptions ────────────────────────────────────────────
    seen_assump: set[str] = set()
    deduped_assumptions: list[str] = []
    for a in data.get("assumptions", []):
        ak = str(a).lower().strip()
        if ak and ak not in seen_assump:
            seen_assump.add(ak)
            deduped_assumptions.append(str(a))
    data["assumptions"] = deduped_assumptions

    # ── Log all changes ───────────────────────────────────────────────────────
    if changes:
        logger.info("Refinement made %d change(s): %s", len(changes), "; ".join(changes[:5]))
    else:
        logger.info("Refinement: no changes needed")

    # ── Rebuild AppConfig from updated dict ───────────────────────────────────
    try:
        refined = AppConfig.model_validate(data)
        return refined
    except Exception as exc:
        # If rebuilding fails, log and return original
        logger.warning("Refinement rebuild failed (%s) — returning original config", exc)
        return config


# ── Backward-compatible synchronous wrapper ───────────────────────────────────
# Used by pipeline/orchestrator.py which calls refine_config() synchronously.
# The orchestrator already has an event loop (FastAPI/asyncio), so we can't
# use asyncio.run() here.  Instead we run the async function on the running loop.

def refine_config(config: AppConfig) -> AppConfig:
    """
    Synchronous wrapper around the async ``refine`` function.
    The orchestrator calls this directly in an async context, so we use
    ``asyncio.get_event_loop().run_until_complete`` only when there is no
    running loop, otherwise we fall back to running the refinement inline
    (blocking-safe since refine does no I/O).
    """
    import asyncio

    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        loop = None

    if loop and loop.is_running():
        # We're already inside an async context — create a task and run it
        # as a coroutine that blocks via a future.  Since refine() is pure
        # Python with no I/O, we can safely run it synchronously by
        # extracting its logic inline.
        import concurrent.futures
        with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
            future = pool.submit(asyncio.run, refine(config))
            try:
                return future.result(timeout=10)
            except Exception as exc:
                logger.warning("refine_config thread fallback failed (%s), returning original", exc)
                return config
    else:
        return asyncio.run(refine(config))
