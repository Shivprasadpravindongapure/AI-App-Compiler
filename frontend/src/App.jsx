import { useState, useCallback, useEffect } from 'react';
import { generateApp, fetchMetrics } from './api';
import PromptInput from './components/PromptInput';
import JsonViewer from './components/JsonViewer';
import ValidationPanel from './components/ValidationPanel';
import RepairLogs from './components/RepairLogs';
import RuntimePreview from './components/RuntimePreview';
import MetricsPanel from './components/MetricsPanel';

/* ─── Pipeline Stage config ──────────────────────────────────────────────────── */
const STAGES = [
  { key: 'intent',      label: 'Intent Extraction',   color: 'text-sky-400',    dot: 'bg-sky-400' },
  { key: 'design',      label: 'System Design',        color: 'text-purple-400', dot: 'bg-purple-400' },
  { key: 'schema',      label: 'Schema Generation',    color: 'text-green-400',  dot: 'bg-green-400' },
  { key: 'refine',      label: 'Refinement',           color: 'text-teal-400',   dot: 'bg-teal-400' },
  { key: 'validate',    label: 'Validation',           color: 'text-amber-400',  dot: 'bg-amber-400' },
  { key: 'repair',      label: 'Repair',               color: 'text-orange-400', dot: 'bg-orange-400' },
  { key: 'simulate',    label: 'Runtime Simulation',   color: 'text-pink-400',   dot: 'bg-pink-400' },
];

/* ─── Output tabs config ─────────────────────────────────────────────────────── */
const TABS = [
  { key: 'intent',     label: 'Intent',      icon: '🎯' },
  { key: 'design',     label: 'Design',      icon: '🏗' },
  { key: 'config',     label: 'Config',      icon: '⚙️' },
  { key: 'validation', label: 'Validation',  icon: '✅' },
  { key: 'repair',     label: 'Repair',      icon: '🔧' },
  { key: 'runtime',    label: 'Runtime',     icon: '🖥' },
  { key: 'metrics',    label: 'Metrics',     icon: '📊' },
];

/* ─── Helpers ────────────────────────────────────────────────────────────────── */
function PipelineStageBar({ activeStage, completed }) {
  return (
    <div className="flex items-center gap-0 overflow-x-auto py-2">
      {STAGES.map((stage, idx) => {
        const isActive = activeStage === stage.key;
        const isDone = completed.has(stage.key);
        return (
          <div key={stage.key} className="flex items-center flex-shrink-0">
            <div
              className={`stage-item flex items-center gap-1.5 px-2.5 py-1.5 rounded-lg text-xs font-medium
                ${isActive ? `bg-slate-700 ${stage.color} ring-1 ring-current/50` : ''}
                ${isDone ? 'text-slate-400' : ''}
                ${!isActive && !isDone ? 'text-slate-600' : ''}
              `}
            >
              <span
                className={`w-2 h-2 rounded-full flex-shrink-0
                  ${isDone ? 'bg-green-500' : isActive ? stage.dot + ' animate-pulse' : 'bg-slate-700'}
                `}
              />
              <span className="whitespace-nowrap">{stage.label}</span>
            </div>
            {idx < STAGES.length - 1 && (
              <span className="text-slate-700 mx-1 flex-shrink-0">›</span>
            )}
          </div>
        );
      })}
    </div>
  );
}

/* ─── App ────────────────────────────────────────────────────────────────────── */
export default function App() {
  const [loading, setLoading]       = useState(false);
  const [activeStage, setActiveStage] = useState(null);
  const [completedStages, setCompletedStages] = useState(new Set());
  const [result, setResult]         = useState(null);
  const [error, setError]           = useState(null);
  const [metrics, setMetrics]       = useState(null);
  const [activeTab, setActiveTab]   = useState('intent');

  /* Refresh global metrics from the server */
  const refreshMetrics = useCallback(async () => {
    try {
      const m = await fetchMetrics();
      // Backend returns {summary: {...}, recent: [...]}
      // Merge them so MetricsPanel gets all fields
      setMetrics({ ...(m.summary ?? m), recent: m.recent ?? [] });
    } catch {
      /* metrics failure is non-fatal */
    }
  }, []);

  /* Load metrics on mount */
  useEffect(() => {
    refreshMetrics();
  }, [refreshMetrics]);

  /* Simulate stage progression while the real request runs */
  const runStageAnimation = useCallback(() => {
    let idx = 0;
    const completed = new Set();

    const advance = () => {
      if (idx < STAGES.length) {
        setActiveStage(STAGES[idx].key);
        if (idx > 0) {
          completed.add(STAGES[idx - 1].key);
          setCompletedStages(new Set(completed));
        }
        idx++;
      }
    };

    advance();
    const interval = setInterval(advance, 2200);
    return () => clearInterval(interval);
  }, []);

  const handleGenerate = useCallback(async (prompt) => {
    setLoading(true);
    setError(null);
    setResult(null);
    setActiveStage(null);
    setCompletedStages(new Set());

    // Start stage animation
    const stopAnimation = runStageAnimation();

    try {
      const data = await generateApp(prompt);
      stopAnimation();

      // Mark all stages complete
      setCompletedStages(new Set(STAGES.map((s) => s.key)));
      setActiveStage(null);
      setResult(data);

      // Auto-switch to first meaningful tab
      if (data.intent)           setActiveTab('intent');
      else if (data.system_design) setActiveTab('design');
      else if (data.validation_errors?.length) setActiveTab('validation');
      else                        setActiveTab('runtime');

      await refreshMetrics();
    } catch (err) {
      stopAnimation();
      setActiveStage(null);
      setError(err.message ?? 'An unexpected error occurred.');
    } finally {
      setLoading(false);
    }
  }, [runStageAnimation, refreshMetrics]);

  /* Derived validation object for ValidationPanel */
  const validationData = result
    ? {
        valid: result.success && !result.validation_errors?.length,
        errors: result.validation_errors ?? [],
        warnings: result.validation_warnings ?? [],
      }
    : null;

  return (
    <div className="min-h-screen bg-[#0f1117] text-slate-100">
      {/* ── Header ── */}
      <header className="border-b border-slate-800 bg-slate-900/80 backdrop-blur sticky top-0 z-10">
        <div className="max-w-7xl mx-auto px-4 sm:px-6 py-3 flex items-center justify-between gap-4">
          <div className="flex items-center gap-3">
            <div className="w-8 h-8 rounded-lg bg-sky-600 flex items-center justify-center flex-shrink-0">
              <svg className="w-5 h-5 text-white" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
                <polyline points="16 18 22 12 16 6" />
                <polyline points="8 6 2 12 8 18" />
              </svg>
            </div>
            <div>
              <h1 className="text-base font-bold text-slate-100 leading-tight">AI App Compiler</h1>
              <p className="text-[0.625rem] text-slate-500 leading-tight">
                NL → Intent → Design → Schema → Validate → Repair → Simulate
              </p>
            </div>
          </div>

          <div className="flex items-center gap-3 text-xs text-slate-500">
            {result && (
              <span
                className={`flex items-center gap-1.5 px-2.5 py-1 rounded-full font-semibold text-[0.6875rem] border
                  ${result.success
                    ? 'bg-green-950/50 text-green-400 border-green-800/50'
                    : 'bg-red-950/50 text-red-400 border-red-800/50'
                  }`}
              >
                <span className={`w-1.5 h-1.5 rounded-full ${result.success ? 'bg-green-400' : 'bg-red-400'}`} />
                {result.success ? 'Compiled Successfully' : 'Compilation Failed'}
              </span>
            )}
            {metrics && (
              <span className="hidden sm:block text-slate-600">
                {metrics.total_requests ?? 0} total runs · {(((metrics.success_count ?? 0) / Math.max(metrics.total_requests ?? 1, 1)) * 100).toFixed(0)}% success
              </span>
            )}
          </div>
        </div>
      </header>

      {/* ── Main ── */}
      <main className="max-w-7xl mx-auto px-4 sm:px-6 py-6 space-y-5">

        {/* Prompt input */}
        <PromptInput onGenerate={handleGenerate} loading={loading} />

        {/* Pipeline status bar */}
        {(loading || (result && completedStages.size > 0)) && (
          <div className="bg-slate-900/60 border border-slate-800 rounded-xl px-4 py-2">
            <PipelineStageBar
              activeStage={activeStage}
              completed={completedStages}
            />
          </div>
        )}

        {/* Error banner */}
        {error && (
          <div className="flex items-start gap-3 px-4 py-3.5 rounded-xl
                          bg-red-950/50 border border-red-700/50 text-red-300">
            <svg className="w-5 h-5 flex-shrink-0 mt-0.5" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
              <circle cx="12" cy="12" r="10" />
              <line x1="12" y1="8" x2="12" y2="12" />
              <line x1="12" y1="16" x2="12.01" y2="16" />
            </svg>
            <div>
              <p className="text-sm font-semibold">Compilation Error</p>
              <p className="text-xs mt-0.5 text-red-400/80">{error}</p>
            </div>
          </div>
        )}

        {/* Loading skeleton while pipeline is running */}
        {loading && !result && (
          <div className="space-y-3">
            <div className="h-10 bg-slate-800/60 rounded-xl animate-pulse" />
            <div className="h-48 bg-slate-800/40 rounded-xl animate-pulse" />
          </div>
        )}

        {/* Output section */}
        {result && (
          <div className="space-y-4">
            {/* Tab bar */}
            <div className="flex gap-1 border-b border-slate-800 pb-px overflow-x-auto">
              {TABS.map((tab) => {
                const hasBadge =
                  (tab.key === 'validation' && (result.validation_errors?.length > 0)) ||
                  (tab.key === 'repair' && result.repair_logs?.length > 0);

                return (
                  <button
                    key={tab.key}
                    onClick={() => setActiveTab(tab.key)}
                    className={`flex items-center gap-1.5 px-3 py-2 text-xs font-medium rounded-t
                                whitespace-nowrap transition-colors relative flex-shrink-0
                      ${activeTab === tab.key
                        ? 'text-sky-300 border-b-2 border-sky-400 -mb-px bg-slate-800/60'
                        : 'text-slate-400 hover:text-slate-200 hover:bg-slate-800/40'
                      }`}
                  >
                    <span>{tab.icon}</span>
                    {tab.label}
                    {hasBadge && (
                      <span className={`w-1.5 h-1.5 rounded-full flex-shrink-0
                        ${tab.key === 'repair' ? 'bg-amber-400' : 'bg-red-400'}
                      `} />
                    )}
                  </button>
                );
              })}
            </div>

            {/* Tab content */}
            <div className="tab-panel min-h-[320px]">
              {activeTab === 'intent' && (
                <JsonViewer
                  title="Intent Extraction — Stage 1"
                  data={result.intent}
                  colorDot="bg-sky-400"
                />
              )}

              {activeTab === 'design' && (
                <JsonViewer
                  title="System Design — Stage 2"
                  data={result.system_design}
                  colorDot="bg-purple-400"
                />
              )}

              {activeTab === 'config' && (
                <JsonViewer
                  title="App Config — Stages 3–4 (Schema + Refinement)"
                  data={result.app_config}
                  colorDot="bg-green-400"
                />
              )}

              {activeTab === 'validation' && (
                <div className="space-y-4">
                  <ValidationPanel validation={validationData} />
                  {/* Also show raw config for reference if errors */}
                  {validationData?.errors?.length > 0 && result.app_config && (
                    <JsonViewer
                      title="App Config (for inspection)"
                      data={result.app_config}
                      defaultCollapsed
                      colorDot="bg-amber-400"
                    />
                  )}
                </div>
              )}

              {activeTab === 'repair' && (
                <RepairLogs
                  repair_logs={result.repair_logs}
                  repaired={result.success}
                />
              )}

              {activeTab === 'runtime' && (
                <RuntimePreview simulation={result.runtime_preview} />
              )}

              {activeTab === 'metrics' && (
                <MetricsPanel
                  metrics={metrics}
                  runMetrics={result.metrics}
                />
              )}
            </div>
          </div>
        )}

        {/* Empty state */}
        {!loading && !result && !error && (
          <div className="flex flex-col items-center justify-center py-24 text-slate-600 gap-4">
            <svg className="w-16 h-16 opacity-30" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1">
              <rect x="2" y="3" width="20" height="14" rx="2" />
              <path d="M8 21h8M12 17v4" />
              <path d="M6 8h4M6 11h8M6 14h4" />
            </svg>
            <div className="text-center">
              <p className="text-lg font-semibold text-slate-500">Ready to compile</p>
              <p className="text-sm text-slate-600 mt-1">
                Describe your app above and click <span className="text-slate-500 font-medium">Generate</span> to run the 7-stage pipeline.
              </p>
            </div>
          </div>
        )}
      </main>

      {/* ── Footer ── */}
      <footer className="border-t border-slate-800 mt-12 py-4 text-center text-xs text-slate-700">
        AI App Compiler · 7-stage pipeline · Built with React + Tailwind + FastAPI
      </footer>
    </div>
  );
}
