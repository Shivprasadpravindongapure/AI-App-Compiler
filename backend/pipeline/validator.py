"""
pipeline/validator.py
──────────────────────
Stage 5 — Deterministic Config Validation

Pure Python validation.  No LLM calls.  No network I/O.

Implements 20 validation checks (V1–V20) and 3 warning checks (W1–W3).

Each error is a dict:
    {
        "type":        str   — rule code, e.g. "V1"
        "layer":       str   — affected layer: "schema" | "api" | "db" | "auth" | "ui" | "logic"
        "message":     str   — human-readable description
        "path":        str   — JSON path to the offending element
        "repair_hint": str   — what the repair engine should do
    }

Public API
──────────
  validate_config(config: AppConfig) -> ValidationResponse
"""

from __future__ import annotations

import logging
from typing import Any

from schemas import AppConfig, ValidationResponse

logger = logging.getLogger(__name__)


# ── Error builder ─────────────────────────────────────────────────────────────

def _err(
    vtype: str,
    layer: str,
    message: str,
    path: str = "",
    repair_hint: str = "",
) -> str:
    """
    Build a structured error string.
    Format: [Vxx] layer | path | message | hint: repair_hint
    Stored as a string in ValidationResponse.errors (list[str]).
    """
    hint_part = f" | hint: {repair_hint}" if repair_hint else ""
    path_part = f" | path: {path}" if path else ""
    return f"[{vtype}] {layer}{path_part} | {message}{hint_part}"


# ── Public API ────────────────────────────────────────────────────────────────

def validate_config(config: AppConfig) -> ValidationResponse:
    """
    Stage 5: Run all validation checks against an AppConfig.

    Returns
    -------
    ValidationResponse
        valid=True only if errors list is empty.
        Always returns a ValidationResponse — never raises.
    """
    logger.info("Stage 5 [validator]: starting validation")

    errors: list[str] = []
    warnings: list[str] = []

    try:
        # Serialize once for convenient access
        data: dict[str, Any] = config.model_dump(mode="python")

        # Shared derived sets
        known_roles: set[str] = set(data.get("auth_schema", {}).get("roles", []))
        api_paths: set[str] = {
            ep.get("path", "")
            for ep in data.get("api_schema", {}).get("endpoints", [])
        }
        table_names: set[str] = {
            t.get("name", "")
            for t in data.get("db_schema", {}).get("tables", [])
        }
        features_text: str = " ".join(config.app.type).lower()  # fallback
        # Also gather features from assumptions / business rules
        assumptions_text = " ".join(config.assumptions).lower()
        rules_text = " ".join(
            r.name + " " + r.description
            for r in config.business_logic.rules
        ).lower()
        ui_text = " ".join(
            p.name + " " + p.route
            for p in config.ui_schema.pages
        ).lower()
        endpoint_text = " ".join(
            ep.path + " " + ep.description
            for ep in config.api_schema.endpoints
        ).lower()
        # All descriptive text for logical checks
        all_text = (
            features_text + " " + assumptions_text + " "
            + rules_text + " " + ui_text + " " + endpoint_text + " "
            + config.app.name.lower() + " " + config.app.description.lower()
        )

        # ══════════════════════════════════════════════════════════════════════
        # SCHEMA VALIDATION
        # ══════════════════════════════════════════════════════════════════════

        # V1: Required top-level fields
        required_top = ["app", "ui_schema", "api_schema", "db_schema", "auth_schema"]
        for field in required_top:
            val = data.get(field)
            if val is None or (isinstance(val, dict) and not val):
                errors.append(_err(
                    "V1", "schema",
                    f"Required top-level field '{field}' is missing or empty",
                    path=field,
                    repair_hint=f"Re-generate the '{field}' section from intent and design",
                ))

        # V2: All endpoints have method + path
        for i, ep in enumerate(data.get("api_schema", {}).get("endpoints", [])):
            if not ep.get("method"):
                errors.append(_err("V2", "api",
                    f"Endpoint #{i} is missing 'method'",
                    path=f"api_schema.endpoints[{i}]",
                    repair_hint="Set method to GET (default safe method)"))
            if not ep.get("path"):
                errors.append(_err("V2", "api",
                    f"Endpoint #{i} is missing 'path'",
                    path=f"api_schema.endpoints[{i}]",
                    repair_hint="Assign a RESTful path based on the resource name"))

        # V3: All DB columns have name + type
        for ti, table in enumerate(data.get("db_schema", {}).get("tables", [])):
            tname = table.get("name", f"table_{ti}")
            for ci, col in enumerate(table.get("columns", [])):
                if not col.get("name"):
                    errors.append(_err("V3", "db",
                        f"Column #{ci} in table '{tname}' is missing 'name'",
                        path=f"db_schema.tables[{ti}].columns[{ci}]",
                        repair_hint="Assign a snake_case column name"))
                if not col.get("type"):
                    errors.append(_err("V3", "db",
                        f"Column '{col.get('name', ci)}' in table '{tname}' is missing 'type'",
                        path=f"db_schema.tables[{ti}].columns[{ci}]",
                        repair_hint="Set type to 'string' as a safe default"))

        # V4: No null where list expected
        list_checks: list[tuple[str, Any]] = [
            ("ui_schema.pages",           data.get("ui_schema", {}).get("pages")),
            ("api_schema.endpoints",      data.get("api_schema", {}).get("endpoints")),
            ("db_schema.tables",          data.get("db_schema", {}).get("tables")),
            ("auth_schema.roles",         data.get("auth_schema", {}).get("roles")),
            ("auth_schema.access_rules",  data.get("auth_schema", {}).get("access_rules")),
            ("business_logic.rules",      data.get("business_logic", {}).get("rules")),
            ("assumptions",               data.get("assumptions")),
        ]
        for path_str, val in list_checks:
            if val is None:
                errors.append(_err("V4", "schema",
                    f"Field '{path_str}' is null; expected a list",
                    path=path_str,
                    repair_hint=f"Initialize '{path_str}' to an empty list []"))

        # V5: Every table has exactly one primary key
        for ti, table in enumerate(data.get("db_schema", {}).get("tables", [])):
            tname = table.get("name", f"table_{ti}")
            pk_cols = [c for c in table.get("columns", []) if c.get("primary_key")]
            if len(pk_cols) == 0:
                errors.append(_err("V5", "db",
                    f"Table '{tname}' has no primary key column",
                    path=f"db_schema.tables[{ti}]",
                    repair_hint="Add an 'id' column with type 'uuid' and primary_key=True"))
            elif len(pk_cols) > 1:
                pk_names = [c.get("name") for c in pk_cols]
                errors.append(_err("V5", "db",
                    f"Table '{tname}' has multiple primary keys: {pk_names}",
                    path=f"db_schema.tables[{ti}]",
                    repair_hint=f"Keep only '{pk_names[0]}' as primary key; demote the rest"))

        # ══════════════════════════════════════════════════════════════════════
        # CROSS-LAYER CONSISTENCY
        # ══════════════════════════════════════════════════════════════════════

        # V6: Every endpoint allowed_role exists in auth_schema.roles
        for i, ep in enumerate(data.get("api_schema", {}).get("endpoints", [])):
            for role in ep.get("allowed_roles", []):
                if role and role not in known_roles:
                    errors.append(_err("V6", "api",
                        f"Endpoint '{ep.get('method')} {ep.get('path')}' references unknown role '{role}'",
                        path=f"api_schema.endpoints[{i}].allowed_roles",
                        repair_hint=f"Add role '{role}' to auth_schema.roles"))

        # V7: Every page allowed_role exists in auth_schema.roles
        for i, page in enumerate(data.get("ui_schema", {}).get("pages", [])):
            for role in page.get("allowed_roles", []):
                if role and role not in known_roles:
                    errors.append(_err("V7", "ui",
                        f"Page '{page.get('name')}' references unknown role '{role}'",
                        path=f"ui_schema.pages[{i}].allowed_roles",
                        repair_hint=f"Add role '{role}' to auth_schema.roles"))

        # V8: Every ui page api_binding endpoint_path matches an existing endpoint path
        for pi, page in enumerate(data.get("ui_schema", {}).get("pages", [])):
            for bi, binding in enumerate(page.get("api_bindings", [])):
                bound_path = binding.get("endpoint_path", "")
                if bound_path and bound_path not in api_paths:
                    errors.append(_err("V8", "ui",
                        f"Page '{page.get('name')}' binding references non-existent endpoint '{bound_path}'",
                        path=f"ui_schema.pages[{pi}].api_bindings[{bi}]",
                        repair_hint=f"Add a stub GET endpoint for '{bound_path}'"))

        # V9: Every access_rule role exists in auth_schema.roles
        for i, rule in enumerate(data.get("auth_schema", {}).get("access_rules", [])):
            role = rule.get("role", "")
            if role and role not in known_roles:
                errors.append(_err("V9", "auth",
                    f"AccessRule references unknown role '{role}'",
                    path=f"auth_schema.access_rules[{i}].role",
                    repair_hint=f"Add role '{role}' to auth_schema.roles"))

        # V10: Every table relation references existing table
        for ti, table in enumerate(data.get("db_schema", {}).get("tables", [])):
            tname = table.get("name", f"table_{ti}")
            for ri, rel in enumerate(table.get("relations", [])):
                to_table = rel.get("to_table", "")
                if to_table and to_table not in table_names:
                    errors.append(_err("V10", "db",
                        f"Table '{tname}' has relation to unknown table '{to_table}'",
                        path=f"db_schema.tables[{ti}].relations[{ri}]",
                        repair_hint="Remove the relation or create the missing target table"))

        # V11: No duplicate endpoint method+path
        seen_ep: dict[str, int] = {}
        for i, ep in enumerate(data.get("api_schema", {}).get("endpoints", [])):
            key = f"{ep.get('method')} {ep.get('path')}"
            if key in seen_ep:
                errors.append(_err("V11", "api",
                    f"Duplicate endpoint: '{key}' (appears at indices {seen_ep[key]} and {i})",
                    path=f"api_schema.endpoints[{i}]",
                    repair_hint="Remove one of the duplicate endpoints"))
            else:
                seen_ep[key] = i

        # V12: No duplicate table names
        seen_tables: dict[str, int] = {}
        for i, table in enumerate(data.get("db_schema", {}).get("tables", [])):
            name = table.get("name", "")
            if name in seen_tables:
                errors.append(_err("V12", "db",
                    f"Duplicate table name '{name}' (at indices {seen_tables[name]} and {i})",
                    path=f"db_schema.tables[{i}]",
                    repair_hint="Remove one of the duplicate tables"))
            else:
                seen_tables[name] = i

        # V13: No duplicate page routes
        seen_routes: dict[str, int] = {}
        for i, page in enumerate(data.get("ui_schema", {}).get("pages", [])):
            route = page.get("route", "")
            if route in seen_routes:
                errors.append(_err("V13", "ui",
                    f"Duplicate page route '{route}' (at indices {seen_routes[route]} and {i})",
                    path=f"ui_schema.pages[{i}]",
                    repair_hint=f"Rename route to '{route}_2' or merge the duplicate pages"))
            else:
                seen_routes[route] = i

        # ══════════════════════════════════════════════════════════════════════
        # LOGICAL VALIDATION
        # ══════════════════════════════════════════════════════════════════════

        # V14: premium/payment → subscriptions table must exist
        if any(kw in all_text for kw in ("premium", "payment", "subscription", "billing")):
            sub_exists = any(
                t.get("name") in ("subscriptions", "subscription", "payments")
                for t in data.get("db_schema", {}).get("tables", [])
            )
            if not sub_exists:
                errors.append(_err("V14", "db",
                    "App has payment/premium feature but no 'subscriptions' or 'payments' table",
                    path="db_schema.tables",
                    repair_hint="Add 'subscriptions' table with id, user_id, plan, status, created_at"))

        # V15: analytics → analytics endpoint or page must exist
        if any(kw in all_text for kw in ("analytic", "reporting", "report")):
            analytics_ep = any("analytic" in ep.get("path", "").lower() for ep in data.get("api_schema", {}).get("endpoints", []))
            analytics_page = any("analytic" in p.get("name", "").lower() or "analytic" in p.get("route", "").lower()
                                  for p in data.get("ui_schema", {}).get("pages", []))
            if not analytics_ep and not analytics_page:
                errors.append(_err("V15", "api",
                    "App has analytics feature but no analytics endpoint or page found",
                    path="api_schema.endpoints",
                    repair_hint="Add GET /api/analytics endpoint with admin-only access"))

        # V16: login/auth → users table must exist
        if any(kw in all_text for kw in ("login", "auth", "register", "jwt", "password", "authentication")):
            users_exists = any(t.get("name") == "users" for t in data.get("db_schema", {}).get("tables", []))
            if not users_exists:
                errors.append(_err("V16", "db",
                    "App has authentication but no 'users' table found",
                    path="db_schema.tables",
                    repair_hint="Add 'users' table with id, email, password_hash, role, created_at"))

        # V17: contacts → contacts table + contacts API endpoint must exist
        if any(kw in all_text for kw in ("contact", "contacts")):
            contacts_table = any(t.get("name") in ("contacts", "contact") for t in data.get("db_schema", {}).get("tables", []))
            contacts_ep = any("contact" in ep.get("path", "").lower() for ep in data.get("api_schema", {}).get("endpoints", []))
            if not contacts_table:
                errors.append(_err("V17", "db",
                    "App has contacts feature but no 'contacts' table found",
                    path="db_schema.tables",
                    repair_hint="Add 'contacts' table with id, name, email, user_id, created_at"))
            if not contacts_ep:
                errors.append(_err("V17", "api",
                    "App has contacts feature but no /api/contacts endpoint found",
                    path="api_schema.endpoints",
                    repair_hint="Add GET /api/contacts and POST /api/contacts endpoints"))

        # V18: Auth-required pages must have non-empty allowed_roles
        for i, page in enumerate(data.get("ui_schema", {}).get("pages", [])):
            if page.get("requires_auth") and not page.get("allowed_roles"):
                errors.append(_err("V18", "ui",
                    f"Page '{page.get('name')}' requires_auth=True but has no allowed_roles",
                    path=f"ui_schema.pages[{i}].allowed_roles",
                    repair_hint="Add 'user' role to allowed_roles or set requires_auth=False"))

        # V19: Auth-required endpoints must have non-empty allowed_roles
        for i, ep in enumerate(data.get("api_schema", {}).get("endpoints", [])):
            if ep.get("auth_required") and not ep.get("allowed_roles"):
                errors.append(_err("V19", "api",
                    f"Endpoint '{ep.get('method')} {ep.get('path')}' has auth_required=True but no allowed_roles",
                    path=f"api_schema.endpoints[{i}].allowed_roles",
                    repair_hint="Add 'user' role to allowed_roles"))

        # V20: Admin should not be able to delete admin accounts (warn, not error)
        if "admin" in known_roles:
            admin_rules = [
                r for r in data.get("auth_schema", {}).get("access_rules", [])
                if r.get("role") == "admin"
            ]
            for rule in admin_rules:
                perms = rule.get("permissions", [])
                if any("users:delete" in p or "admin:delete" in p for p in perms):
                    warnings.append(
                        "[V20] auth | Admin role has permission to delete admin accounts "
                        "— consider restricting to super-admin only"
                    )

        # ══════════════════════════════════════════════════════════════════════
        # WARNINGS (non-fatal)
        # ══════════════════════════════════════════════════════════════════════

        # W1: API coverage < 60% of DB tables
        num_tables = len(table_names)
        if num_tables > 0:
            tables_with_api: set[str] = set()
            for ep in data.get("api_schema", {}).get("endpoints", []):
                path = ep.get("path", "")
                # Match /api/{resource} or /api/{resource}/:id
                parts = path.strip("/").split("/")
                if len(parts) >= 2 and parts[0] == "api":
                    resource = parts[1]
                    tables_with_api.add(resource)
                    # Also check plural/singular
                    tables_with_api.add(resource.rstrip("s"))
            covered = sum(
                1 for t in table_names
                if t in tables_with_api or t.rstrip("s") in tables_with_api
            )
            coverage_pct = covered / num_tables * 100
            if coverage_pct < 60:
                warnings.append(
                    f"[W1] db | API coverage is {coverage_pct:.0f}% "
                    f"({covered}/{num_tables} tables covered) — consider adding CRUD endpoints"
                )

        # W2: Pages with no api_bindings but requires_auth=True
        for page in data.get("ui_schema", {}).get("pages", []):
            if page.get("requires_auth") and not page.get("api_bindings"):
                warnings.append(
                    f"[W2] ui | Page '{page.get('name')}' (route: {page.get('route')}) "
                    "requires_auth=True but has no api_bindings — may display stale data"
                )

        # W3: Business logic rules with no conditions
        for rule in data.get("business_logic", {}).get("rules", []):
            if not rule.get("conditions"):
                warnings.append(
                    f"[W3] logic | Business rule '{rule.get('name')}' has no conditions "
                    "— rule will never trigger"
                )

    except Exception as exc:
        logger.error("Stage 5 [validator]: unexpected error during validation: %s", exc, exc_info=True)
        errors.append(_err("V0", "schema",
            f"Validation process itself encountered an unexpected error: {exc}",
            path="",
            repair_hint="Check config structure; pipeline may need to regenerate the config"))

    is_valid = len(errors) == 0
    logger.info(
        "Stage 5 [validator]: done — valid=%s errors=%d warnings=%d",
        is_valid, len(errors), len(warnings),
    )
    for e in errors:
        logger.debug("  ERROR: %s", e)
    for w in warnings:
        logger.debug("  WARN: %s", w)

    return ValidationResponse(valid=is_valid, errors=errors, warnings=warnings)


# Backward-compatible alias for main.py
validate = validate_config
