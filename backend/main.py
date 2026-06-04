"""
main.py — FastAPI application entrypoint (v2).

Endpoints
─────────
  GET  /                → root health ping
  POST /generate        → run full AI pipeline
  POST /validate        → validate an AppConfig JSON dict
  POST /simulate        → simulate runtime from an AppConfig JSON dict
  GET  /metrics         → aggregated + recent metrics
  GET  /health          → detailed health check

Architecture
────────────
  • lifespan: validates env config + initialises SQLite on startup
  • CORS: open for all origins in dev (lock down in production)
  • Request IDs: uuid4 per request, stored with metrics
  • Error handling: every endpoint catches exceptions and returns a
    structured JSON error — no raw 500 tracebacks reach the client
  • API keys are never echoed back in any response
"""

from __future__ import annotations

import logging
import time
import uuid
from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from config import (
    CORS_ORIGINS,
    HOST,
    LLM_PROVIDER,
    MODEL_NAME,
    PORT,
    validate_config as validate_env_config,
)
from pipeline.intent_extractor import extract_intent
from pipeline.system_designer import design_system
from pipeline.schema_generator import generate_schema
from pipeline.refinement_layer import refine
from pipeline.validator import validate
from pipeline.repair_engine import repair
from pipeline.runtime_simulator import simulate
from pipeline.orchestrator import router as pipeline_router
from schemas import AppConfig, CompileRequest, ValidationResponse, RuntimeSimulation
from storage.metrics_store import (
    get_recent_metrics,
    get_summary_metrics,
    init_db,
    save_metric,
)

logger = logging.getLogger(__name__)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)


# ─────────────────────────────────────────────────────────────────────────────
# Pipeline helper  (callable from both the /generate endpoint AND the evaluator)
# ─────────────────────────────────────────────────────────────────────────────

async def run_pipeline(prompt: str) -> dict[str, Any]:
    """Execute the full 7-stage compilation pipeline and return a result dict.

    This function is the single canonical entry-point for running the pipeline
    programmatically (used by /generate and by evaluation/evaluator.py).

    Returns a dict that mirrors the CompileResponse schema:
    {
        "success": bool,
        "intent": dict | None,
        "system_design": dict | None,
        "app_config": dict | None,
        "validation_errors": list[str],
        "validation_warnings": list[str],
        "repair_logs": list[str],
        "runtime_preview": dict | None,
        "metrics": {
            "latency_ms": float,
            "repair_attempts": int,
            "validation_errors_before_repair": int,
            "validation_errors_after_repair": int,
        },
        "error": str | None,
    }
    """
    start = time.perf_counter()
    repair_logs: list[str] = []
    validation_errors_before: int = 0
    repair_attempts: int = 0

    try:
        # Stage 1 – Intent extraction
        intent = await extract_intent(prompt)

        # Stage 2 – System design
        design = await design_system(intent)

        # Stage 3 – Schema generation
        config = await generate_schema(intent, design)

        # Stage 4 – Refinement
        config = await refine(config)

        # Stage 5 – Validation
        report = validate(config)
        validation_errors_before = len(report.errors)

        # Stage 6 – Repair (if needed)
        if not report.is_valid:
            config, repair_logs = await repair(config, report)
            repair_attempts = len(repair_logs)
            report = validate(config)  # re-validate after repair

        # Stage 7 – Runtime simulation
        runtime_preview = simulate(config)

        latency_ms = (time.perf_counter() - start) * 1000

        return {
            "success": report.is_valid,
            "intent": intent.model_dump(),
            "system_design": design.model_dump(),
            "app_config": config.model_dump(),
            "validation_errors": report.errors,
            "validation_warnings": [],
            "repair_logs": repair_logs,
            "runtime_preview": runtime_preview,
            "metrics": {
                "latency_ms": round(latency_ms, 2),
                "repair_attempts": repair_attempts,
                "validation_errors_before_repair": validation_errors_before,
                "validation_errors_after_repair": len(report.errors),
            },
            "error": None,
        }

    except Exception as exc:  # noqa: BLE001
        latency_ms = (time.perf_counter() - start) * 1000
        logger.exception("Pipeline error for prompt %.60r: %s", prompt, exc)
        return {
            "success": False,
            "intent": None,
            "system_design": None,
            "app_config": None,
            "validation_errors": [str(exc)],
            "validation_warnings": [],
            "repair_logs": repair_logs,
            "runtime_preview": None,
            "metrics": {
                "latency_ms": round(latency_ms, 2),
                "repair_attempts": repair_attempts,
                "validation_errors_before_repair": validation_errors_before,
                "validation_errors_after_repair": 1,
            },
            "error": str(exc),
        }


# ─────────────────────────────────────────────────────────────────────────────
# Lifespan
# ─────────────────────────────────────────────────────────────────────────────

@asynccontextmanager
async def lifespan(app: FastAPI):  # type: ignore[type-arg]
    """Startup / shutdown lifecycle hook."""
    validate_env_config()
    await init_db()
    logger.info("AI App Compiler backend started (provider=%s)", LLM_PROVIDER)
    yield
    logger.info("AI App Compiler backend shutting down")


# ─────────────────────────────────────────────────────────────────────────────
# App instance
# ─────────────────────────────────────────────────────────────────────────────

app = FastAPI(
    title="AI App Compiler",
    description=(
        "Multi-stage AI pipeline: natural-language prompt → intent extraction → "
        "system design → schema generation → refinement → validation → repair → "
        "runtime simulation."
    ),
    version="1.0.0",
    lifespan=lifespan,
    docs_url="/docs",
    redoc_url="/redoc",
)

# ── CORS ──────────────────────────────────────────────────────────────────────
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],          # open for dev — restrict in production
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# ── Include the legacy /api/* router from orchestrator ────────────────────────
app.include_router(pipeline_router, prefix="/api")


# ─────────────────────────────────────────────────────────────────────────────
# Endpoints
# ─────────────────────────────────────────────────────────────────────────────

@app.get("/", tags=["System"])
async def root() -> dict[str, str]:
    """Root ping — confirms the server is reachable."""
    return {
        "message": "AI App Compiler backend is running",
        "version": "1.0.0",
    }


@app.post("/generate", tags=["Pipeline"])
async def generate(body: CompileRequest) -> JSONResponse:
    """Run the full AI compilation pipeline.

    Body: ``{"prompt": "<natural language description>"}``  (min 5 chars)

    Returns the complete pipeline result including intent, design, config,
    validation errors, repair logs, and a runtime simulation preview.
    """
    request_id = str(uuid.uuid4())
    prompt = body.prompt.strip()

    logger.info("POST /generate  request_id=%s  prompt=%.80r", request_id, prompt)

    result = await run_pipeline(prompt)

    # ── Persist metrics ───────────────────────────────────────────────────────
    metrics = result.get("metrics", {})
    failure_types: list[str] = []
    for err in result.get("validation_errors", []):
        if "]" in err:
            code = err.split("]")[0].replace("[", "").strip()
            failure_types.append(code)

    try:
        await save_metric(
            request_id=request_id,
            prompt=prompt,
            status="success" if result["success"] else "failed",
            latency_ms=metrics.get("latency_ms", 0.0),
            validation_errors_count=metrics.get("validation_errors_before_repair", 0),
            repair_attempts=metrics.get("repair_attempts", 0),
            repair_success=result["success"],
            failure_types=failure_types,
        )
    except Exception as db_exc:  # noqa: BLE001
        logger.warning("Could not persist metric: %s", db_exc)

    result["request_id"] = request_id
    return JSONResponse(content=result, status_code=200 if result["success"] else 422)


@app.post("/validate", tags=["Pipeline"])
async def validate_endpoint(body: dict) -> JSONResponse:  # type: ignore[type-arg]
    """Validate an AppConfig JSON dict.

    Body: any dict that can be parsed as an ``AppConfig``.

    Returns a ``ValidationResponse`` with ``valid``, ``errors``, and
    ``warnings`` fields.
    """
    try:
        config = AppConfig.model_validate(body)
    except Exception as parse_exc:  # noqa: BLE001
        return JSONResponse(
            content={
                "valid": False,
                "errors": [f"Schema parse error: {parse_exc}"],
                "warnings": [],
            },
            status_code=422,
        )

    try:
        report = validate(config)
        response = ValidationResponse(
            valid=report.is_valid,
            errors=report.errors,
            warnings=[],
        )
        return JSONResponse(
            content=response.model_dump(),
            status_code=200 if report.is_valid else 422,
        )
    except Exception as exc:  # noqa: BLE001
        logger.exception("Validation endpoint error: %s", exc)
        return JSONResponse(
            content={
                "valid": False,
                "errors": [f"Validation error: {exc}"],
                "warnings": [],
            },
            status_code=500,
        )


@app.post("/simulate", tags=["Pipeline"])
async def simulate_endpoint(body: dict) -> JSONResponse:  # type: ignore[type-arg]
    """Run the runtime simulation on a compiled AppConfig.

    Body: any dict that can be parsed as an ``AppConfig``.

    Returns a ``RuntimeSimulation`` — pages, APIs, tables, roles, preview.
    """
    try:
        config = AppConfig.model_validate(body)
    except Exception as parse_exc:  # noqa: BLE001
        raise HTTPException(status_code=422, detail=f"Schema parse error: {parse_exc}") from parse_exc

    try:
        preview = simulate(config)
        return JSONResponse(content=preview, status_code=200)
    except Exception as exc:  # noqa: BLE001
        logger.exception("Simulate endpoint error: %s", exc)
        raise HTTPException(status_code=500, detail=f"Simulation failed: {exc}") from exc


@app.get("/metrics", tags=["Observability"])
async def metrics_endpoint() -> JSONResponse:
    """Return aggregated pipeline metrics and the 10 most-recent runs."""
    try:
        summary = await get_summary_metrics()
        recent = await get_recent_metrics(limit=10)
        return JSONResponse(content={"summary": summary, "recent": recent})
    except Exception as exc:  # noqa: BLE001
        logger.exception("Metrics endpoint error: %s", exc)
        raise HTTPException(status_code=500, detail=f"Could not read metrics: {exc}") from exc


@app.get("/health", tags=["System"])
async def health() -> JSONResponse:
    """Detailed health check — confirms DB connectivity and provider config."""
    # Probe DB: try a lightweight SELECT
    db_status = "connected"
    try:
        await get_summary_metrics()
    except Exception as exc:  # noqa: BLE001
        db_status = f"error: {exc}"
        logger.warning("Health check DB probe failed: %s", exc)

    return JSONResponse(
        content={
            "status": "ok",
            "provider": LLM_PROVIDER,
            "model": MODEL_NAME or f"default ({LLM_PROVIDER})",
            "db": db_status,
        }
    )


# ─────────────────────────────────────────────────────────────────────────────
# Dev entry-point
# ─────────────────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    import uvicorn
    uvicorn.run("main:app", host=HOST, port=PORT, reload=True)
