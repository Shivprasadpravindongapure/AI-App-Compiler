"""
pipeline/intent_extractor.py
─────────────────────────────
Stage 1 — Intent Extraction

Converts a raw natural-language app prompt into a validated IntentSchema.

Responsibilities
────────────────
  1. Send the prompt to the LLM with a strict JSON-schema-aware system prompt.
  2. Parse and validate the response against IntentSchema (Pydantic v2).
  3. Apply post-processing rules (inject default roles, flag auth/payments/analytics).
  4. On any LLM or parse failure, fall back to a deterministic keyword-based
     extractor so the pipeline always keeps moving.

Public API
──────────
  extract_intent(user_prompt: str) -> IntentSchema
"""

from __future__ import annotations

import json
import logging
import re
from typing import Any

from schemas import IntentSchema, AppType
from services.llm_client import call_llm_json, extract_json

logger = logging.getLogger(__name__)

# ── System prompt ─────────────────────────────────────────────────────────────

_SYSTEM_PROMPT = """
You are the intent extraction stage of an AI app compiler.
Extract only high-level product intent from the user prompt.
Do not design UI, API, or DB yet.
Return valid JSON only matching the IntentSchema.

The JSON must have EXACTLY these keys:
{
  "app_name":    string  — short, human-readable application name,
  "app_type":    one of [ecommerce, saas, social, marketplace, productivity,
                          analytics, education, healthcare, fintech, logistics,
                          entertainment, other],
  "description": string  — one paragraph summary,
  "features":   [string] — at least one distinct user-facing capability,
  "entities":   [string] — core data objects the app manages (e.g. User, Product),
  "roles":      [string] — user actor types (e.g. user, admin, seller, buyer),
  "assumptions":[string] — decisions made for underspecified requirements,
  "ambiguities":[string] — unclear/contradictory aspects needing clarification
}

Rules you must follow:
- If the prompt is vague, add clarifying assumptions to "assumptions".
- If no role is mentioned, still include ["user", "admin"].
- If login/auth is implied anywhere, ensure "authentication" is in "features".
- If payments, premium, or subscription is mentioned, include a payment/subscription feature.
- If analytics or reporting is mentioned, include an analytics feature and "admin" in roles.
- Do NOT invent features not implied by the prompt.
- Do NOT leave required fields empty.
""".strip()


# ── Keyword tables for fallback ───────────────────────────────────────────────

_TYPE_KEYWORDS: dict[str, list[str]] = {
    "ecommerce":    ["shop", "store", "ecommerce", "product", "cart", "checkout", "order", "buy", "sell", "payment"],
    "saas":         ["saas", "subscription", "dashboard", "workspace", "team", "plan", "tier"],
    "social":       ["social", "feed", "post", "follow", "like", "comment", "friend", "community"],
    "marketplace":  ["marketplace", "listing", "seller", "buyer", "bid", "auction", "vendor"],
    "productivity": ["task", "todo", "project", "kanban", "calendar", "note", "reminder", "schedule"],
    "analytics":    ["analytics", "report", "metric", "chart", "insight", "kpi", "tracking", "dashboard"],
    "education":    ["course", "lesson", "quiz", "student", "teacher", "learn", "certification", "grade"],
    "healthcare":   ["patient", "doctor", "appointment", "health", "medical", "clinic", "prescription"],
    "fintech":      ["finance", "bank", "transaction", "wallet", "loan", "invoice", "accounting", "budget"],
    "logistics":    ["delivery", "shipment", "tracking", "driver", "route", "fleet", "warehouse"],
    "entertainment":["movie", "music", "video", "game", "stream", "playlist", "episode"],
}

_FEATURE_KEYWORDS: dict[str, str] = {
    "login":        "User authentication and login",
    "auth":         "User authentication and login",
    "register":     "User registration",
    "signup":       "User registration",
    "payment":      "Payment processing",
    "pay":          "Payment processing",
    "checkout":     "Checkout and payment",
    "premium":      "Premium subscription management",
    "subscription": "Subscription and billing management",
    "analytics":    "Analytics and reporting dashboard",
    "dashboard":    "User dashboard",
    "report":       "Reporting and data export",
    "admin":        "Admin management panel",
    "contact":      "Contact management",
    "profile":      "User profile management",
    "search":       "Search and filtering",
    "notification": "Notifications and alerts",
    "upload":       "File and media upload",
    "chat":         "Real-time messaging",
    "comment":      "Comments and feedback system",
    "review":       "Ratings and reviews",
    "cart":         "Shopping cart",
    "order":        "Order management",
    "inventory":    "Inventory management",
    "booking":      "Booking and scheduling",
    "calendar":     "Calendar and scheduling",
    "map":          "Map and location services",
    "export":       "Data export (CSV/PDF)",
    "import":       "Bulk data import",
    "email":        "Email notifications",
}

_ENTITY_KEYWORDS: dict[str, str] = {
    "user":         "User",
    "product":      "Product",
    "order":        "Order",
    "payment":      "Payment",
    "contact":      "Contact",
    "message":      "Message",
    "post":         "Post",
    "comment":      "Comment",
    "review":       "Review",
    "category":     "Category",
    "subscription": "Subscription",
    "booking":      "Booking",
    "appointment":  "Appointment",
    "course":       "Course",
    "lesson":       "Lesson",
    "student":      "Student",
    "teacher":      "Teacher",
    "task":         "Task",
    "project":      "Project",
    "team":         "Team",
    "invoice":      "Invoice",
    "transaction":  "Transaction",
    "shipment":     "Shipment",
    "driver":       "Driver",
    "report":       "Report",
    "notification": "Notification",
    "file":         "File",
    "cart":         "Cart",
    "cart_item":    "CartItem",
    "inventory":    "Inventory",
    "listing":      "Listing",
    "seller":       "Seller",
    "buyer":        "Buyer",
    "vendor":       "Vendor",
    "admin":        "Admin",
}


# ── Keyword-based fallback extractor ─────────────────────────────────────────

def _extract_intent_from_keywords(user_prompt: str) -> dict[str, Any]:
    """
    Deterministic keyword-based intent extraction used when the LLM fails.
    Returns a raw dict suitable for IntentSchema.model_validate().
    """
    lower = user_prompt.lower()
    words = set(re.findall(r"\b\w+\b", lower))

    # Detect app type by counting keyword matches per category
    type_scores: dict[str, int] = {t: 0 for t in _TYPE_KEYWORDS}
    for app_type, kws in _TYPE_KEYWORDS.items():
        for kw in kws:
            if kw in lower:
                type_scores[app_type] += 1
    best_type = max(type_scores, key=lambda t: type_scores[t])
    if type_scores[best_type] == 0:
        best_type = "other"

    # Derive a simple app name from the prompt (first 5 words, title-cased)
    clean_words = re.sub(r"[^\w\s]", "", user_prompt).split()
    app_name_words = [w for w in clean_words[:5] if len(w) > 2]
    app_name = " ".join(app_name_words[:3]).title() or "My App"

    # Detect features
    features: list[str] = []
    seen_features: set[str] = set()
    for kw, feat in _FEATURE_KEYWORDS.items():
        if kw in lower and feat not in seen_features:
            features.append(feat)
            seen_features.add(feat)

    # Always ensure auth is present if any auth keyword matched
    auth_keywords = {"login", "auth", "register", "signup", "sign up", "sign in", "password"}
    if auth_keywords & words and "User authentication and login" not in seen_features:
        features.insert(0, "User authentication and login")

    # Ensure at least one feature
    if not features:
        features.append(f"{app_name} core functionality")

    # Detect entities
    entities: list[str] = ["User"]  # User is always there
    seen_entities: set[str] = {"User"}
    for kw, entity in _ENTITY_KEYWORDS.items():
        if kw in lower and entity not in seen_entities:
            entities.append(entity)
            seen_entities.add(entity)
    if len(entities) < 2:
        entities.append("Resource")

    # Detect roles
    roles: list[str] = ["user", "admin"]
    role_candidates = {"seller", "buyer", "vendor", "driver", "teacher", "student",
                       "doctor", "patient", "manager", "moderator", "guest"}
    for rc in role_candidates:
        if rc in lower:
            roles.append(rc)

    # Detect analytics → ensure admin role and analytics feature
    if "analytics" in lower or "report" in lower:
        if "admin" not in roles:
            roles.append("admin")
        analytics_feat = "Analytics and reporting dashboard"
        if analytics_feat not in seen_features:
            features.append(analytics_feat)

    # Detect payments/premium → ensure subscription entity/feature
    if any(kw in lower for kw in ("payment", "premium", "subscription", "billing")):
        sub_feat = "Subscription and billing management"
        if sub_feat not in seen_features:
            features.append(sub_feat)
        if "Subscription" not in seen_entities:
            entities.append("Subscription")

    return {
        "app_name": app_name,
        "app_type": best_type,
        "description": (
            f"{app_name} is a {best_type} application. "
            f"Generated from keyword analysis of the user prompt."
        ),
        "features": features,
        "entities": entities,
        "roles": list(dict.fromkeys(roles)),  # deduplicate, preserve order
        "assumptions": [
            "Generated from keyword extraction due to LLM failure.",
            "All assumptions are approximate; human review is recommended.",
        ],
        "ambiguities": [],
    }


# ── Post-processing rules ─────────────────────────────────────────────────────

def _apply_rules(data: dict[str, Any], user_prompt: str) -> dict[str, Any]:
    """
    Apply deterministic business rules to any extracted intent dict
    before Pydantic validation.  Works on both LLM and fallback output.
    """
    lower_prompt = user_prompt.lower()
    data.setdefault("features", [])
    data.setdefault("roles", [])
    data.setdefault("entities", [])
    data.setdefault("assumptions", [])
    data.setdefault("ambiguities", [])

    features_lower = {f.lower() for f in data["features"]}
    roles_lower    = {r.lower() for r in data["roles"]}

    # Rule: default roles
    if not data["roles"]:
        data["roles"] = ["user", "admin"]
        data["assumptions"].append("No roles specified; defaulted to 'user' and 'admin'.")

    # Rule: auth implied → include auth feature
    auth_kws = {"login", "auth", "register", "signup", "sign in", "password", "jwt", "oauth"}
    if any(kw in lower_prompt for kw in auth_kws):
        if not any("auth" in f.lower() or "login" in f.lower() for f in data["features"]):
            data["features"].insert(0, "User authentication and login")
            data["assumptions"].append("Authentication inferred from prompt keywords.")

    # Rule: payments/premium → subscription feature
    payment_kws = {"payment", "premium", "subscription", "billing", "stripe", "paypal"}
    if any(kw in lower_prompt for kw in payment_kws):
        if not any("pay" in f.lower() or "subscri" in f.lower() for f in data["features"]):
            data["features"].append("Payment and subscription management")
            data["assumptions"].append("Payment/subscription inferred from prompt keywords.")

    # Rule: analytics → analytics feature + admin role
    if "analytics" in lower_prompt or "reporting" in lower_prompt:
        if not any("analytic" in f.lower() or "report" in f.lower() for f in data["features"]):
            data["features"].append("Analytics and reporting")
            data["assumptions"].append("Analytics feature inferred from prompt keywords.")
        if "admin" not in {r.lower() for r in data["roles"]}:
            data["roles"].append("admin")
            data["assumptions"].append("Admin role added because analytics was detected.")

    # Rule: fix app_type field name — LLM might return "app_category" instead
    if "app_category" in data and "app_type" not in data:
        data["app_type"] = data.pop("app_category")

    # Normalise app_type to a valid AppType value
    raw_type = str(data.get("app_type", "other")).lower().strip()
    valid_types = {t.value for t in AppType}
    if raw_type not in valid_types:
        # Try to find a close match
        for t in valid_types:
            if t in raw_type or raw_type in t:
                raw_type = t
                break
        else:
            raw_type = "other"
    data["app_type"] = raw_type

    # Ensure entities always has at least "User"
    if "User" not in data["entities"] and "user" not in [e.lower() for e in data["entities"]]:
        data["entities"].insert(0, "User")

    return data


# ── Public API ────────────────────────────────────────────────────────────────

async def extract_intent(user_prompt: str) -> IntentSchema:
    """
    Stage 1: Extract structured intent from a natural-language app prompt.

    Flow
    ────
      1. Call LLM with JSON-schema-aware prompt.
      2. Apply business rules to the raw dict.
      3. Validate against IntentSchema.
      4. On ANY failure, fall back to keyword-based extraction.

    Returns
    -------
    IntentSchema
        Always returns a valid, validated IntentSchema — never raises.
    """
    logger.info("Stage 1 [intent_extractor]: prompt_len=%d", len(user_prompt))

    user_msg = (
        f"Extract the intent from this app idea and return JSON:\n\n"
        f"---\n{user_prompt}\n---"
    )

    # ── Attempt 1: LLM path ───────────────────────────────────────────────────
    try:
        raw: dict[str, Any] = await call_llm_json(_SYSTEM_PROMPT, user_msg)

        # Detect LLM error envelope
        if raw.get("error"):
            raise ValueError(f"LLM returned error: {raw.get('reason', 'unknown')}")

        raw = _apply_rules(raw, user_prompt)
        intent = IntentSchema.model_validate(raw)
        logger.info(
            "Stage 1 [intent_extractor]: success via LLM — app=%s type=%s features=%d",
            intent.app_name, intent.app_type, len(intent.features),
        )
        return intent

    except Exception as exc:
        logger.warning(
            "Stage 1 [intent_extractor]: LLM path failed (%s). "
            "Falling back to keyword extraction.",
            exc,
        )

    # ── Fallback: keyword extraction ──────────────────────────────────────────
    try:
        fallback_raw = _extract_intent_from_keywords(user_prompt)
        fallback_raw = _apply_rules(fallback_raw, user_prompt)
        intent = IntentSchema.model_validate(fallback_raw)
        logger.info(
            "Stage 1 [intent_extractor]: success via keyword fallback — app=%s",
            intent.app_name,
        )
        return intent

    except Exception as exc2:
        logger.error(
            "Stage 1 [intent_extractor]: keyword fallback also failed (%s). "
            "Returning minimal emergency IntentSchema.",
            exc2,
        )
        # Last-resort minimal intent so the pipeline can continue
        return IntentSchema(
            app_name="Unnamed App",
            app_type=AppType.other,
            description="App description could not be extracted from the provided prompt.",
            features=["Core functionality"],
            entities=["User", "Resource"],
            roles=["user", "admin"],
            assumptions=[
                "Emergency fallback intent generated because both LLM and keyword extraction failed.",
                "Please review and refine the prompt.",
            ],
            ambiguities=["The full prompt could not be parsed. Manual clarification required."],
        )
