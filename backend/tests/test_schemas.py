"""
tests/test_schemas.py
──────────────────────
Fast, self-contained schema smoke tests.
No LLM calls — validates Pydantic models only.

Run with:
    cd backend
    python tests/test_schemas.py

Or with pytest:
    pytest tests/test_schemas.py -v
"""

import sys
import os
import json
from pathlib import Path

# Make backend/ importable
sys.path.insert(0, str(Path(__file__).parent.parent))

# ─── Minimal env stubs so config.py does not raise ───────────────────────────
os.environ.setdefault("LLM_PROVIDER", "gemini")
os.environ.setdefault("GEMINI_API_KEY", "test-key")

from pydantic import ValidationError

from schemas import (
    IntentSchema, AppType,
    SystemDesignSchema, PageSchema, PageType, EntitySchema,
    EntityAttribute, FlowSchema, FlowStep, RoleSchema,
    AppConfig, AppInfo,
    UISchema, UIPage, ComponentSchema, LayoutSchema, ApiBinding,
    APISchema, APIEndpoint, HttpMethod,
    RequestField, ResponseField,
    DBSchema, DBTable, DBColumn, DBRelation, ColumnType,
    AuthSchema, Permission, AccessRule,
    BusinessLogicSchema, BusinessRule,
    ValidationResponse, RepairResponse,
    RuntimeSimulation, SimulatedPage, SimulatedAPI,
    SimulatedTable, SimulatedRole,
)
from services.llm_client import extract_json, get_llm_info

PASS = "[PASS]"
FAIL = "[FAIL]"
results: list[tuple[str, bool, str]] = []


def check(name: str, fn):
    try:
        fn()
        results.append((name, True, ""))
        print(f"  {PASS}  {name}")
    except Exception as exc:
        results.append((name, False, str(exc)))
        print(f"  {FAIL}  {name}")
        print(f"       {exc}")


# ═══════════════════════════════════════════════════════════════════════════════
#  Intent Schema
# ═══════════════════════════════════════════════════════════════════════════════

print("\n-- IntentSchema --")

def _intent_valid():
    obj = IntentSchema(
        app_name="CraftShop",
        app_type=AppType.ecommerce,
        description="A marketplace for handmade crafts.",
        features=["Browse products", "Add to cart", "Checkout"],
        entities=["User", "Product", "Order"],
        roles=["buyer", "seller", "admin"],
    )
    assert obj.app_name == "CraftShop"
    assert obj.assumptions == []
    assert obj.ambiguities == []

check("IntentSchema — valid minimal object", _intent_valid)


def _intent_dedup():
    obj = IntentSchema(
        app_name="X",
        app_type=AppType.saas,
        description="desc",
        features=["Login", "login", "LOGIN"],
        entities=["User"],
        roles=["admin"],
    )
    assert len(obj.features) == 1, f"Expected 1 feature, got {obj.features}"

check("IntentSchema — deduplicates features (case-insensitive)", _intent_dedup)


def _intent_no_roles_adds_default():
    obj = IntentSchema(
        app_name="X",
        app_type=AppType.other,
        description="desc",
        features=["F1"],
        entities=["E1"],
        roles=[],
    )
    assert "user" in obj.roles
    assert len(obj.ambiguities) > 0

check("IntentSchema — empty roles triggers default + ambiguity note", _intent_no_roles_adds_default)


def _intent_invalid_type():
    try:
        IntentSchema(
            app_name="X",
            app_type="blockchain",   # not in enum
            description="desc",
            features=["f"],
            entities=["e"],
            roles=["r"],
        )
        assert False, "Should have raised"
    except ValidationError:
        pass

check("IntentSchema — invalid app_type raises ValidationError", _intent_invalid_type)


# ═══════════════════════════════════════════════════════════════════════════════
#  System Design Schema
# ═══════════════════════════════════════════════════════════════════════════════

print("\n-- SystemDesignSchema --")

def _design_valid():
    obj = SystemDesignSchema(
        pages=[PageSchema(name="Home", route="/", description="Landing page")],
        entities=[EntitySchema(name="Product", attributes=[
            EntityAttribute(name="title", data_type="string")
        ])],
        roles=[RoleSchema(name="buyer")],
        flows=[],
    )
    assert len(obj.pages) == 1
    assert obj.flows == []

check("SystemDesignSchema — valid minimal object", _design_valid)


def _design_flow():
    obj = SystemDesignSchema(
        pages=[PageSchema(name="Checkout", route="/checkout", description="Checkout flow")],
        entities=[EntitySchema(name="Order")],
        roles=[RoleSchema(name="buyer")],
        flows=[FlowSchema(
            name="Purchase Flow",
            steps=[FlowStep(step=1, actor="buyer", action="adds item to cart")]
        )],
    )
    assert obj.flows[0].name == "Purchase Flow"

check("SystemDesignSchema — flow with steps", _design_flow)


# ═══════════════════════════════════════════════════════════════════════════════
#  AppConfig (nested)
# ═══════════════════════════════════════════════════════════════════════════════

print("\n-- AppConfig (nested) --")

def _build_minimal_appconfig() -> AppConfig:
    return AppConfig(
        app=AppInfo(name="TestApp"),
        ui_schema=UISchema(pages=[
            UIPage(
                name="Home",
                route="/",
                requires_auth=False,
                allowed_roles=[],
            )
        ]),
        api_schema=APISchema(endpoints=[
            APIEndpoint(
                method=HttpMethod.GET,
                path="/api/products",
                description="List products",
                auth_required=False,
                allowed_roles=[],
            )
        ]),
        db_schema=DBSchema(tables=[
            DBTable(
                name="products",
                columns=[
                    DBColumn(name="id", type=ColumnType.uuid, primary_key=True),
                    DBColumn(name="title", type=ColumnType.string),
                ]
            )
        ]),
        auth_schema=AuthSchema(
            roles=["buyer", "admin"],
            access_rules=[
                AccessRule(role="admin", permissions=["products:manage"]),
            ],
        ),
    )

def _appconfig_valid():
    cfg = _build_minimal_appconfig()
    assert cfg.app.name == "TestApp"
    assert cfg.assumptions == []
    assert cfg.metadata == {}

check("AppConfig — valid minimal object", _appconfig_valid)


def _appconfig_invalid_role_in_page():
    try:
        AppConfig(
            app=AppInfo(name="X"),
            ui_schema=UISchema(pages=[
                UIPage(name="Admin", route="/admin", requires_auth=True, allowed_roles=["superadmin"])
            ]),
            api_schema=APISchema(endpoints=[
                APIEndpoint(method=HttpMethod.GET, path="/api/x",
                            auth_required=True, allowed_roles=["buyer"])
            ]),
            db_schema=DBSchema(tables=[
                DBTable(name="x", columns=[DBColumn(name="id", type=ColumnType.uuid, primary_key=True)])
            ]),
            auth_schema=AuthSchema(roles=["buyer"]),
        )
        assert False, "Should have raised"
    except ValidationError as exc:
        assert "superadmin" in str(exc)

check("AppConfig — page with unknown role raises ValidationError", _appconfig_invalid_role_in_page)


# ── HttpMethod enum ───────────────────────────────────────────────────────────
print("\n-- HttpMethod enum --")

def _http_methods_valid():
    for m in ("GET", "POST", "PUT", "PATCH", "DELETE"):
        ep = APIEndpoint(method=m, path="/x", auth_required=False, allowed_roles=[])
        assert ep.method.value == m

check("HttpMethod — all 5 valid methods accepted", _http_methods_valid)


def _http_method_invalid():
    try:
        APIEndpoint(method="TRACE", path="/x", auth_required=False, allowed_roles=[])
        assert False, "Should have raised"
    except ValidationError:
        pass

check("HttpMethod — invalid method raises ValidationError", _http_method_invalid)


# ── ColumnType enum ───────────────────────────────────────────────────────────
print("\n-- ColumnType enum --")

def _column_types_valid():
    valid_types = ["string", "integer", "boolean", "datetime", "float", "text", "uuid"]
    for t in valid_types:
        col = DBColumn(name="col", type=t, primary_key=False)
        assert col is not None

check("ColumnType — all 7 valid types accepted", _column_types_valid)


def _column_type_invalid():
    try:
        DBColumn(name="col", type="blob", primary_key=False)
        assert False, "Should have raised"
    except ValidationError:
        pass

check("ColumnType — invalid type raises ValidationError", _column_type_invalid)


def _table_no_pk():
    try:
        DBTable(name="nopk", columns=[DBColumn(name="name", type=ColumnType.string)])
        assert False, "Should have raised"
    except ValidationError as exc:
        assert "primary key" in str(exc).lower()

check("DBTable — table without primary key raises ValidationError", _table_no_pk)


# ── Auth Schema ───────────────────────────────────────────────────────────────
print("\n-- AuthSchema --")

def _auth_access_rule_bad_role():
    try:
        AuthSchema(
            roles=["buyer"],
            access_rules=[AccessRule(role="phantom_role", permissions=["x:read"])],
        )
        assert False
    except ValidationError as exc:
        assert "phantom_role" in str(exc)

check("AuthSchema — access_rule with unknown role raises ValidationError", _auth_access_rule_bad_role)


# ── API endpoint auth consistency ─────────────────────────────────────────────
print("\n-- APIEndpoint --")

def _endpoint_auth_no_roles():
    try:
        APIEndpoint(method=HttpMethod.POST, path="/api/x", auth_required=True, allowed_roles=[])
        assert False
    except ValidationError as exc:
        assert "allowed_roles" in str(exc)

check("APIEndpoint — auth_required=True with no roles raises ValidationError", _endpoint_auth_no_roles)


# ── ValidationResponse / RepairResponse / RuntimeSimulation ───────────────────
print("\n-- Pipeline envelope schemas --")

def _validation_response():
    v = ValidationResponse(valid=True, errors=[], warnings=["coverage below 60%"])
    assert v.valid is True
    assert v.error_count == 0
    assert v.has_warnings is True

check("ValidationResponse — valid object with warning", _validation_response)


def _repair_response():
    r = RepairResponse(repaired=False, repair_logs=["Attempt 1: …"], attempts_used=1)
    assert r.repaired is False
    assert r.remaining_errors == []    # defaults to []

check("RepairResponse — defaults remaining_errors to []", _repair_response)


def _runtime_simulation():
    rt = RuntimeSimulation(
        status="success",
        generated_pages=[SimulatedPage(name="Home", route="/")],
        generated_apis=[SimulatedAPI(method="GET", path="/api/products")],
        generated_tables=[SimulatedTable(name="products", column_count=3)],
        generated_roles=[SimulatedRole(name="buyer", permissions=["products:read"])],
        preview={"app_name": "TestApp"},
    )
    assert rt.status == "success"
    assert len(rt.generated_pages) == 1

check("RuntimeSimulation — valid object", _runtime_simulation)


# ── extract_json ──────────────────────────────────────────────────────────────
print("\n-- extract_json (LLM output parser) --")

def _extract_raw_json():
    result = extract_json('{"key": "value", "num": 42}')
    assert result == {"key": "value", "num": 42}

check("extract_json — parses raw JSON", _extract_raw_json)


def _extract_fenced_json():
    text = '```json\n{"app": "test"}\n```'
    result = extract_json(text)
    assert result.get("app") == "test"

check("extract_json — strips ```json fences", _extract_fenced_json)


def _extract_plain_fenced():
    text = '```\n{"x": 1}\n```'
    result = extract_json(text)
    assert result.get("x") == 1

check("extract_json — strips plain ``` fences", _extract_plain_fenced)


def _extract_embedded():
    text = 'Here is the result: {"ok": true} and some trailing text.'
    result = extract_json(text)
    assert result.get("ok") is True

check("extract_json — extracts JSON embedded in prose", _extract_embedded)


def _extract_invalid_returns_error():
    result = extract_json("This is not JSON at all.")
    assert result.get("error") is True
    assert "reason" in result

check("extract_json — invalid input returns error dict (no crash)", _extract_invalid_returns_error)


def _extract_empty_returns_error():
    result = extract_json("")
    assert result.get("error") is True

check("extract_json — empty string returns error dict (no crash)", _extract_empty_returns_error)


# ── get_llm_info ──────────────────────────────────────────────────────────────
print("\n-- LLM diagnostics --")

def _llm_info():
    info = get_llm_info()
    assert "provider" in info
    assert "model" in info
    assert "temperature" in info
    assert info["gemini_key_set"] == "yes"

check("get_llm_info — returns all expected keys", _llm_info)


# ═══════════════════════════════════════════════════════════════════════════════
#  Summary
# ═══════════════════════════════════════════════════════════════════════════════

total   = len(results)
passed  = sum(1 for _, ok, _ in results if ok)
failed  = total - passed

print(f"\n{'='*60}")
print(f"  Results: {passed}/{total} passed", end="")
if failed:
    print(f"  ({failed} FAILED)")
    for name, ok, err in results:
        if not ok:
            print(f"\n    {FAIL} {name}")
            print(f"       {err}")
else:
    print("  -- all green PASS")
print(f"{'='*60}\n")

sys.exit(0 if failed == 0 else 1)
