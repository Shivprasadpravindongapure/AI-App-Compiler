"""
evaluation/evaluator.py — Batch evaluator for the AI App Compiler pipeline.

Loads dataset.json, runs every prompt through the full 7-stage pipeline,
and produces a structured report with:

  • Per-prompt: success, latency, repair_attempts, validation_errors, status
  • Aggregate: success_rate, avg_latency, avg_repairs, failure distribution,
               normal vs. edge-case breakdown, validation error averages

Usage
─────
    python evaluator.py                      # run all 20 prompts
    python evaluator.py --ids 1,5,11         # run specific prompt IDs
    python evaluator.py --output report.json # also write custom output path

Output
──────
  • ASCII table printed to stdout (no Unicode box chars — Windows safe)
  • evaluation_report.json written to the same directory
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
import time
from collections import Counter
from pathlib import Path
from typing import Any

# ── Path bootstrap — allow running from evaluation/ OR backend/ ───────────────
sys.path.insert(0, str(Path(__file__).parent.parent))

# ── Pipeline imports ──────────────────────────────────────────────────────────
from pipeline.intent_extractor import extract_intent
from pipeline.system_designer import design_system
from pipeline.schema_generator import generate_schema
from pipeline.refinement_layer import refine
from pipeline.validator import validate
from pipeline.repair_engine import repair
from pipeline.runtime_simulator import simulate
from storage.metrics_store import init_db

# ─────────────────────────────────────────────────────────────────────────────
# Constants
# ─────────────────────────────────────────────────────────────────────────────

DATASET_PATH = Path(__file__).parent / "dataset.json"
REPORT_PATH = Path(__file__).parent / "evaluation_report.json"

_COL_WIDTHS = {
    "id": 4,
    "category": 12,
    "risk": 20,
    "status": 8,
    "latency": 12,
    "repairs": 8,
    "val_errors": 11,
    "prompt": 52,
}


# ─────────────────────────────────────────────────────────────────────────────
# Core evaluation logic
# ─────────────────────────────────────────────────────────────────────────────

async def run_single_evaluation(entry: dict[str, Any]) -> dict[str, Any]:
    """Run the full pipeline for one dataset entry and return a result record.

    Never raises — all exceptions are caught and recorded in the result.

    Parameters
    ----------
    entry:
        One item from dataset.json["prompts"].

    Returns
    -------
    dict with keys:
        id, category, risk, prompt_snippet, status, success,
        latency_ms, repair_attempts, validation_errors_before_repair,
        validation_errors_after_repair, failure_types, error
    """
    prompt_id: int = entry["id"]
    category: str = entry.get("category", "unknown")
    risk: str = entry.get("risk", "normal")
    prompt: str = entry["prompt"]

    result: dict[str, Any] = {
        "id": prompt_id,
        "category": category,
        "risk": risk,
        "prompt_snippet": prompt[:80],
        "status": "error",
        "success": False,
        "latency_ms": 0.0,
        "repair_attempts": 0,
        "validation_errors_before_repair": 0,
        "validation_errors_after_repair": 0,
        "failure_types": [],
        "error": None,
    }

    start = time.perf_counter()
    repair_logs: list[str] = []
    validation_errors_before: int = 0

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
        repair_attempts = 0
        if not report.is_valid:
            config, repair_logs = await repair(config, report)
            repair_attempts = len(repair_logs)
            report = validate(config)  # re-validate after repair

        # Stage 7 – Runtime simulation (validates liveness of the config)
        simulate(config)

        # ── Extract failure types from remaining errors ────────────────────
        failure_types: list[str] = []
        for err in report.errors:
            if "]" in err:
                code = err.split("]")[0].replace("[", "").strip()
                failure_types.append(code)
            else:
                failure_types.append("unknown")

        result.update({
            "status": "success" if report.is_valid else "failed",
            "success": report.is_valid,
            "repair_attempts": repair_attempts,
            "validation_errors_before_repair": validation_errors_before,
            "validation_errors_after_repair": len(report.errors),
            "failure_types": failure_types,
        })

    except Exception as exc:  # noqa: BLE001
        result.update({
            "status": "error",
            "success": False,
            "failure_types": [type(exc).__name__],
            "error": str(exc),
        })

    result["latency_ms"] = round((time.perf_counter() - start) * 1000, 2)
    return result


async def run_full_evaluation(
    ids: list[int] | None = None,
) -> dict[str, Any]:
    """Load dataset.json, evaluate every prompt, compute aggregate metrics.

    Parameters
    ----------
    ids:
        Optional list of prompt IDs to evaluate.  If None, all 20 are run.

    Returns
    -------
    {"summary": {...}, "results": [...]}
    """
    # ── Load dataset ──────────────────────────────────────────────────────────
    raw = json.loads(DATASET_PATH.read_text(encoding="utf-8"))
    prompts: list[dict[str, Any]] = raw["prompts"]
    if ids:
        prompts = [p for p in prompts if p["id"] in ids]

    # ── Init DB so pipeline can persist its own metrics if needed ─────────────
    try:
        await init_db()
    except Exception:  # noqa: BLE001
        pass  # evaluation can proceed without DB

    total = len(prompts)
    results: list[dict[str, Any]] = []

    print(f"\nAI App Compiler — Evaluation Run")
    print(f"Running {total} prompt(s) ...\n")

    for i, entry in enumerate(prompts, start=1):
        print(f"  [{i:2d}/{total}] ID={entry['id']}  {entry['category']:12}  {entry['prompt'][:60]} ...", flush=True)
        result = await run_single_evaluation(entry)
        results.append(result)
        status_label = "OK " if result["success"] else "FAIL"
        print(
            f"         -> [{status_label}]  "
            f"latency={result['latency_ms']:.0f}ms  "
            f"repairs={result['repair_attempts']}  "
            f"val_errors_before={result['validation_errors_before_repair']}",
            flush=True,
        )

    # ── Aggregate metrics ─────────────────────────────────────────────────────
    success_count = sum(1 for r in results if r["success"])
    failed_count = total - success_count
    success_rate = round(success_count / max(total, 1) * 100, 2)

    avg_latency = round(
        sum(r["latency_ms"] for r in results) / max(total, 1), 2
    )
    avg_repairs = round(
        sum(r["repair_attempts"] for r in results) / max(total, 1), 3
    )
    val_errors_before_avg = round(
        sum(r["validation_errors_before_repair"] for r in results) / max(total, 1), 3
    )
    val_errors_after_avg = round(
        sum(r["validation_errors_after_repair"] for r in results) / max(total, 1), 3
    )

    # Status distribution
    status_dist: dict[str, int] = {}
    for r in results:
        status_dist[r["status"]] = status_dist.get(r["status"], 0) + 1

    # Common failure types
    failure_counter: Counter[str] = Counter()
    for r in results:
        if not r["success"]:
            for ft in r["failure_types"]:
                failure_counter[ft] += 1

    # Category-level success rates
    normal_results = [r for r in results if r["category"] == "normal"]
    edge_results = [r for r in results if r["category"] == "edge_case"]

    normal_success_rate = round(
        sum(1 for r in normal_results if r["success"]) / max(len(normal_results), 1) * 100, 2
    )
    edge_success_rate = round(
        sum(1 for r in edge_results if r["success"]) / max(len(edge_results), 1) * 100, 2
    )

    summary: dict[str, Any] = {
        "total_prompts": total,
        "success_count": success_count,
        "failed_count": failed_count,
        "success_rate": success_rate,
        "average_latency_ms": avg_latency,
        "average_repair_attempts": avg_repairs,
        "validation_errors_before_repair_avg": val_errors_before_avg,
        "validation_errors_after_repair_avg": val_errors_after_avg,
        "status_distribution": status_dist,
        "common_failure_types": dict(failure_counter.most_common()),
        "normal_success_rate": normal_success_rate,
        "edge_case_success_rate": edge_success_rate,
    }

    return {"summary": summary, "results": results}


# ─────────────────────────────────────────────────────────────────────────────
# Report output helpers
# ─────────────────────────────────────────────────────────────────────────────

def _pad(text: str, width: int, align: str = "left") -> str:
    """Pad *text* to exactly *width* characters (ASCII, no Unicode)."""
    s = str(text)
    if len(s) > width:
        s = s[: width - 1] + ">"   # truncate with indicator
    if align == "right":
        return s.rjust(width)
    return s.ljust(width)


def print_report(report: dict[str, Any]) -> None:
    """Print a clean ASCII table + summary block to stdout."""
    results: list[dict[str, Any]] = report["results"]
    summary: dict[str, Any] = report["summary"]

    sep = "-" * 130
    header = (
        f"| {_pad('ID', 4)} | {_pad('Category', 12)} | {_pad('Risk', 18)} "
        f"| {_pad('Status', 7)} | {_pad('Latency(ms)', 11)} "
        f"| {_pad('Repairs', 7)} | {_pad('ValErr-Pre', 10)} "
        f"| {_pad('Prompt', 50)} |"
    )

    print("\n" + "=" * 130)
    print("  AI App Compiler -- Evaluation Report")
    print("=" * 130)
    print(sep)
    print(header)
    print(sep)

    for r in results:
        status_str = "SUCCESS" if r["success"] else ("FAILED " if r["status"] == "failed" else "ERROR  ")
        row = (
            f"| {_pad(r['id'], 4, 'right')} "
            f"| {_pad(r['category'], 12)} "
            f"| {_pad(r['risk'], 18)} "
            f"| {_pad(status_str, 7)} "
            f"| {_pad(r['latency_ms'], 11, 'right')} "
            f"| {_pad(r['repair_attempts'], 7, 'right')} "
            f"| {_pad(r['validation_errors_before_repair'], 10, 'right')} "
            f"| {_pad(r['prompt_snippet'], 50)} |"
        )
        print(row)

    print(sep)

    # ── Summary block ─────────────────────────────────────────────────────────
    print("\n  SUMMARY")
    print("  " + "-" * 60)
    print(f"  Total prompts         : {summary['total_prompts']}")
    print(f"  Successful            : {summary['success_count']}")
    print(f"  Failed / Errored      : {summary['failed_count']}")
    print(f"  Overall success rate  : {summary['success_rate']:.1f}%")
    print(f"  Normal success rate   : {summary['normal_success_rate']:.1f}%")
    print(f"  Edge-case success rate: {summary['edge_case_success_rate']:.1f}%")
    print(f"  Avg latency (ms)      : {summary['average_latency_ms']:.1f}")
    print(f"  Avg repair attempts   : {summary['average_repair_attempts']:.3f}")
    print(f"  Avg val errors before : {summary['validation_errors_before_repair_avg']:.3f}")
    print(f"  Avg val errors after  : {summary['validation_errors_after_repair_avg']:.3f}")

    print("\n  Status distribution:")
    for status, cnt in summary["status_distribution"].items():
        print(f"    {status:12} : {cnt}")

    if summary["common_failure_types"]:
        print("\n  Most common failure types:")
        for ftype, cnt in list(summary["common_failure_types"].items())[:10]:
            print(f"    {ftype:20} : {cnt}")

    print()


def save_report(report: dict[str, Any], path: Path | None = None) -> None:
    """Serialise *report* as pretty-printed JSON to *path* (default: REPORT_PATH)."""
    target = path or REPORT_PATH
    target.write_text(
        json.dumps(report, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )


# ─────────────────────────────────────────────────────────────────────────────
# CLI entry-point
# ─────────────────────────────────────────────────────────────────────────────

def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="AI App Compiler — batch evaluation runner",
        formatter_class=argparse.RawTextHelpFormatter,
    )
    parser.add_argument(
        "--ids",
        type=str,
        default=None,
        help="Comma-separated list of prompt IDs to run, e.g. --ids 1,5,11",
    )
    parser.add_argument(
        "--output",
        type=str,
        default=None,
        help="Custom output path for the JSON report (default: evaluation_report.json)",
    )
    return parser.parse_args()


if __name__ == "__main__":
    args = _parse_args()

    ids: list[int] | None = None
    if args.ids:
        try:
            ids = [int(x.strip()) for x in args.ids.split(",") if x.strip()]
        except ValueError as exc:
            print(f"ERROR: --ids must be comma-separated integers. Got: {args.ids!r}")
            sys.exit(1)

    output_path: Path | None = Path(args.output) if args.output else None

    # Run evaluation
    report = asyncio.run(run_full_evaluation(ids=ids))

    # Print to terminal
    print_report(report)

    # Save report
    save_report(report, path=output_path)
    saved_path = output_path or REPORT_PATH
    print(f"Report saved to {saved_path}")
