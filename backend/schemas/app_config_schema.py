"""
schemas/app_config_schema.py
──────────────────────────────
Stage 3 output: the canonical, fully-validated application configuration.

This is the single source of truth that:
  • Powers the runtime simulator
  • Gets stored in the database
  • Gets returned to the frontend
  • Must pass all 10 validation rules before being accepted

Structure
─────────
AppConfig
├── app            – identity & meta
├── ui_schema      – pages, components, layouts, api_bindings
├── api_schema     – REST endpoints with typed request/response
├── db_schema      – tables, columns, relations
├── auth_schema    – roles, permissions, access_rules
├── business_logic – rules / conditions / actions
├── assumptions    – merged from all pipeline stages
└── metadata       – compiler provenance

Strict enum constraints
  • HTTP methods: GET | POST | PUT | PATCH | DELETE
  • Column types:  string | integer | boolean | datetime | float | text | uuid
"""

from __future__ import annotations

from enum import Enum
from typing import Annotated, Any, Optional

from pydantic import BaseModel, Field, field_validator, model_validator


# ═══════════════════════════════════════════════════════════════════════════════
#  Shared primitives
# ═══════════════════════════════════════════════════════════════════════════════

NonEmptyStr = Annotated[str, Field(min_length=1)]


def _coerce_list(v: object) -> list:
    """Utility: ensure a field is always a list, never None."""
    if v is None:
        return []
    if isinstance(v, str):
        return [v] if v.strip() else []
    return v if isinstance(v, list) else []


# ── Closed enumerations ───────────────────────────────────────────────────────

class HttpMethod(str, Enum):
    """Allowed HTTP verbs.  Any other value raises a validation error."""
    GET    = "GET"
    POST   = "POST"
    PUT    = "PUT"
    PATCH  = "PATCH"
    DELETE = "DELETE"


class ColumnType(str, Enum):
    """Allowed SQLite/relational column types."""
    string   = "string"
    integer  = "integer"
    boolean  = "boolean"
    datetime = "datetime"
    float_   = "float"
    text     = "text"
    uuid     = "uuid"

    # Allow the LLM to write "float" without the trailing underscore
    @classmethod
    def _missing_(cls, value: object) -> Optional["ColumnType"]:
        if isinstance(value, str) and value.lower() == "float":
            return cls.float_
        return None


# ═══════════════════════════════════════════════════════════════════════════════
#  UI Schema
# ═══════════════════════════════════════════════════════════════════════════════

class ApiBinding(BaseModel):
    """Maps a UI component action to a backend API endpoint."""

    model_config = {"str_strip_whitespace": True}

    component: NonEmptyStr = Field(..., description="Component name that triggers the call.")
    endpoint_path: NonEmptyStr = Field(..., description="API path being called (e.g. '/api/products').")
    method: HttpMethod = Field(..., description="HTTP method of the bound endpoint.")
    trigger: str = Field(default="", description="UI event that triggers the call (e.g. 'onSubmit').")


class ComponentSchema(BaseModel):
    """A reusable or page-level UI component."""

    model_config = {"str_strip_whitespace": True}

    name: NonEmptyStr = Field(..., description="Component name in PascalCase (e.g. 'ProductCard').")
    component_type: str = Field(
        default="generic",
        description="Type hint (e.g. 'form', 'table', 'card', 'modal', 'chart', 'nav').",
    )
    props: list[NonEmptyStr] = Field(
        default_factory=list,
        description="Expected props / inputs (e.g. 'productId', 'onAddToCart').",
    )
    description: str = Field(default="")

    @field_validator("props", mode="before")
    @classmethod
    def coerce(cls, v: object) -> list:
        return _coerce_list(v)


class LayoutSchema(BaseModel):
    """Describes the visual arrangement of components on a page."""

    model_config = {"str_strip_whitespace": True}

    name: NonEmptyStr = Field(..., description="Layout name (e.g. 'DashboardLayout', 'AuthLayout').")
    structure: str = Field(
        default="",
        description="Free-text structural description (e.g. 'sidebar + main content area').",
    )
    shared_components: list[NonEmptyStr] = Field(
        default_factory=list,
        description="Components shared across all pages using this layout (e.g. 'Navbar', 'Footer').",
    )

    @field_validator("shared_components", mode="before")
    @classmethod
    def coerce(cls, v: object) -> list:
        return _coerce_list(v)


class UIPage(BaseModel):
    """A fully specified UI page with components, layout, and API bindings."""

    model_config = {"str_strip_whitespace": True}

    name: NonEmptyStr = Field(..., description="Human-readable page name.")
    route: NonEmptyStr = Field(..., description="URL route (e.g. '/dashboard', '/products/:id').")
    layout: str = Field(default="", description="Layout name applied to this page.")
    description: str = Field(default="")
    requires_auth: bool = Field(default=False)
    allowed_roles: list[NonEmptyStr] = Field(
        default_factory=list,
        description="Roles allowed to access this page. Empty = public.",
    )
    components: list[NonEmptyStr] = Field(
        default_factory=list,
        description="Component names rendered on this page.",
    )
    api_bindings: list[ApiBinding] = Field(
        default_factory=list,
        description="API calls made from components on this page.",
    )

    @field_validator("allowed_roles", "components", mode="before")
    @classmethod
    def coerce_str_list(cls, v: object) -> list:
        return _coerce_list(v)

    @field_validator("api_bindings", mode="before")
    @classmethod
    def coerce_obj_list(cls, v: object) -> list:
        return v if isinstance(v, list) else []


class UISchema(BaseModel):
    """Complete UI specification: all pages, shared components, and layouts."""

    model_config = {"str_strip_whitespace": True}

    pages: list[UIPage] = Field(default_factory=list, min_length=1)
    components: list[ComponentSchema] = Field(default_factory=list)
    layouts: list[LayoutSchema] = Field(default_factory=list)

    @field_validator("pages", "components", "layouts", mode="before")
    @classmethod
    def coerce(cls, v: object) -> list:
        return v if isinstance(v, list) else []


# ═══════════════════════════════════════════════════════════════════════════════
#  API Schema
# ═══════════════════════════════════════════════════════════════════════════════

class RequestField(BaseModel):
    """One field in an API request body or query string."""

    model_config = {"str_strip_whitespace": True}

    name: NonEmptyStr
    field_type: str = Field(default="string", description="Data type (e.g. string, integer, boolean).")
    required: bool = Field(default=True)
    description: str = Field(default="")


class ResponseField(BaseModel):
    """One field in an API response body."""

    model_config = {"str_strip_whitespace": True}

    name: NonEmptyStr
    field_type: str = Field(default="string")
    nullable: bool = Field(default=False)
    description: str = Field(default="")


class APIEndpoint(BaseModel):
    """A fully specified REST endpoint."""

    model_config = {"str_strip_whitespace": True}

    method: HttpMethod = Field(
        ...,
        description="HTTP verb.  Must be one of: GET, POST, PUT, PATCH, DELETE.",
    )
    path: NonEmptyStr = Field(
        ...,
        description="URL path (e.g. '/api/products', '/api/orders/:id').",
    )
    description: str = Field(default="", description="What this endpoint does.")
    request_fields: list[RequestField] = Field(
        default_factory=list,
        description="Body / query fields accepted by this endpoint.",
    )
    response_fields: list[ResponseField] = Field(
        default_factory=list,
        description="Fields returned in a successful response.",
    )
    auth_required: bool = Field(default=True)
    allowed_roles: list[NonEmptyStr] = Field(
        default_factory=list,
        description="Roles permitted to call this endpoint. Empty = unrestricted (if auth_required=False).",
    )

    @field_validator("request_fields", "response_fields", mode="before")
    @classmethod
    def coerce_obj_list(cls, v: object) -> list:
        return v if isinstance(v, list) else []

    @field_validator("allowed_roles", mode="before")
    @classmethod
    def coerce_str_list(cls, v: object) -> list:
        return _coerce_list(v)

    @model_validator(mode="after")
    def auth_roles_consistency(self) -> "APIEndpoint":
        """Auth-required endpoints must declare at least one allowed_role."""
        if self.auth_required and not self.allowed_roles:
            raise ValueError(
                f"Endpoint '{self.method} {self.path}' has auth_required=True "
                "but no allowed_roles specified."
            )
        return self


class APISchema(BaseModel):
    """Complete REST API specification."""

    model_config = {"str_strip_whitespace": True}

    endpoints: list[APIEndpoint] = Field(default_factory=list, min_length=1)

    @field_validator("endpoints", mode="before")
    @classmethod
    def coerce(cls, v: object) -> list:
        return v if isinstance(v, list) else []

    @model_validator(mode="after")
    def no_duplicate_method_path(self) -> "APISchema":
        seen: set[str] = set()
        for ep in self.endpoints:
            key = f"{ep.method.value} {ep.path}"
            if key in seen:
                raise ValueError(f"Duplicate API endpoint: {key}")
            seen.add(key)
        return self


# ═══════════════════════════════════════════════════════════════════════════════
#  DB Schema
# ═══════════════════════════════════════════════════════════════════════════════

class DBColumn(BaseModel):
    """One column in a database table."""

    model_config = {"str_strip_whitespace": True}

    name: NonEmptyStr = Field(..., description="Column name in snake_case.")
    type: ColumnType = Field(
        ...,
        description=(
            "Column type.  Must be one of: "
            "string | integer | boolean | datetime | float | text | uuid."
        ),
    )
    required: bool = Field(
        default=True,
        description="False = column is nullable.",
    )
    primary_key: bool = Field(default=False)
    unique: bool = Field(default=False)
    default: Optional[str] = Field(default=None, description="Default value as a string representation.")
    description: str = Field(default="")


class DBRelation(BaseModel):
    """A foreign-key relationship between two tables."""

    model_config = {"str_strip_whitespace": True}

    from_table: NonEmptyStr
    from_column: NonEmptyStr
    to_table: NonEmptyStr
    to_column: NonEmptyStr = Field(default="id")
    relation_type: str = Field(
        default="many_to_one",
        description="Cardinality: one_to_one | one_to_many | many_to_one | many_to_many.",
    )


class DBTable(BaseModel):
    """One database table with its columns and relationships."""

    model_config = {"str_strip_whitespace": True}

    name: NonEmptyStr = Field(..., description="Table name in snake_case.")
    description: str = Field(default="")
    columns: list[DBColumn] = Field(default_factory=list, min_length=1)
    relations: list[DBRelation] = Field(default_factory=list)

    @field_validator("columns", "relations", mode="before")
    @classmethod
    def coerce(cls, v: object) -> list:
        return v if isinstance(v, list) else []

    @model_validator(mode="after")
    def must_have_primary_key(self) -> "DBTable":
        pk_cols = [c for c in self.columns if c.primary_key]
        if len(pk_cols) == 0:
            raise ValueError(f"Table '{self.name}' has no primary key column.")
        if len(pk_cols) > 1:
            names = ", ".join(c.name for c in pk_cols)
            raise ValueError(
                f"Table '{self.name}' has multiple primary key columns: {names}."
            )
        return self


class DBSchema(BaseModel):
    """Complete database schema."""

    model_config = {"str_strip_whitespace": True}

    tables: list[DBTable] = Field(default_factory=list, min_length=1)

    @field_validator("tables", mode="before")
    @classmethod
    def coerce(cls, v: object) -> list:
        return v if isinstance(v, list) else []

    @model_validator(mode="after")
    def no_duplicate_tables(self) -> "DBSchema":
        seen: set[str] = set()
        for t in self.tables:
            if t.name in seen:
                raise ValueError(f"Duplicate table name: '{t.name}'.")
            seen.add(t.name)
        return self


# ═══════════════════════════════════════════════════════════════════════════════
#  Auth Schema
# ═══════════════════════════════════════════════════════════════════════════════

class Permission(BaseModel):
    """A named capability tied to a resource and action."""

    model_config = {"str_strip_whitespace": True}

    name: NonEmptyStr = Field(..., description="e.g. 'products:create', 'orders:read'.")
    resource: NonEmptyStr = Field(..., description="The entity / resource name.")
    action: NonEmptyStr = Field(
        ...,
        description="CRUD action: create | read | update | delete | list | manage.",
    )
    description: str = Field(default="")


class AccessRule(BaseModel):
    """Maps a role to a set of named permissions."""

    model_config = {"str_strip_whitespace": True}

    role: NonEmptyStr = Field(..., description="Role name (must match AuthSchema.roles).")
    permissions: list[NonEmptyStr] = Field(
        default_factory=list,
        description="Permission names granted to this role.",
    )
    conditions: list[NonEmptyStr] = Field(
        default_factory=list,
        description="Optional additional conditions (e.g. 'only own resources').",
    )

    @field_validator("permissions", "conditions", mode="before")
    @classmethod
    def coerce(cls, v: object) -> list:
        return _coerce_list(v)


class AuthSchema(BaseModel):
    """Authentication and authorization specification."""

    model_config = {"str_strip_whitespace": True}

    auth_type: str = Field(
        default="jwt",
        description="Authentication mechanism: jwt | session | oauth | none.",
    )
    roles: list[NonEmptyStr] = Field(
        default_factory=list,
        description="All named actor roles in the system.",
        min_length=1,
    )
    permissions: list[Permission] = Field(
        default_factory=list,
        description="All named permissions in the system.",
    )
    access_rules: list[AccessRule] = Field(
        default_factory=list,
        description="Role → permission mappings.",
    )

    @field_validator("roles", mode="before")
    @classmethod
    def coerce_str(cls, v: object) -> list:
        return _coerce_list(v)

    @field_validator("permissions", "access_rules", mode="before")
    @classmethod
    def coerce_obj(cls, v: object) -> list:
        return v if isinstance(v, list) else []

    @model_validator(mode="after")
    def access_rules_role_consistency(self) -> "AuthSchema":
        """Every access_rule.role must exist in self.roles."""
        role_set = {r.lower() for r in self.roles}
        for rule in self.access_rules:
            if rule.role.lower() not in role_set:
                raise ValueError(
                    f"AccessRule references unknown role '{rule.role}'. "
                    f"Known roles: {sorted(self.roles)}"
                )
        return self


# ═══════════════════════════════════════════════════════════════════════════════
#  Business Logic Schema
# ═══════════════════════════════════════════════════════════════════════════════

class BusinessRule(BaseModel):
    """One atomic business rule with its condition and resulting action."""

    model_config = {"str_strip_whitespace": True}

    name: NonEmptyStr = Field(..., description="Short rule identifier (e.g. 'order_stock_check').")
    description: str = Field(default="", description="Plain-English explanation of the rule.")
    conditions: list[NonEmptyStr] = Field(
        default_factory=list,
        description="Triggering conditions (e.g. 'item.quantity < 1').",
    )
    actions: list[NonEmptyStr] = Field(
        default_factory=list,
        description="What happens when conditions are met (e.g. 'reject order with 400 error').",
    )
    applies_to: list[NonEmptyStr] = Field(
        default_factory=list,
        description="Entities or endpoints this rule applies to.",
    )

    @field_validator("conditions", "actions", "applies_to", mode="before")
    @classmethod
    def coerce(cls, v: object) -> list:
        return _coerce_list(v)


class BusinessLogicSchema(BaseModel):
    """All domain-level rules that the generated app must enforce."""

    model_config = {"str_strip_whitespace": True}

    rules: list[BusinessRule] = Field(default_factory=list)

    @field_validator("rules", mode="before")
    @classmethod
    def coerce(cls, v: object) -> list:
        return v if isinstance(v, list) else []


# ═══════════════════════════════════════════════════════════════════════════════
#  App Identity
# ═══════════════════════════════════════════════════════════════════════════════

class AppInfo(BaseModel):
    """Top-level application identity block."""

    model_config = {"str_strip_whitespace": True}

    name: NonEmptyStr
    type: str = Field(default="other")
    description: str = Field(default="")
    version: str = Field(default="1.0.0")
    tech_stack: dict[str, str] = Field(
        default_factory=dict,
        description="e.g. {'frontend': 'React', 'backend': 'FastAPI', 'db': 'SQLite'}",
    )


# ═══════════════════════════════════════════════════════════════════════════════
#  Final AppConfig (canonical pipeline output)
# ═══════════════════════════════════════════════════════════════════════════════

class AppConfig(BaseModel):
    """
    The canonical, fully-validated application configuration.

    This is produced by Stage 3 (schema_generator.py), enriched by Stage 4
    (refinement_layer.py), validated by Stage 5 (validator.py), and optionally
    repaired by Stage 6 (repair_engine.py).

    If this model validates, the application is considered 'compilable'.
    """

    model_config = {"str_strip_whitespace": True}

    app: AppInfo = Field(..., description="Application identity.")
    ui_schema: UISchema = Field(..., description="Pages, components, layouts, API bindings.")
    api_schema: APISchema = Field(..., description="REST endpoints with request/response types.")
    db_schema: DBSchema = Field(..., description="Database tables, columns, and relations.")
    auth_schema: AuthSchema = Field(..., description="Auth type, roles, permissions, access rules.")
    business_logic: BusinessLogicSchema = Field(
        default_factory=BusinessLogicSchema,
        description="Domain business rules.",
    )
    assumptions: list[NonEmptyStr] = Field(
        default_factory=list,
        description="All assumptions collected across all pipeline stages.",
    )
    metadata: dict[str, Any] = Field(
        default_factory=dict,
        description="Compiler provenance: compiled_at, model, provider, stage_times, etc.",
    )

    @field_validator("assumptions", mode="before")
    @classmethod
    def coerce(cls, v: object) -> list:
        return _coerce_list(v)

    @model_validator(mode="after")
    def cross_schema_role_consistency(self) -> "AppConfig":
        """
        Every role referenced in ui_schema pages and api_schema endpoints
        must exist in auth_schema.roles.
        """
        known_roles = {r.lower() for r in self.auth_schema.roles}
        errors: list[str] = []

        for page in self.ui_schema.pages:
            for role in page.allowed_roles:
                if role.lower() not in known_roles:
                    errors.append(
                        f"UI page '{page.name}' references unknown role '{role}'."
                    )

        for ep in self.api_schema.endpoints:
            for role in ep.allowed_roles:
                if role.lower() not in known_roles:
                    errors.append(
                        f"API endpoint '{ep.method} {ep.path}' references unknown role '{role}'."
                    )

        if errors:
            raise ValueError(
                "Cross-schema role consistency failure:\n" + "\n".join(f"  • {e}" for e in errors)
            )
        return self
