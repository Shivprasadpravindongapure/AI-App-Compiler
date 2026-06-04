"""
pipeline/runtime_simulator.py
───────────────────────────────
Stage 7 — Deterministic Runtime Simulation

Pure Python.  No LLM calls.  No network I/O.

Takes a fully validated AppConfig and produces a RuntimeSimulation that:
  • Lists all generated pages, APIs, tables, and roles
  • Generates real SQLite CREATE TABLE DDL statements
  • Builds a rich preview dict for the frontend

SQL generation rules (SQLite dialect)
──────────────────────────────────────
  string   → TEXT
  integer  → INTEGER
  boolean  → INTEGER   (SQLite stores booleans as 0/1)
  datetime → TEXT      (ISO-8601 string)
  float    → REAL
  text     → TEXT
  uuid     → TEXT

Public API
──────────
  simulate_runtime(config: AppConfig) -> RuntimeSimulation
"""

from __future__ import annotations

import logging
from typing import Any

from schemas import (
    AppConfig,
    RuntimeSimulation,
    SimulatedPage,
    SimulatedAPI,
    SimulatedTable,
    SimulatedRole,
)

logger = logging.getLogger(__name__)

# ── SQLite type mapping ───────────────────────────────────────────────────────

_COL_TYPE_TO_SQLITE: dict[str, str] = {
    "string":   "TEXT",
    "integer":  "INTEGER",
    "boolean":  "INTEGER",   # SQLite has no native BOOL
    "datetime": "TEXT",      # Stored as ISO-8601
    "float":    "REAL",
    "float_":   "REAL",      # handle ColumnType.float_ enum value
    "text":     "TEXT",
    "uuid":     "TEXT",
}


def _col_type_to_sqlite(col_type: str) -> str:
    """Map a ColumnType string value to a SQLite affinity string."""
    normalized = str(col_type).lower().strip()
    # Handle enum value representation like "ColumnType.uuid"
    if "." in normalized:
        normalized = normalized.split(".")[-1]
    return _COL_TYPE_TO_SQLITE.get(normalized, "TEXT")


def _col_to_sql_fragment(col: Any) -> str:
    """
    Build the SQL fragment for one column, e.g.:
        id TEXT NOT NULL PRIMARY KEY
        email TEXT NOT NULL UNIQUE
        user_id TEXT
    """
    # col may be a DBColumn model or a dict (from model_dump)
    if hasattr(col, "name"):
        name      = col.name
        col_type  = col.type.value if hasattr(col.type, "value") else str(col.type)
        required  = col.required
        pk        = col.primary_key
        unique    = col.unique
        default   = col.default
    else:
        name      = col.get("name", "field")
        col_type  = col.get("type", "string")
        required  = col.get("required", True)
        pk        = col.get("primary_key", False)
        unique    = col.get("unique", False)
        default   = col.get("default", None)

    sqlite_type = _col_type_to_sqlite(str(col_type))

    parts = [f"    {name} {sqlite_type}"]

    if pk:
        parts.append("NOT NULL PRIMARY KEY")
    else:
        if required:
            parts.append("NOT NULL")
        if unique:
            parts.append("UNIQUE")
        if default is not None:
            default_val = f"'{default}'" if isinstance(default, str) else str(default)
            parts.append(f"DEFAULT {default_val}")

    return " ".join(parts)


def _build_sql_create_table(table: Any) -> str:
    """
    Generate a SQLite CREATE TABLE statement for a DBTable model.

    Includes:
      - Column definitions with types, NOT NULL, UNIQUE, DEFAULT
      - FOREIGN KEY references (if any DBRelation exists)
    """
    # Support both model instances and dicts
    if hasattr(table, "name"):
        tname   = table.name
        columns = table.columns
        relations = table.relations
    else:
        tname   = table.get("name", "unnamed_table")
        columns = table.get("columns", [])
        relations = table.get("relations", [])

    col_lines: list[str] = [_col_to_sql_fragment(col) for col in columns]

    # FOREIGN KEY constraints
    fk_lines: list[str] = []
    for rel in relations:
        if hasattr(rel, "from_column"):
            from_col = rel.from_column
            to_table = rel.to_table
            to_col   = rel.to_column
        else:
            from_col = rel.get("from_column", "")
            to_table = rel.get("to_table", "")
            to_col   = rel.get("to_column", "id")

        if from_col and to_table:
            fk_lines.append(
                f"    FOREIGN KEY ({from_col}) REFERENCES {to_table}({to_col})"
            )

    all_lines = col_lines + fk_lines
    body = ",\n".join(all_lines)
    return (
        f"CREATE TABLE IF NOT EXISTS {tname} (\n"
        f"{body}\n"
        f");"
    )


# ── Role permission summary ───────────────────────────────────────────────────

def _get_role_permissions(role_name: str, config: AppConfig) -> list[str]:
    """
    Collect all permission strings assigned to a role from auth_schema.access_rules.
    Falls back to endpoint-level allowed_roles if no access_rules exist.
    """
    perms: list[str] = []

    # From access_rules
    for rule in config.auth_schema.access_rules:
        if rule.role.lower() == role_name.lower():
            perms.extend(rule.permissions)

    # From endpoint allowed_roles (descriptive summary)
    if not perms:
        for ep in config.api_schema.endpoints:
            if role_name.lower() in [r.lower() for r in ep.allowed_roles]:
                perms.append(f"{ep.method.value if hasattr(ep.method, 'value') else ep.method} {ep.path}")

    return list(dict.fromkeys(perms))  # deduplicate


# ── Role → page access map ────────────────────────────────────────────────────

def _build_role_access(config: AppConfig) -> dict[str, list[str]]:
    """
    Build a dict mapping each role to the list of page routes it can access.
    Public pages (requires_auth=False) are accessible to all roles.
    """
    role_access: dict[str, list[str]] = {r: [] for r in config.auth_schema.roles}

    for page in config.ui_schema.pages:
        if not page.requires_auth:
            # Public page — all roles + anonymous
            for role in config.auth_schema.roles:
                role_access[role].append(page.route)
        else:
            page_roles = [r.lower() for r in page.allowed_roles]
            for role in config.auth_schema.roles:
                if role.lower() in page_roles or not page.allowed_roles:
                    role_access[role].append(page.route)

    return role_access


# ── Public API ────────────────────────────────────────────────────────────────

def simulate_runtime(config: AppConfig) -> RuntimeSimulation:
    """
    Stage 7: Generate a deterministic runtime simulation from a valid AppConfig.

    Returns
    -------
    RuntimeSimulation
        Always returns a RuntimeSimulation — never raises.
    """
    logger.info(
        "Stage 7 [runtime_simulator]: pages=%d endpoints=%d tables=%d roles=%d",
        len(config.ui_schema.pages),
        len(config.api_schema.endpoints),
        len(config.db_schema.tables),
        len(config.auth_schema.roles),
    )

    try:
        # ── 1. Generated pages ────────────────────────────────────────────────
        generated_pages: list[SimulatedPage] = [
            SimulatedPage(
                name=page.name,
                route=page.route,
                description=page.description,
                components=list(page.components),
                requires_auth=page.requires_auth,
                allowed_roles=list(page.allowed_roles),
            )
            for page in config.ui_schema.pages
        ]

        # ── 2. Generated APIs ─────────────────────────────────────────────────
        generated_apis: list[SimulatedAPI] = [
            SimulatedAPI(
                method=ep.method.value if hasattr(ep.method, "value") else str(ep.method),
                path=ep.path,
                description=ep.description,
                auth_required=ep.auth_required,
                allowed_roles=list(ep.allowed_roles),
            )
            for ep in config.api_schema.endpoints
        ]

        # ── 3. Generated tables ───────────────────────────────────────────────
        generated_tables: list[SimulatedTable] = []
        for table in config.db_schema.tables:
            col_dicts: list[dict[str, Any]] = []
            for col in table.columns:
                col_type = col.type.value if hasattr(col.type, "value") else str(col.type)
                col_dicts.append({
                    "name":        col.name,
                    "type":        col_type,
                    "sqlite_type": _col_type_to_sqlite(col_type),
                    "primary_key": col.primary_key,
                    "required":    col.required,
                    "unique":      col.unique,
                    "default":     col.default,
                    "description": col.description,
                })
            generated_tables.append(SimulatedTable(
                name=table.name,
                description=table.description,
                column_count=len(table.columns),
                columns=col_dicts,
            ))

        # ── 4. Generated roles ────────────────────────────────────────────────
        generated_roles: list[SimulatedRole] = [
            SimulatedRole(
                name=role_name,
                permissions=_get_role_permissions(role_name, config),
            )
            for role_name in config.auth_schema.roles
        ]

        # ── 5. SQL preview ─────────────────────────────────────────────────────
        sql_preview: list[str] = []
        sql_preview.append("-- SQLite schema preview generated by AI App Compiler")
        sql_preview.append(f"-- App: {config.app.name}  |  Version: {config.app.version}")
        sql_preview.append("")
        sql_preview.append("PRAGMA foreign_keys = ON;")
        sql_preview.append("")
        for table in config.db_schema.tables:
            sql_preview.append(_build_sql_create_table(table))
            sql_preview.append("")

        # ── 6. Preview dict ───────────────────────────────────────────────────

        # Navigation: all pages with a human-readable label
        navigation: list[dict[str, Any]] = [
            {
                "label":  page.name,
                "route":  page.route,
                "roles":  list(page.allowed_roles) if page.requires_auth else ["*"],
                "public": not page.requires_auth,
            }
            for page in config.ui_schema.pages
        ]

        # Role → accessible page routes
        role_access = _build_role_access(config)

        # Business rules checklist
        rules_checklist: list[dict[str, Any]] = [
            {
                "rule_name":  rule.name,
                "conditions": list(rule.conditions),
                "actions":    list(rule.actions),
                "applies_to": list(rule.applies_to),
            }
            for rule in config.business_logic.rules
        ]

        # API coverage stats
        api_paths_set: set[str] = set()
        for ep in config.api_schema.endpoints:
            parts = ep.path.strip("/").split("/")
            if len(parts) >= 2 and parts[0] == "api":
                api_paths_set.add(parts[1])
                api_paths_set.add(parts[1].rstrip("s"))  # singular too

        covered_tables = sum(
            1 for t in config.db_schema.tables
            if t.name in api_paths_set or t.name.rstrip("s") in api_paths_set
        )
        total_tables = len(config.db_schema.tables)
        coverage_pct = round(covered_tables / total_tables * 100, 1) if total_tables > 0 else 0.0

        preview: dict[str, Any] = {
            "app_name":   config.app.name,
            "category":   config.app.type,
            "version":    config.app.version,
            "tech_stack": config.app.tech_stack,
            "pages": [
                {
                    "name":          page.name,
                    "route":         page.route,
                    "auth_required": page.requires_auth,
                    "roles":         list(page.allowed_roles),
                    "components":    list(page.components),
                }
                for page in config.ui_schema.pages
            ],
            "navigation": navigation,
            "role_access": role_access,
            "business_rules_checklist": rules_checklist,
            "summary": {
                "page_count":     len(config.ui_schema.pages),
                "endpoint_count": len(config.api_schema.endpoints),
                "table_count":    total_tables,
                "role_count":     len(config.auth_schema.roles),
                "rule_count":     len(config.business_logic.rules),
                "component_count":len(config.ui_schema.components),
            },
            "coverage": {
                "total_tables":   total_tables,
                "covered_by_api": covered_tables,
                "coverage_pct":   coverage_pct,
            },
            "sql_preview_lines": len(sql_preview),
            "auth_type": config.auth_schema.auth_type,
        }

        logger.info(
            "Stage 7 [runtime_simulator]: done — pages=%d apis=%d tables=%d sql_lines=%d",
            len(generated_pages), len(generated_apis),
            len(generated_tables), len(sql_preview),
        )

        return RuntimeSimulation(
            status="success",
            generated_pages=generated_pages,
            generated_apis=generated_apis,
            generated_tables=generated_tables,
            generated_roles=generated_roles,
            sql_preview=sql_preview,
            preview=preview,
        )

    except Exception as exc:
        logger.error("Stage 7 [runtime_simulator]: unexpected error: %s", exc, exc_info=True)

        # Return a partial simulation rather than crashing
        return RuntimeSimulation(
            status="partial",
            generated_pages=[],
            generated_apis=[],
            generated_tables=[],
            generated_roles=[],
            preview={
                "app_name": getattr(config.app, "name", "unknown"),
                "error": str(exc),
                "summary": {
                    "page_count": 0, "endpoint_count": 0,
                    "table_count": 0, "role_count": 0, "rule_count": 0,
                },
                "coverage": {"total_tables": 0, "covered_by_api": 0, "coverage_pct": 0.0},
            },
        )


# -- Backward-compatible alias for main.py -------------------------------------
# main.py calls: runtime_preview = simulate(config)  (expects a dict, not a model)

def simulate(config: "AppConfig") -> dict:
    """
    Backward-compatible alias for simulate_runtime().
    Returns the RuntimeSimulation as a plain dict (main.py stores it as-is).
    """
    result = simulate_runtime(config)
    return result.model_dump()
