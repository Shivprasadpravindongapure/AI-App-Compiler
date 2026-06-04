/**
 * MetricsPanel
 *
 * Props:
 *   metrics     object | null  — from GET /api/metrics
 *   runMetrics  object | null  — from current compile result
 */

function StatCard({ label, value, sub, color = 'text-sky-300' }) {
  return (
    <div className="bg-slate-800/70 border border-slate-700 rounded-xl p-4 flex flex-col gap-1">
      <span className={`text-2xl font-bold tabular-nums ${color}`}>{value}</span>
      <span className="text-xs font-medium text-slate-300">{label}</span>
      {sub && <span className="text-[0.625rem] text-slate-500">{sub}</span>}
    </div>
  );
}

function HBar({ label, value, max, color = 'bg-sky-600' }) {
  const pct = max > 0 ? Math.round((value / max) * 100) : 0;
  return (
    <div className="flex items-center gap-3">
      <span className="text-xs text-slate-400 w-36 flex-shrink-0 truncate" title={label}>
        {label}
      </span>
      <div className="flex-1 bg-slate-700 rounded-full h-2">
        <div
          className={`h-2 rounded-full ${color} progress-bar-fill`}
          style={{ width: `${pct}%` }}
        />
      </div>
      <span className="text-xs tabular-nums text-slate-400 w-6 text-right">{value}</span>
    </div>
  );
}

function StatusRing({ success, failed, repaired }) {
  const total = (success ?? 0) + (failed ?? 0) + (repaired ?? 0);
  if (total === 0) return null;

  const successPct = Math.round(((success ?? 0) / total) * 100);
  const repairedPct = Math.round(((repaired ?? 0) / total) * 100);
  const failedPct = 100 - successPct - repairedPct;

  return (
    <div className="flex flex-col items-center justify-center gap-3">
      {/* Simple CSS ring using conic-gradient */}
      <div
        className="w-28 h-28 rounded-full flex items-center justify-center"
        style={{
          background: `conic-gradient(
            #22c55e 0% ${successPct}%,
            #f59e0b ${successPct}% ${successPct + repairedPct}%,
            #ef4444 ${successPct + repairedPct}% 100%
          )`,
        }}
      >
        <div className="w-20 h-20 rounded-full bg-slate-900 flex items-center justify-center">
          <span className="text-sm font-bold text-slate-200">{total}</span>
          <span className="text-[0.5rem] text-slate-500 ml-0.5">runs</span>
        </div>
      </div>
      <div className="flex gap-4 text-xs">
        <span className="flex items-center gap-1.5 text-green-400">
          <span className="w-2 h-2 rounded-full bg-green-500" />
          Success {successPct}%
        </span>
        <span className="flex items-center gap-1.5 text-amber-400">
          <span className="w-2 h-2 rounded-full bg-amber-500" />
          Repaired {repairedPct}%
        </span>
        <span className="flex items-center gap-1.5 text-red-400">
          <span className="w-2 h-2 rounded-full bg-red-500" />
          Failed {failedPct}%
        </span>
      </div>
    </div>
  );
}

function RecentRunsTable({ runs }) {
  if (!runs?.length) {
    return <p className="text-sm text-slate-500 py-4 text-center">No runs recorded yet.</p>;
  }

  const recent = runs.slice(0, 10);

  return (
    <div className="overflow-auto rounded-lg border border-slate-700">
      <table className="w-full text-xs">
        <thead className="bg-slate-800/80 text-slate-400 uppercase tracking-wide">
          <tr>
            <th className="text-left px-4 py-2.5">#</th>
            <th className="text-left px-4 py-2.5">Status</th>
            <th className="text-right px-4 py-2.5">Latency</th>
            <th className="text-right px-4 py-2.5">Repairs</th>
            <th className="text-left px-4 py-2.5">Prompt</th>
          </tr>
        </thead>
        <tbody className="divide-y divide-slate-700/50">
          {recent.map((run, i) => {
            // Backend fields: status, latency_ms, repair_attempts, prompt_snippet
            const isSuccess = run.status === 'success' || run.status === 'repaired_success';
            const isRepaired = (run.repair_attempts ?? 0) > 0;
            const promptText = run.prompt_snippet ?? run.prompt ?? '';
            return (
              <tr key={run.id ?? i} className="hover:bg-slate-800/40 transition-colors">
                <td className="px-4 py-2.5 font-mono text-slate-500">
                  {run.id ?? (recent.length - i)}
                </td>
                <td className="px-4 py-2.5">
                  <span
                    className={`inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[0.6875rem] font-semibold
                      ${isSuccess && !isRepaired
                        ? 'bg-green-900/50 text-green-300'
                        : isSuccess && isRepaired
                        ? 'bg-amber-900/50 text-amber-300'
                        : 'bg-red-900/50 text-red-300'
                      }`}
                  >
                    <span className={`w-1 h-1 rounded-full ${
                      isSuccess && !isRepaired ? 'bg-green-400' :
                      isSuccess && isRepaired  ? 'bg-amber-400' : 'bg-red-400'
                    }`} />
                    {isSuccess && !isRepaired ? 'Success' : isSuccess ? 'Repaired' : 'Failed'}
                  </span>
                </td>
                <td className="px-4 py-2.5 text-right font-mono text-slate-300 tabular-nums">
                  {run.latency_ms != null ? `${Math.round(run.latency_ms)}ms` : '—'}
                </td>
                <td className="px-4 py-2.5 text-right tabular-nums text-slate-400">
                  {run.repair_attempts ?? 0}
                </td>
                <td className="px-4 py-2.5 text-slate-500 max-w-xs truncate">
                  {promptText ? `"${promptText.slice(0, 60)}${promptText.length > 60 ? '…' : ''}"` : '—'}
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

export default function MetricsPanel({ metrics, runMetrics }) {
  const hasGlobal = !!metrics;
  const hasRun = !!runMetrics;

  if (!hasGlobal && !hasRun) {
    return (
      <div className="flex flex-col items-center justify-center py-16 text-slate-500 gap-3">
        <svg className="w-10 h-10 opacity-40" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.5">
          <line x1="18" y1="20" x2="18" y2="10" />
          <line x1="12" y1="20" x2="12" y2="4" />
          <line x1="6" y1="20" x2="6" y2="14" />
        </svg>
        <p className="text-sm">No metrics yet. Run a compilation to see stats.</p>
      </div>
    );
  }

  // Backend summary: total_requests, success_count, failed_count, average_latency_ms, average_repair_attempts, most_common_failure_types
  const totalRuns = metrics?.total_requests ?? metrics?.total_compilations ?? 0;
  const successCount = metrics?.success_count ?? 0;
  const failedCount = metrics?.failed_count ?? metrics?.failure_count ?? 0;
  const avgLatency = metrics?.average_latency_ms ?? 0;
  const avgRepairs = metrics?.average_repair_attempts ?? metrics?.average_retries ?? 0;
  const failureTypesObj = metrics?.most_common_failure_types ?? metrics?.failure_types ?? {};

  const successRate = totalRuns > 0 ? ((successCount / totalRuns) * 100).toFixed(1) : '—';
  const failureTypes = Object.entries(failureTypesObj);
  const maxFailureCount = Math.max(...failureTypes.map(([, v]) => v), 1);

  return (
    <div className="space-y-6">
      {/* Last run */}
      {hasRun && (
        <section>
          <h3 className="text-sm font-semibold text-slate-300 mb-3 flex items-center gap-2">
            <span className="w-2 h-2 rounded-full bg-sky-400" />
            Last Run
          </h3>
          <div className="grid grid-cols-2 sm:grid-cols-3 gap-3">
            <StatCard
              label="Latency"
              value={runMetrics.latency_ms != null ? `${Math.round(runMetrics.latency_ms)}ms` : '—'}
              color="text-sky-300"
            />
            <StatCard
              label="Repair Attempts"
              value={runMetrics.repair_attempts ?? runMetrics.repair_count ?? runMetrics.retries ?? 0}
              color="text-amber-300"
            />
            <StatCard
              label="Pipeline Stages"
              value="7"
              sub="Intent → Design → Schema → Refine → Validate → Repair → Simulate"
              color="text-purple-300"
            />
          </div>
        </section>
      )}

      {/* Global stats */}
      {hasGlobal && (
        <>
          <section>
            <h3 className="text-sm font-semibold text-slate-300 mb-3 flex items-center gap-2">
              <span className="w-2 h-2 rounded-full bg-green-400" />
              Global Statistics
            </h3>
            <div className="grid grid-cols-2 sm:grid-cols-4 gap-3">
              <StatCard
                label="Total Requests"
                value={totalRuns}
                color="text-slate-200"
              />
              <StatCard
                label="Success Rate"
                value={`${successRate}%`}
                color={parseFloat(successRate) >= 80 ? 'text-green-400' : 'text-amber-400'}
              />
              <StatCard
                label="Avg Latency"
                value={avgLatency != null ? `${Math.round(avgLatency)}ms` : '—'}
                color="text-sky-300"
              />
              <StatCard
                label="Avg Repairs / Run"
                value={avgRepairs.toFixed(1)}
                color="text-amber-300"
              />
            </div>
          </section>

          {/* Status breakdown */}
          <section>
            <h3 className="text-sm font-semibold text-slate-300 mb-3 flex items-center gap-2">
              <span className="w-2 h-2 rounded-full bg-amber-400" />
              Status Breakdown
            </h3>
            <div className="bg-slate-800/50 border border-slate-700 rounded-xl p-5 flex items-center justify-center">
              <StatusRing
                success={successCount}
                failed={failedCount}
                repaired={metrics?.status_breakdown?.repaired_success ?? 0}
              />
            </div>
          </section>

          {/* Common failure types */}
          {failureTypes.length > 0 && (
            <section>
              <h3 className="text-sm font-semibold text-slate-300 mb-3 flex items-center gap-2">
                <span className="w-2 h-2 rounded-full bg-red-400" />
                Common Failure Types
              </h3>
              <div className="bg-slate-800/50 border border-slate-700 rounded-xl p-4 space-y-2.5">
                {failureTypes
                  .sort(([, a], [, b]) => b - a)
                  .map(([label, count]) => (
                    <HBar
                      key={label}
                      label={label}
                      value={count}
                      max={maxFailureCount}
                      color="bg-red-600"
                    />
                  ))}
              </div>
            </section>
          )}

          {/* Recent runs */}
          <section>
            <h3 className="text-sm font-semibold text-slate-300 mb-3 flex items-center gap-2">
              <span className="w-2 h-2 rounded-full bg-purple-400" />
              Recent Runs
            </h3>
            <RecentRunsTable runs={metrics.recent ?? []} />
          </section>
        </>
      )}
    </div>
  );
}
