"""
pipeline/orchestrator.py
─────────────────────────
Stage 8 — Master Pipeline Controller + FastAPI Router

Runs all 7 pipeline stages in sequence and exposes three FastAPI endpoints:
  POST /generate   — full pipeline (prompt → compiled app)
  POST /validate   — validate a provided AppConfig dict
  POST /simulate   — run simulation on a provided AppConfig dict

Pipeline stages
───────────────
  1  Intent Extraction   (intent_extractor.extract_intent)
  2  System Design       (system_designer.design_system)
  3  Schema Generation   (schema_generator.generate_app_config)
  4  Refinement          (refinement_layer.refine_config)
  5  Validation          (validator.validate_config)
  6  Repair (if needed)  (repair_engine.repair_config)
  7  Runtime Simulation  (runtime_simulator.simulate_runtime)

Response status values
──────────────────────
  success              valid on first try
  repaired_success     valid after repairs
  clarification_needed intent has ambiguities and failed validation
  failed_validation    repairs exhausted, still invalid
  failed_generation    pipeline crashed at an early stage

Public API
──────────
  run_pipeline(user_prompt: str) -> dict
  router: APIRouter   (FastAPI router with /generate, /validate, /simulate)
"""

from __future__ import annotations

import logging
import time
from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from schemas import (
    AppConfig,
    ValidationResponse,
    RuntimeSimulation,
    IntentSchema,
    SystemDesignSchema,
)
from pipeline.intent_extractor    import extract_intent
from pipeline.system_designer     import design_system
from pipeline.schema_generator    import generate_app_config
from pipeline.refinement_layer    import refine_config
from pipeline.validator           import validate_config
from pipeline.repair_engine       import repair_config
from pipeline.runtime_simulator   import simulate_runtime
from config import MAX_REPAIR_ATTEMPTS, LLM_PROVIDER

logger = logging.getLogger(__name__)

# ── FastAPI Router ────────────────────────────────────────────────────────────

router = APIRouter(tags=["Pipeline"])


# ── Request / Response models ─────────────────────────────────────────────────

class GenerateRequest(BaseModel):
    prompt: str = Field(
        ...,
        min_length=5,
        description="Natural language description of the application to compile.",
        examples=[
            "Build a CRM with contacts, deals, and tasks. Users can log in and manage their contacts.",
            "Create a SaaS analytics platform with premium subscription and admin reporting.",
        ],
    )


class GenerateResponse(BaseModel):
    status: str
    intent: dict[str, Any] | None = None
    system_design: dict[str, Any] | None = None
    app_config: dict[str, Any] | None = None
    validation: dict[str, Any] | None = None
    repair_logs: list[str] = Field(default_factory=list)
    runtime_simulation: dict[str, Any] | None = None
    metrics: dict[str, Any] = Field(default_factory=dict)
    error: str | None = None


class ValidateRequest(BaseModel):
    app_config: dict[str, Any] = Field(..., description="AppConfig dict to validate")


class SimulateRequest(BaseModel):
    app_config: dict[str, Any] = Field(..., description="AppConfig dict to simulate")


# ── Core pipeline function ────────────────────────────────────────────────────

async def run_pipeline(user_prompt: str) -> dict[str, Any]:
    """
    Execute the full 7-stage compilation pipeline.

    Flow
    ────
    1 → extract_intent       (LLM + fallback)
    2 → design_system        (LLM + fallback)
    3 → generate_app_config  (LLM + fallback)
    4 → refine_config        (deterministic)
    5 → validate_config      (deterministic)
    6 → repair_config        (deterministic, up to MAX_REPAIR_ATTEMPTS)
    5'→ validate again       (after repair)
    7 → simulate_runtime     (deterministic)

    Returns a full response dict.  Never raises — all exceptions are caught
    and returned as a 'failed_generation' status dict.
    """
    pipeline_start = time.perf_counter()
    stage_latencies: dict[str, float] = {}
    repair_logs: list[str] = []
    repair_attempts: int = 0

    intent: IntentSchema | None = None
    design: SystemDesignSchema | None = None
    final_config: AppConfig | None = None
    validation_result: ValidationResponse | None = None
    simulation: RuntimeSimulation | None = None
    errors_before_repair: int = 0
    errors_after_repair: int = 0

    def _elapsed_ms(t0: float) -> float:
        return round((time.perf_counter() - t0) * 1000, 2)

    # ── Stage 1: Intent Extraction ────────────────────────────────────────────
    try:
        t0 = time.perf_counter()
        intent = await extract_intent(user_prompt)
        stage_latencies["intent_extraction"] = _elapsed_ms(t0)
        logger.info("Stage 1 complete: %s", intent.app_name)
    except Exception as exc:
        logger.error("Pipeline failed at Stage 1 (intent): %s", exc, exc_info=True)
        return _failed_generation_response(
            stage="intent_extraction",
            error=str(exc),
            total_ms=_elapsed_ms(pipeline_start),
        )

    # ── Stage 2: System Design ────────────────────────────────────────────────
    try:
        t0 = time.perf_counter()
        design = await design_system(intent)
        stage_latencies["system_design"] = _elapsed_ms(t0)
        logger.info("Stage 2 complete: %d pages, %d entities", len(design.pages), len(design.entities))
    except Exception as exc:
        logger.error("Pipeline failed at Stage 2 (design): %s", exc, exc_info=True)
        return _failed_generation_response(
            stage="system_design",
            error=str(exc),
            intent=intent,
            total_ms=_elapsed_ms(pipeline_start),
        )

    # ── Stage 3: Schema Generation ────────────────────────────────────────────
    try:
        t0 = time.perf_counter()
        raw_config = await generate_app_config(intent, design)
        stage_latencies["schema_generation"] = _elapsed_ms(t0)
        logger.info(
            "Stage 3 complete: %d endpoints, %d tables",
            len(raw_config.api_schema.endpoints),
            len(raw_config.db_schema.tables),
        )
    except Exception as exc:
        logger.error("Pipeline failed at Stage 3 (schema_gen): %s", exc, exc_info=True)
        return _failed_generation_response(
            stage="schema_generation",
            error=str(exc),
            intent=intent,
            design=design,
            total_ms=_elapsed_ms(pipeline_start),
        )

    # ── Stage 4: Refinement ───────────────────────────────────────────────────
    try:
        t0 = time.perf_counter()
        refined_config = refine_config(raw_config)
        stage_latencies["refinement"] = _elapsed_ms(t0)
        logger.info("Stage 4 complete (refinement)")
    except Exception as exc:
        logger.warning("Stage 4 (refinement) failed (%s), using unrefined config", exc)
        refined_config = raw_config
        stage_latencies["refinement"] = 0.0

    final_config = refined_config

    # ── Stage 5: Initial Validation ───────────────────────────────────────────
    try:
        t0 = time.perf_counter()
        validation_result = validate_config(final_config)
        stage_latencies["validation_initial"] = _elapsed_ms(t0)
        errors_before_repair = len(validation_result.errors)
        logger.info(
            "Stage 5 complete: valid=%s errors=%d warnings=%d",
            validation_result.valid,
            errors_before_repair,
            len(validation_result.warnings),
        )
    except Exception as exc:
        logger.error("Stage 5 (validation) failed: %s", exc, exc_info=True)
        validation_result = ValidationResponse(
            valid=False,
            errors=[f"Validation process failed: {exc}"],
            warnings=[],
        )
        errors_before_repair = 1

    # ── Stage 6: Repair loop ──────────────────────────────────────────────────
    if not validation_result.valid:
        for attempt in range(1, MAX_REPAIR_ATTEMPTS + 1):
            repair_attempts += 1
            logger.info(
                "Stage 6: repair attempt %d/%d — %d errors to fix",
                attempt, MAX_REPAIR_ATTEMPTS, len(validation_result.errors),
            )

            try:
                t0 = time.perf_counter()
                repair_result = await repair_config(final_config, validation_result)
                stage_latencies[f"repair_attempt_{attempt}"] = _elapsed_ms(t0)
                repair_logs.extend(repair_result.repair_logs)

                if repair_result.repaired_config:
                    # Re-hydrate the AppConfig from the repaired dict
                    try:
                        final_config = AppConfig.model_validate(repair_result.repaired_config)
                    except Exception as rehydrate_exc:
                        logger.warning(
                            "Could not re-hydrate repaired config: %s — keeping previous config",
                            rehydrate_exc,
                        )

                # Re-validate after repair
                t0 = time.perf_counter()
                validation_result = validate_config(final_config)
                stage_latencies[f"validation_after_repair_{attempt}"] = _elapsed_ms(t0)
                logger.info(
                    "Stage 6 attempt %d: valid=%s errors=%d",
                    attempt, validation_result.valid, len(validation_result.errors),
                )

                if validation_result.valid:
                    logger.info("Stage 6: config is valid after %d repair attempt(s)", attempt)
                    break

            except Exception as exc:
                logger.error("Stage 6 repair attempt %d failed: %s", attempt, exc, exc_info=True)
                repair_logs.append(f"Repair attempt {attempt} raised exception: {exc}")

        errors_after_repair = len(validation_result.errors)

    # ── Stage 7: Runtime Simulation ───────────────────────────────────────────
    simulation = None
    if final_config is not None:
        try:
            t0 = time.perf_counter()
            simulation = simulate_runtime(final_config)
            stage_latencies["runtime_simulation"] = _elapsed_ms(t0)
            logger.info("Stage 7 complete: status=%s", simulation.status)
        except Exception as exc:
            logger.error("Stage 7 (simulation) failed: %s", exc, exc_info=True)
            stage_latencies["runtime_simulation"] = 0.0

    # ── Determine pipeline status ─────────────────────────────────────────────
    total_ms = _elapsed_ms(pipeline_start)

    if validation_result is not None and validation_result.valid:
        if repair_attempts == 0:
            status = "success"
        else:
            status = "repaired_success"
    elif intent is not None and intent.ambiguities and repair_attempts > 0:
        status = "clarification_needed"
    elif repair_attempts >= MAX_REPAIR_ATTEMPTS:
        status = "failed_validation"
    else:
        status = "failed_validation"

    logger.info(
        "Pipeline complete — status=%s total_ms=%.2f repair_attempts=%d",
        status, total_ms, repair_attempts,
    )

    return {
        "status": status,
        "intent": intent.model_dump() if intent else None,
        "system_design": design.model_dump() if design else None,
        "app_config": final_config.model_dump() if final_config else None,
        "validation": validation_result.model_dump() if validation_result else None,
        "repair_logs": repair_logs,
        "runtime_simulation": simulation.model_dump() if simulation else None,
        "metrics": {
            "total_latency_ms":               total_ms,
            "stage_latencies":                stage_latencies,
            "repair_attempts":                repair_attempts,
            "validation_errors_before_repair": errors_before_repair,
            "validation_errors_after_repair":  errors_after_repair,
            "llm_provider":                   LLM_PROVIDER,
        },
    }


# ── Private helpers ───────────────────────────────────────────────────────────

def _failed_generation_response(
    stage: str,
    error: str,
    total_ms: float = 0.0,
    intent: IntentSchema | None = None,
    design: SystemDesignSchema | None = None,
) -> dict[str, Any]:
    """Build a 'failed_generation' response dict for early-stage crashes."""
    return {
        "status": "failed_generation",
        "intent": intent.model_dump() if intent else None,
        "system_design": design.model_dump() if design else None,
        "app_config": None,
        "validation": None,
        "repair_logs": [],
        "runtime_simulation": None,
        "metrics": {
            "total_latency_ms": total_ms,
            "stage_latencies": {stage: total_ms},
            "repair_attempts": 0,
            "validation_errors_before_repair": 0,
            "validation_errors_after_repair": 0,
            "llm_provider": LLM_PROVIDER,
            "failed_at_stage": stage,
        },
        "error": error,
    }


# ── FastAPI Endpoints ─────────────────────────────────────────────────────────

@router.post(
    "/generate",
    summary="Full pipeline: NL prompt → compiled app config",
    response_description="Pipeline output with intent, design, config, validation, simulation",
)
async def generate_endpoint(request: GenerateRequest) -> dict[str, Any]:
    """
    Run the full 7-stage compilation pipeline on a natural language prompt.

    Returns a structured dict containing:
      - status: 'success' | 'repaired_success' | 'clarification_needed' | 'failed_validation' | 'failed_generation'
      - intent, system_design, app_config, validation, runtime_simulation
      - repair_logs, metrics
    """
    try:
        result = await run_pipeline(request.prompt)
        return result
    except Exception as exc:
        logger.exception("Unhandled exception in /generate endpoint: %s", exc)
        return _failed_generation_response(
            stage="orchestrator",
            error=f"Unhandled orchestrator exception: {exc}",
        )


@router.post(
    "/validate",
    summary="Validate an existing AppConfig dict",
    response_description="ValidationResponse with errors and warnings",
)
async def validate_endpoint(request: ValidateRequest) -> dict[str, Any]:
    """
    Validate a provided AppConfig dict and return a ValidationResponse.

    Useful for frontend clients that want to check a manually edited config.
    """
    try:
        config = AppConfig.model_validate(request.app_config)
        result = validate_config(config)
        return result.model_dump()
    except Exception as exc:
        logger.warning("/validate endpoint error: %s", exc)
        return ValidationResponse(
            valid=False,
            errors=[f"AppConfig parse/validation failed: {exc}"],
            warnings=[],
        ).model_dump()


@router.post(
    "/simulate",
    summary="Run runtime simulation on an AppConfig dict",
    response_description="RuntimeSimulation with SQL, pages, APIs, roles",
)
async def simulate_endpoint(request: SimulateRequest) -> dict[str, Any]:
    """
    Run Stage 7 (runtime simulation) on a provided AppConfig dict.

    Returns a RuntimeSimulation with SQL DDL, page/API/table/role summaries,
    coverage stats, and navigation structure.
    """
    try:
        config = AppConfig.model_validate(request.app_config)
        simulation = simulate_runtime(config)
        return simulation.model_dump()
    except Exception as exc:
        logger.warning("/simulate endpoint error: %s", exc)
        return RuntimeSimulation(
            status="failure",
            generated_pages=[],
            generated_apis=[],
            generated_tables=[],
            generated_roles=[],
            preview={
                "error": str(exc),
                "summary": {
                    "page_count": 0, "endpoint_count": 0,
                    "table_count": 0, "role_count": 0, "rule_count": 0,
                },
                "coverage": {"total_tables": 0, "covered_by_api": 0, "coverage_pct": 0.0},
            },
        ).model_dump()
