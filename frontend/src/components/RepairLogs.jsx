/**
 * RepairLogs
 *
 * Props:
 *   repair_logs  string[]  – one entry per repair attempt
 *   repaired     boolean   – true if final validation passed
 */

function parseRepairEntry(log, index) {
  // Heuristic: if the string contains "failed", "error", "could not" → treat as failed attempt
  const lower = log.toLowerCase();
  const isFailed =
    lower.includes('failed') ||
    lower.includes('error') ||
    lower.includes('could not') ||
    lower.includes('unable');

  return { text: log, failed: isFailed, index };
}

function TimelineDot({ failed }) {
  if (failed) {
    return (
      <span className="flex-shrink-0 w-6 h-6 rounded-full bg-red-900/60 border border-red-600/50 flex items-center justify-center">
        <svg className="w-3.5 h-3.5 text-red-400" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.5">
          <line x1="18" y1="6" x2="6" y2="18" />
          <line x1="6" y1="6" x2="18" y2="18" />
        </svg>
      </span>
    );
  }
  return (
    <span className="flex-shrink-0 w-6 h-6 rounded-full bg-green-900/60 border border-green-600/50 flex items-center justify-center">
      <svg className="w-3.5 h-3.5 text-green-400" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.5">
        <polyline points="20 6 9 17 4 12" />
      </svg>
    </span>
  );
}

export default function RepairLogs({ repair_logs, repaired }) {
  const logs = repair_logs ?? [];

  if (logs.length === 0) {
    return (
      <div className="flex flex-col items-center justify-center py-16 text-slate-500 gap-3">
        <svg className="w-10 h-10 opacity-40" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.5">
          <path d="M14.7 6.3a1 1 0 0 0 0 1.4l1.6 1.6a1 1 0 0 0 1.4 0l3.77-3.77a6 6 0 0 1-7.94 7.94l-6.91 6.91a2.12 2.12 0 0 1-3-3l6.91-6.91a6 6 0 0 1 7.94-7.94l-3.76 3.76z" />
        </svg>
        <p className="text-sm">No repairs were needed — config passed on the first attempt.</p>
      </div>
    );
  }

  const entries = logs.map((l, i) => parseRepairEntry(l, i));

  return (
    <div className="space-y-4">
      {/* Header */}
      <div
        className={`flex items-center gap-3 px-4 py-3 rounded-xl border ${
          repaired
            ? 'bg-green-950/30 border-green-700/40'
            : 'bg-red-950/30 border-red-700/40'
        }`}
      >
        {repaired ? (
          <svg className="w-5 h-5 text-green-400 flex-shrink-0" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
            <path d="M22 11.08V12a10 10 0 1 1-5.93-9.14" />
            <polyline points="22 4 12 14.01 9 11.01" />
          </svg>
        ) : (
          <svg className="w-5 h-5 text-red-400 flex-shrink-0" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
            <circle cx="12" cy="12" r="10" />
            <line x1="12" y1="8" x2="12" y2="12" />
            <line x1="12" y1="16" x2="12.01" y2="16" />
          </svg>
        )}
        <div>
          <p className={`text-sm font-semibold ${repaired ? 'text-green-300' : 'text-red-300'}`}>
            Repair {repaired ? 'Successful' : 'Failed'}
          </p>
          <p className="text-xs text-slate-500">
            {logs.length} repair attempt{logs.length !== 1 ? 's' : ''} made
          </p>
        </div>
        <span
          className={`ml-auto px-2.5 py-0.5 rounded-full text-xs font-bold ${
            repaired
              ? 'bg-green-800/60 text-green-300'
              : 'bg-red-800/60 text-red-300'
          }`}
        >
          {logs.length} attempt{logs.length !== 1 ? 's' : ''}
        </span>
      </div>

      {/* Timeline */}
      <ol className="relative space-y-0">
        {entries.map((entry, i) => (
          <li key={i} className="flex gap-0">
            {/* Left column: dot + connector line */}
            <div className="flex flex-col items-center mr-4">
              <TimelineDot failed={entry.failed} />
              {i < entries.length - 1 && (
                <div className="w-px flex-1 bg-slate-700 my-1 min-h-[1rem]" />
              )}
            </div>

            {/* Content */}
            <div className={`flex-1 mb-3 p-3 rounded-lg border text-sm ${
              entry.failed
                ? 'bg-red-950/20 border-red-800/20 text-red-200'
                : 'bg-green-950/20 border-green-800/20 text-green-200'
            }`}>
              <div className="flex items-center gap-2 mb-1">
                <span className={`text-[0.6875rem] font-mono font-bold px-1.5 py-0.5 rounded ${
                  entry.failed
                    ? 'bg-red-900/60 text-red-400'
                    : 'bg-green-900/60 text-green-400'
                }`}>
                  Attempt {entry.index + 1}
                </span>
                {entry.failed && (
                  <span className="text-[0.6875rem] text-red-400/70">failed</span>
                )}
              </div>
              <p className="text-xs leading-relaxed text-slate-300 font-mono whitespace-pre-wrap">
                {entry.text}
              </p>
            </div>
          </li>
        ))}
      </ol>
    </div>
  );
}
