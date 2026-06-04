"""
pipeline/system_designer.py
────────────────────────────
Stage 2 — System Design

Converts a validated IntentSchema into a SystemDesignSchema: a high-level
architectural blueprint covering pages, entities, flows, roles, and
design-time assumptions.

Public API
──────────
  design_system(intent: IntentSchema) -> SystemDesignSchema
"""

from __future__ import annotations

import logging
from typing import Any

from schemas import (
    IntentSchema,
    SystemDesignSchema,
    PageSchema,
    PageType,
    EntitySchema,
    EntityAttribute,
    FlowSchema,
    FlowStep,
    RoleSchema,
)
from services.llm_client import call_llm_json

logger = logging.getLogger(__name__)

# ── System prompt ─────────────────────────────────────────────────────────────

_SYSTEM_PROMPT = """
You are the system design stage of an AI app compiler.
Convert structured intent into app architecture.
Do not generate final API/DB/UI config yet. Only design architecture.
Return valid JSON only matching the SystemDesignSchema.

The JSON must have EXACTLY these top-level keys:
{
  "pages": [
    {
      "name": string,
      "route": string (e.g. "/dashboard"),
      "page_type": one of [landing, dashboard, list_view, detail_view, form, auth, settings, report, error, other],
      "description": string,
      "allowed_roles": [string],
      "requires_auth": boolean
    }
  ],
  "entities": [
    {
      "name": string (PascalCase),
      "description": string,
      "attributes": [
        { "name": string, "data_type": string, "required": boolean, "description": string }
      ],
      "relationships": [string]
    }
  ],
  "flows": [
    {
      "name": string,
      "description": string,
      "trigger": string,
      "steps": [
        { "step": integer, "actor": string, "action": string, "page": string, "result": string }
      ]
    }
  ],
  "roles": [
    {
      "name": string (lowercase),
      "description": string,
      "capabilities": [string]
    }
  ],
  "assumptions": [string]
}

Design rules:
- Every feature from the intent must map to at least one page.
- Always include: LoginPage (/login), DashboardPage (/dashboard).
- Add pages for each entity (list + detail/form as appropriate).
- Include user_registration and user_login flows at minimum.
- Add a flow for each major feature.
- Admin role must have management/oversight capabilities.
- User role accesses only their own data.
- If premium/subscription is in features: include a subscription flow and plan-checking.
- If analytics is in features: analytics pages must be admin-only.
- Roles come from the intent, but always include 'user' and 'admin'.
""".strip()


# ── Deterministic fallback builder ────────────────────────────────────────────

def _build_fallback_design(intent: IntentSchema) -> dict[str, Any]:
    """
    Build a deterministic SystemDesignSchema dict from an IntentSchema
    when the LLM is unavailable or returns invalid JSON.
    """
    pages: list[dict] = [
        {
            "name": "Login",
            "route": "/login",
            "page_type": "auth",
            "description": "User authentication page for login.",
            "allowed_roles": [],
            "requires_auth": False,
        },
        {
            "name": "Dashboard",
            "route": "/dashboard",
            "page_type": "dashboard",
            "description": "Main dashboard for authenticated users.",
            "allowed_roles": list(intent.roles),
            "requires_auth": True,
        },
        {
            "name": "Register",
            "route": "/register",
            "page_type": "auth",
            "description": "New user registration page.",
            "allowed_roles": [],
            "requires_auth": False,
        },
    ]

    # Add pages for each entity
    for entity in intent.entities:
        entity_lower = entity.lower()
        if entity_lower == "user":
            continue  # user entity handled by auth pages
        pages.append({
            "name": f"{entity} List",
            "route": f"/{entity_lower}s",
            "page_type": "list_view",
            "description": f"List all {entity} records.",
            "allowed_roles": list(intent.roles),
            "requires_auth": True,
        })
        pages.append({
            "name": f"{entity} Detail",
            "route": f"/{entity_lower}s/:id",
            "page_type": "detail_view",
            "description": f"View and edit a single {entity}.",
            "allowed_roles": list(intent.roles),
            "requires_auth": True,
        })

    # Analytics page — admin-only
    if any("analytic" in f.lower() or "report" in f.lower() for f in intent.features):
        pages.append({
            "name": "Analytics",
            "route": "/analytics",
            "page_type": "report",
            "description": "Analytics and reporting dashboard (admin only).",
            "allowed_roles": ["admin"],
            "requires_auth": True,
        })

    # Admin management page
    if "admin" in [r.lower() for r in intent.roles]:
        pages.append({
            "name": "Admin Panel",
            "route": "/admin",
            "page_type": "dashboard",
            "description": "Administrative management interface.",
            "allowed_roles": ["admin"],
            "requires_auth": True,
        })

    # Settings
    pages.append({
        "name": "Settings",
        "route": "/settings",
        "page_type": "settings",
        "description": "User settings and preferences.",
        "allowed_roles": list(intent.roles),
        "requires_auth": True,
    })

    # Entities — each intent entity becomes a design entity
    entities: list[dict] = []
    for entity in intent.entities:
        entity_lower = entity.lower()
        attrs: list[dict] = [
            {"name": "id", "data_type": "uuid", "required": True, "description": "Primary key"},
            {"name": "created_at", "data_type": "datetime", "required": True, "description": "Creation timestamp"},
            {"name": "updated_at", "data_type": "datetime", "required": False, "description": "Last update timestamp"},
        ]
        # Add entity-specific common attributes
        if entity_lower == "user":
            attrs += [
                {"name": "email", "data_type": "string", "required": True, "description": "User email address"},
                {"name": "password", "data_type": "string", "required": True, "description": "Hashed password"},
                {"name": "role", "data_type": "string", "required": True, "description": "User role"},
                {"name": "name", "data_type": "string", "required": False, "description": "Display name"},
            ]
        elif entity_lower == "product":
            attrs += [
                {"name": "name", "data_type": "string", "required": True, "description": "Product name"},
                {"name": "price", "data_type": "number", "required": True, "description": "Product price"},
                {"name": "description", "data_type": "string", "required": False, "description": "Product description"},
                {"name": "stock", "data_type": "number", "required": False, "description": "Stock quantity"},
            ]
        elif entity_lower == "order":
            attrs += [
                {"name": "user_id", "data_type": "reference", "required": True, "description": "Owning user"},
                {"name": "status", "data_type": "string", "required": True, "description": "Order status"},
                {"name": "total", "data_type": "number", "required": True, "description": "Total amount"},
            ]
        elif entity_lower == "subscription":
            attrs += [
                {"name": "user_id", "data_type": "reference", "required": True, "description": "Subscribed user"},
                {"name": "plan", "data_type": "string", "required": True, "description": "Subscription plan"},
                {"name": "status", "data_type": "string", "required": True, "description": "Active/cancelled"},
            ]
        else:
            attrs += [
                {"name": "name", "data_type": "string", "required": True, "description": f"{entity} name"},
                {"name": "description", "data_type": "string", "required": False, "description": f"{entity} description"},
                {"name": "user_id", "data_type": "reference", "required": False, "description": "Owning user"},
            ]

        relationships: list[str] = []
        if entity_lower != "user":
            relationships.append(f"{entity} belongs to User")

        entities.append({
            "name": entity,
            "description": f"Core domain entity: {entity}",
            "attributes": attrs,
            "relationships": relationships,
        })

    # Flows
    flows: list[dict] = [
        {
            "name": "User Registration",
            "description": "New user creates an account.",
            "trigger": "User visits /register",
            "steps": [
                {"step": 1, "actor": "user", "action": "Navigates to /register", "page": "/register", "result": "Registration form displayed"},
                {"step": 2, "actor": "user", "action": "Fills in email and password", "page": "/register", "result": "Form data captured"},
                {"step": 3, "actor": "system", "action": "Validates and creates user account", "page": "/register", "result": "Account created, redirect to login"},
            ],
        },
        {
            "name": "User Login",
            "description": "Existing user authenticates.",
            "trigger": "User visits /login",
            "steps": [
                {"step": 1, "actor": "user", "action": "Navigates to /login", "page": "/login", "result": "Login form displayed"},
                {"step": 2, "actor": "user", "action": "Enters credentials", "page": "/login", "result": "Credentials submitted"},
                {"step": 3, "actor": "system", "action": "Validates credentials and issues JWT", "page": "/login", "result": "JWT token issued, redirect to /dashboard"},
            ],
        },
    ]

    # Add CRUD flows for each non-user entity
    for entity in intent.entities:
        entity_lower = entity.lower()
        if entity_lower == "user":
            continue
        flows.append({
            "name": f"Manage {entity}",
            "description": f"CRUD operations for {entity} records.",
            "trigger": f"User navigates to /{entity_lower}s",
            "steps": [
                {"step": 1, "actor": "user", "action": f"Views list of {entity}s", "page": f"/{entity_lower}s", "result": "List rendered"},
                {"step": 2, "actor": "user", "action": f"Creates or edits a {entity}", "page": f"/{entity_lower}s/:id", "result": "Record saved"},
                {"step": 3, "actor": "system", "action": "Persists change to database", "page": f"/{entity_lower}s/:id", "result": "Success response returned"},
            ],
        })

    # Roles
    roles: list[dict] = []
    role_names = list(dict.fromkeys([r.lower() for r in intent.roles]))  # deduplicate
    for role in role_names:
        if role == "admin":
            capabilities = [
                "Can view all records across all entities",
                "Can create, edit, and delete any record",
                "Can manage user accounts and roles",
                "Can access analytics and reporting",
                "Can configure system settings",
            ]
            desc = "Administrator with full system access"
        elif role == "user":
            capabilities = [
                "Can view own records",
                "Can create and edit own records",
                "Can manage own profile and settings",
            ]
            desc = "Standard authenticated user"
        else:
            capabilities = [
                f"Can perform {role}-specific operations",
                "Can view own records",
                "Can manage own profile",
            ]
            desc = f"{role.title()} role with domain-specific capabilities"
        roles.append({
            "name": role,
            "description": desc,
            "capabilities": capabilities,
        })

    assumptions = list(intent.assumptions) + [
        "Each entity in the intent maps to a list page and a detail/form page.",
        "LoginPage and DashboardPage are always generated.",
        "Standard CRUD flows are generated for all non-user entities.",
        "Admin role always has full management capabilities.",
        "Analytics pages are restricted to admin role by default.",
    ]

    return {
        "pages": pages,
        "entities": entities,
        "flows": flows,
        "roles": roles,
        "assumptions": assumptions,
    }


def _coerce_design_dict(raw: dict[str, Any], intent: IntentSchema) -> dict[str, Any]:
    """
    Coerce an LLM-produced dict to be safe for SystemDesignSchema validation.
    Injects missing required sub-fields to prevent hard Pydantic errors.
    """
    # Coerce top-level lists
    for key in ("pages", "entities", "flows", "roles", "assumptions"):
        if not isinstance(raw.get(key), list):
            raw[key] = []

    # Ensure pages have required fields
    coerced_pages = []
    for p in raw["pages"]:
        if not isinstance(p, dict):
            continue
        p.setdefault("name", "UnnamedPage")
        p.setdefault("route", "/unnamed")
        p.setdefault("page_type", "other")
        p.setdefault("description", "")
        p.setdefault("allowed_roles", [])
        p.setdefault("requires_auth", False)
        coerced_pages.append(p)
    raw["pages"] = coerced_pages

    # Ensure entities have required fields
    coerced_entities = []
    for e in raw["entities"]:
        if not isinstance(e, dict):
            continue
        e.setdefault("name", "UnnamedEntity")
        e.setdefault("description", "")
        e.setdefault("attributes", [])
        e.setdefault("relationships", [])
        # Coerce attributes
        coerced_attrs = []
        for a in e["attributes"]:
            if not isinstance(a, dict):
                continue
            a.setdefault("name", "field")
            a.setdefault("data_type", "string")
            a.setdefault("required", True)
            a.setdefault("description", "")
            coerced_attrs.append(a)
        e["attributes"] = coerced_attrs
        coerced_entities.append(e)
    raw["entities"] = coerced_entities

    # Ensure flows have required fields
    coerced_flows = []
    for f in raw["flows"]:
        if not isinstance(f, dict):
            continue
        f.setdefault("name", "Unnamed Flow")
        f.setdefault("description", "")
        f.setdefault("trigger", "")
        steps = f.get("steps", [])
        if not isinstance(steps, list) or len(steps) == 0:
            steps = [{"step": 1, "actor": "user", "action": "Performs action", "page": "/", "result": "Done"}]
        coerced_steps = []
        for i, s in enumerate(steps, 1):
            if not isinstance(s, dict):
                continue
            s.setdefault("step", i)
            s.setdefault("actor", "user")
            s.setdefault("action", "Performs action")
            s.setdefault("page", "")
            s.setdefault("result", "")
            coerced_steps.append(s)
        f["steps"] = coerced_steps or [{"step": 1, "actor": "user", "action": "Performs action", "page": "/", "result": "Done"}]
        coerced_flows.append(f)
    raw["flows"] = coerced_flows

    # Ensure roles have required fields
    coerced_roles = []
    for r in raw["roles"]:
        if not isinstance(r, dict):
            continue
        r.setdefault("name", "user")
        r.setdefault("description", "")
        r.setdefault("capabilities", [])
        coerced_roles.append(r)
    raw["roles"] = coerced_roles

    # Ensure mandatory pages exist
    existing_routes = {p.get("route", "") for p in raw["pages"]}
    if "/login" not in existing_routes:
        raw["pages"].insert(0, {
            "name": "Login",
            "route": "/login",
            "page_type": "auth",
            "description": "Login page",
            "allowed_roles": [],
            "requires_auth": False,
        })
    if "/dashboard" not in existing_routes:
        raw["pages"].append({
            "name": "Dashboard",
            "route": "/dashboard",
            "page_type": "dashboard",
            "description": "Main dashboard",
            "allowed_roles": list(intent.roles),
            "requires_auth": True,
        })

    # Ensure mandatory roles exist
    existing_role_names = {r.get("name", "").lower() for r in raw["roles"]}
    for required_role in intent.roles:
        if required_role.lower() not in existing_role_names:
            raw["roles"].append({
                "name": required_role.lower(),
                "description": f"{required_role.title()} role",
                "capabilities": ["Access to own resources"],
            })

    # Ensure at least one entity
    if not raw["entities"]:
        raw["entities"] = [{
            "name": "User",
            "description": "Application user",
            "attributes": [
                {"name": "id", "data_type": "uuid", "required": True, "description": "Primary key"},
                {"name": "email", "data_type": "string", "required": True, "description": "Email"},
            ],
            "relationships": [],
        }]

    # Ensure at least one flow
    if not raw["flows"]:
        raw["flows"] = [{
            "name": "User Login",
            "description": "User authenticates",
            "trigger": "User visits /login",
            "steps": [
                {"step": 1, "actor": "user", "action": "Visits /login", "page": "/login", "result": "Form shown"},
                {"step": 2, "actor": "system", "action": "Validates credentials", "page": "/login", "result": "JWT issued"},
            ],
        }]

    return raw


# ── Public API ────────────────────────────────────────────────────────────────

async def design_system(intent: IntentSchema) -> SystemDesignSchema:
    """
    Stage 2: Produce a high-level architectural blueprint from a validated intent.

    Flow
    ────
      1. Serialize the IntentSchema and send it to the LLM.
      2. Coerce and validate the response against SystemDesignSchema.
      3. On any failure, fall back to the deterministic design builder.

    Returns
    -------
    SystemDesignSchema
        Always returns a valid, validated SystemDesignSchema — never raises.
    """
    logger.info(
        "Stage 2 [system_designer]: intent=%s entities=%d features=%d",
        intent.app_name,
        len(intent.entities),
        len(intent.features),
    )

    user_msg = (
        f"Design the system architecture for this app intent:\n\n"
        f"{intent.model_dump_json(indent=2)}"
    )

    # ── Attempt 1: LLM path ───────────────────────────────────────────────────
    try:
        raw: dict[str, Any] = await call_llm_json(_SYSTEM_PROMPT, user_msg)

        if raw.get("error"):
            raise ValueError(f"LLM error: {raw.get('reason', 'unknown')}")

        raw = _coerce_design_dict(raw, intent)
        design = SystemDesignSchema.model_validate(raw)
        logger.info(
            "Stage 2 [system_designer]: success via LLM — pages=%d entities=%d flows=%d",
            len(design.pages), len(design.entities), len(design.flows),
        )
        return design

    except Exception as exc:
        logger.warning(
            "Stage 2 [system_designer]: LLM path failed (%s). Falling back to deterministic design.",
            exc,
        )

    # ── Fallback: deterministic design ───────────────────────────────────────
    try:
        fallback_raw = _build_fallback_design(intent)
        design = SystemDesignSchema.model_validate(fallback_raw)
        logger.info(
            "Stage 2 [system_designer]: success via fallback — pages=%d entities=%d",
            len(design.pages), len(design.entities),
        )
        return design

    except Exception as exc2:
        logger.error("Stage 2 [system_designer]: fallback also failed (%s). Using minimal design.", exc2)

    # Last-resort: minimal design so Stage 3 can still run
    return SystemDesignSchema(
        pages=[
            PageSchema(
                name="Dashboard",
                route="/dashboard",
                page_type=PageType.dashboard,
                description="Main application dashboard",
                allowed_roles=list(intent.roles),
                requires_auth=True,
            ),
            PageSchema(
                name="Login",
                route="/login",
                page_type=PageType.auth,
                description="Authentication page",
                allowed_roles=[],
                requires_auth=False,
            ),
        ],
        entities=[
            EntitySchema(
                name="User",
                description="Application user entity",
                attributes=[
                    EntityAttribute(name="id", data_type="uuid", required=True),
                    EntityAttribute(name="email", data_type="string", required=True),
                ],
            ),
        ],
        flows=[
            FlowSchema(
                name="User Login",
                description="User authenticates into the system",
                trigger="User navigates to /login",
                steps=[
                    FlowStep(step=1, actor="user", action="Enters credentials", page="/login", result="JWT issued"),
                ],
            )
        ],
        roles=[
            RoleSchema(name=r, description=f"{r.title()} role", capabilities=["Access resources"])
            for r in intent.roles
        ],
        assumptions=["Emergency minimal design — LLM and fallback both failed."],
    )
