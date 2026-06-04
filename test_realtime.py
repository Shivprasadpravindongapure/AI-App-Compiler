"""
AI App Compiler - Real-Time Output Checker
==========================================
Run:  python test_realtime.py
Or:   python test_realtime.py "your custom prompt here"

Shows every pipeline stage result live with pass/fail indicators.
"""

import sys
import json
import time
import urllib.request
import urllib.error

BASE = "http://localhost:8000"

# ── Default test prompt ───────────────────────────────────────────────────────
DEFAULT_PROMPT = (
    "Build a CRM with login, contacts, deals pipeline, "
    "role-based access for sales reps and managers, "
    "and an admin analytics dashboard."
)

# ── Helpers ──────────────────────────────────────────────────────────────────
def ok(msg):   print(f"  [PASS] {msg}")
def fail(msg): print(f"  [FAIL] {msg}")
def warn(msg): print(f"  [WARN] {msg}")
def info(msg): print(f"       > {msg}")
def head(msg): print(f"\n{'='*60}\n  {msg}\n{'='*60}")
def sep():     print("-" * 60)

# ── POST helper ───────────────────────────────────────────────────────────────
def post(path, body, timeout=180):
    data = json.dumps(body).encode("utf-8")
    req  = urllib.request.Request(
        f"{BASE}{path}", data=data,
        headers={"Content-Type": "application/json"}, method="POST"
    )
    r = urllib.request.urlopen(req, timeout=timeout)
    return json.loads(r.read().decode("utf-8"))

# ── Health check ──────────────────────────────────────────────────────────────
def check_health():
    head("STEP 0: Health Check")
    try:
        r = urllib.request.urlopen(f"{BASE}/health", timeout=5)
        d = json.loads(r.read().decode("utf-8"))
        ok(f"Backend running  provider={d['provider']}  model={d['model']}  db={d['db']}")
        return True
    except Exception as e:
        fail(f"Backend not reachable: {e}")
        print("\n  Make sure the backend is running:")
        print("    cd backend")
        print("    python main.py\n")
        return False

# ── Stage printers ────────────────────────────────────────────────────────────
def print_intent(intent):
    head("STAGE 1: Intent Extraction")
    if not intent:
        fail("Intent is None - Stage 1 failed")
        return
    ok(f"app_name    : {intent.get('app_name', '?')}")
    ok(f"app_type    : {intent.get('app_type', '?')}")
    ok(f"description : {str(intent.get('description',''))[:80]}")

    features = intent.get('features', [])
    ok(f"features ({len(features)}): {', '.join(features[:5])}" +
       (" ..." if len(features) > 5 else ""))

    roles = intent.get('roles', [])
    ok(f"roles ({len(roles)}): {', '.join(roles)}")

    ambig = intent.get('ambiguities', [])
    if ambig:
        warn(f"ambiguities: {', '.join(ambig[:3])}")
    else:
        ok("No ambiguities detected")


def print_design(design):
    head("STAGE 2: System Design")
    if not design:
        warn("system_design is None (deterministic fallback used - not an error)")
        return
    pages    = design.get('pages', [])
    entities = design.get('entities', [])
    flows    = design.get('flows', [])
    roles    = design.get('roles', [])
    ok(f"Pages    : {len(pages)}  - {', '.join(p.get('name','?') for p in pages[:4])}")
    ok(f"Entities : {len(entities)}  - {', '.join(e.get('name','?') for e in entities[:4])}")
    ok(f"Flows    : {len(flows)}  - {', '.join(f.get('name','?') for f in flows[:4])}")
    ok(f"Roles    : {len(roles)}  - {', '.join(r.get('name','?') for r in roles[:4])}")


def print_config(config):
    head("STAGE 3+4: Schema Generation + Refinement")
    if not config:
        fail("app_config is None - generation failed")
        return

    ui   = config.get('ui_schema', {})
    api  = config.get('api_schema', {})
    db   = config.get('db_schema', {})
    auth = config.get('auth_schema', {})
    biz  = config.get('business_logic', {})

    pages     = ui.get('pages', [])
    endpoints = api.get('endpoints', [])
    tables    = db.get('tables', [])
    roles     = auth.get('roles', [])
    rules     = biz.get('rules', [])

    ok(f"Pages      : {len(pages)}")
    for p in pages[:6]:
        auth_flag = "[AUTH]" if p.get('requires_auth') else "[PUBLIC]"
        info(f"{auth_flag} {p.get('route','?'):<30}  roles={p.get('allowed_roles',[])}")

    print()
    ok(f"Endpoints  : {len(endpoints)}")
    for ep in endpoints[:8]:
        method = ep.get('method','GET')
        info(f"{method:<8} {ep.get('path','?'):<35}  auth={ep.get('auth_required')}")

    print()
    ok(f"DB Tables  : {len(tables)}")
    for t in tables:
        cols = t.get('columns', [])
        info(f"{t.get('name','?'):<20}  {len(cols)} cols  "
             f"({', '.join(c.get('name','?') for c in cols[:4])})")

    print()
    ok(f"Auth Roles : {roles}")
    ok(f"Biz Rules  : {len(rules)}")
    tech = config.get('app', {}).get('tech_stack', {})
    ok(f"Tech Stack : {tech}")


def print_validation(errors, warnings):
    head("STAGE 5: Validation")
    if not errors:
        ok(f"PASSED - 0 errors, {len(warnings)} warning(s)")
    else:
        fail(f"FAILED - {len(errors)} error(s)")
        for e in errors[:5]:
            fail(f"  {e}")
    for w in warnings[:3]:
        warn(f"  {w}")


def print_repair(repair_logs):
    head("STAGE 6: Repair Engine")
    if not repair_logs:
        ok("No repairs needed - config was valid on first pass")
    else:
        warn(f"{len(repair_logs)} repair log entries:")
        for log in repair_logs[:6]:
            info(log[:80])


def print_simulation(runtime):
    head("STAGE 7: Runtime Simulation")
    if not runtime:
        fail("runtime_preview is None")
        return

    preview  = runtime.get('preview', {})
    sql      = runtime.get('sql_preview', [])
    pages    = runtime.get('generated_pages', [])
    apis     = runtime.get('generated_apis', [])
    tables   = runtime.get('generated_tables', [])
    roles    = runtime.get('generated_roles', [])
    summary  = preview.get('summary', {})
    coverage = preview.get('coverage', {})

    ok(f"Pages     : {summary.get('page_count', len(pages))}")
    ok(f"Endpoints : {summary.get('endpoint_count', len(apis))}")
    ok(f"Tables    : {summary.get('table_count', len(tables))}")
    ok(f"Roles     : {summary.get('role_count', len(roles))}")

    cov_pct = coverage.get('coverage_pct', 0)
    ok(f"API Coverage : {cov_pct}%  "
       f"({coverage.get('covered_by_api',0)}/{coverage.get('total_tables',0)} tables)")

    sql_stmts = [s for s in sql if 'CREATE TABLE' in s]
    print()
    ok(f"SQL CREATE TABLE statements : {len(sql_stmts)}")
    for stmt in sql_stmts[:3]:
        first_line = stmt.split('\n')[0]
        info(first_line)

    nav = preview.get('navigation', [])
    if nav:
        print()
        ok(f"Navigation map ({len(nav)} routes):")
        for item in nav[:5]:
            roles_str = ', '.join(item.get('roles', ['*']))
            info(f"{item.get('route','?'):<30} roles: [{roles_str}]")

    role_access = preview.get('role_access', {})
    if role_access:
        print()
        ok("Role access map:")
        for role, routes in role_access.items():
            info(f"{role:<12} -> {len(routes)} accessible pages")


def print_metrics(result_metrics):
    head("RUN METRICS")
    if not result_metrics:
        warn("No metrics in response")
        return
    ok(f"Total latency   : {result_metrics.get('latency_ms', 0):.0f} ms")
    ok(f"Repair attempts : {result_metrics.get('repair_attempts', 0)}")
    stage_latencies = result_metrics.get('stage_latencies', {})
    if stage_latencies:
        ok("Per-stage latency breakdown:")
        for stage, ms in stage_latencies.items():
            bar = "#" * min(int(float(ms) / 500), 25)
            info(f"{stage:<25} |{bar:<25}| {float(ms):.0f}ms")


def print_global_metrics():
    head("GLOBAL METRICS (All Runs in DB)")
    try:
        r = urllib.request.urlopen(f"{BASE}/metrics", timeout=5)
        d = json.loads(r.read().decode("utf-8"))
        s = d.get('summary', d)
        ok(f"Total runs     : {s.get('total_requests', 0)}")
        ok(f"Success rate   : {s.get('success_rate', 0):.1f}%")
        ok(f"Avg latency    : {s.get('average_latency_ms', 0):.0f} ms")
        ok(f"Avg repairs    : {s.get('average_repair_attempts', 0):.2f}")

        recent = d.get('recent', [])
        if recent:
            print()
            info(f"Last {min(3,len(recent))} runs:")
            for run in recent[:3]:
                status = run.get('status','?')
                info(f"  [{status:8}]  {run.get('latency_ms',0):.0f}ms  "
                     f"repairs={run.get('repair_attempts',0)}  "
                     f"\"{run.get('prompt_snippet','')[:50]}\"")
    except Exception as e:
        warn(f"Could not fetch global metrics: {e}")


# ── Main ──────────────────────────────────────────────────────────────────────
def main():
    print("\n" + "="*60)
    print("  AI App Compiler - Real-Time Output Checker")
    print("="*60)

    # Pick prompt
    if len(sys.argv) > 1:
        prompt = " ".join(sys.argv[1:])
    else:
        prompt = DEFAULT_PROMPT
        print("\n[NOTE] No prompt given - using default.")
        print('  To use your own: python test_realtime.py "your prompt here"')

    print(f"\nPrompt: \"{prompt[:90]}{'...' if len(prompt)>90 else ''}\"")

    # Health check
    if not check_health():
        sys.exit(1)

    # Run pipeline
    head("PIPELINE: Running all 7 stages...")
    print("  Calling POST /generate  (takes ~15-25 seconds with Gemini)...")
    print("  Please wait...", flush=True)

    start = time.time()
    try:
        result = post("/generate", {"prompt": prompt}, timeout=180)
    except urllib.error.HTTPError as e:
        body = e.read().decode()[:500]
        fail(f"HTTP {e.code}: {body}")
        sys.exit(1)
    except Exception as e:
        fail(f"Request failed: {e}")
        sys.exit(1)

    elapsed = time.time() - start
    success = result.get('success', False)
    print(f"\n  Result  : {'SUCCESS' if success else 'FAILED'}")
    print(f"  Wall time: {elapsed:.1f}s")

    # Print each stage
    print_intent(result.get('intent'))
    print_design(result.get('system_design'))
    print_config(result.get('app_config'))
    print_validation(
        result.get('validation_errors', []),
        result.get('validation_warnings', [])
    )
    print_repair(result.get('repair_logs', []))
    print_simulation(result.get('runtime_preview'))
    print_metrics(result.get('metrics'))
    print_global_metrics()

    # Final verdict
    head("VERDICT: Accuracy Checklist")
    runtime  = result.get('runtime_preview') or {}
    errors   = result.get('validation_errors', [])
    pages    = len(runtime.get('generated_pages', []))
    endpoints= len(runtime.get('generated_apis', []))
    tables   = len(runtime.get('generated_tables', []))
    sql_stmts= len([s for s in runtime.get('sql_preview', []) if 'CREATE TABLE' in s])

    checks = [
        (result.get('success'),              "Pipeline completed successfully"),
        (result.get('intent') is not None,   "Stage 1: Intent extracted"),
        (result.get('app_config') is not None,"Stage 3: App config generated"),
        (len(errors) == 0,                   f"Stage 5: Validation passed (errors={len(errors)})"),
        (pages >= 3,                         f"Stage 7: UI pages generated ({pages} pages)"),
        (endpoints >= 5,                     f"Stage 7: API endpoints generated ({endpoints} endpoints)"),
        (tables >= 2,                        f"Stage 7: DB tables generated ({tables} tables)"),
        (sql_stmts >= 1,                     f"Stage 7: SQL DDL generated ({sql_stmts} CREATE TABLE statements)"),
    ]

    passed = 0
    for is_ok, label in checks:
        if is_ok:
            ok(label)
            passed += 1
        else:
            fail(label)

    print()
    print(f"  SCORE: {passed}/{len(checks)} checks passed")
    print()
    if passed == len(checks):
        print("  *** AI App Compiler is working PERFECTLY! ***\n")
    elif passed >= 6:
        print("  *** MOSTLY WORKING - review failed checks above ***\n")
    else:
        print("  *** ISSUES FOUND - review errors above ***\n")

    # Save full JSON output to file for inspection
    out_file = "last_result.json"
    with open(out_file, "w", encoding="utf-8") as f:
        json.dump(result, f, indent=2, default=str)
    print(f"  Full JSON output saved to: {out_file}")
    print(f"  Open it to inspect the complete pipeline output.\n")


if __name__ == "__main__":
    main()
