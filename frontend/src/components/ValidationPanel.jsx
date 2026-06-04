/**
 * ValidationPanel
 *
 * Props:
 *   validation  {
 *     valid: boolean,
 *     errors: string[],      // e.g. "[V1] API endpoint … references unknown role …"
 *     warnings: string[],
 *   } | null
 */

// Parse a validation message into its component parts
function parseMessage(msg) {
  // Pattern: [CODE] rest  OR  plain message
  const ruleMatch = msg.match(/^\[([^\]]+)\]\s*(.*)/s);
  if (!ruleMatch) return { code: null, body: msg };
  return { code: ruleMatch[1], body: ruleMatch[2] };
}

// Map rule code prefix to a color class
function ruleColor(code) {
  if (!code) return 'bg-slate-700 text-slate-300';
  if (code.startsWith('V')) return 'bg-red-900/60 text-red-300 border border-red-700/40';
  if (code.startsWith('W')) return 'bg-amber-900/60 text-amber-300 border border-amber-700/40';
  return 'bg-slate-700 text-slate-300';
}

function RuleBadge({ code }) {
  if (!code) return null;
  return (
    <span
      className={`inline-block px-1.5 py-0.5 rounded text-[0.6875rem] font-mono font-bold flex-shrink-0 ${ruleColor(code)}`}
    >
      {code}
    </span>
  );
}

function ErrorItem({ msg, isWarning }) {
  const { code, body } = parseMessage(msg);
  return (
    <li
      className={`flex gap-3 items-start px-3 py-2.5 rounded-lg border
        ${isWarning
          ? 'bg-amber-950/30 border-amber-800/30'
          : 'bg-red-950/30 border-red-800/30'
        }`}
    >
      {/* Icon */}
      <span className={`mt-0.5 flex-shrink-0 ${isWarning ? 'text-amber-400' : 'text-red-400'}`}>
        {isWarning ? (
          <svg className="w-4 h-4" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
            <path d="M10.29 3.86L1.82 18a2 2 0 0 0 1.71 3h16.94a2 2 0 0 0 1.71-3L13.71 3.86a2 2 0 0 0-3.42 0z" />
            <line x1="12" y1="9" x2="12" y2="13" />
            <line x1="12" y1="17" x2="12.01" y2="17" />
          </svg>
        ) : (
          <svg className="w-4 h-4" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
            <circle cx="12" cy="12" r="10" />
            <line x1="12" y1="8" x2="12" y2="12" />
            <line x1="12" y1="16" x2="12.01" y2="16" />
          </svg>
        )}
      </span>

      <div className="flex flex-col gap-1 min-w-0">
        <div className="flex items-center gap-2 flex-wrap">
          <RuleBadge code={code} />
          <span className={`text-sm ${isWarning ? 'text-amber-200' : 'text-red-200'}`}>
            {body}
          </span>
        </div>
      </div>
    </li>
  );
}

export default function ValidationPanel({ validation }) {
  if (!validation) {
    return (
      <div className="flex flex-col items-center justify-center py-16 text-slate-500 gap-3">
        <svg className="w-10 h-10 opacity-40" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.5">
          <path d="M9 12l2 2 4-4m6 2a9 9 0 1 1-18 0 9 9 0 0 1 18 0z" />
        </svg>
        <p className="text-sm">Run a compilation to see validation results.</p>
      </div>
    );
  }

  const { valid, errors = [], warnings = [] } = validation;
  const hasErrors = errors.length > 0;
  const hasWarnings = warnings.length > 0;

  return (
    <div className="space-y-5">
      {/* Status banner */}
      <div
        className={`flex items-center gap-4 px-5 py-4 rounded-xl border
          ${valid
            ? 'bg-green-950/40 border-green-700/50'
            : 'bg-red-950/40 border-red-700/50'
          }`}
      >
        {valid ? (
          <svg className="w-8 h-8 text-green-400 flex-shrink-0" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
            <path d="M22 11.08V12a10 10 0 1 1-5.93-9.14" />
            <polyline points="22 4 12 14.01 9 11.01" />
          </svg>
        ) : (
          <svg className="w-8 h-8 text-red-400 flex-shrink-0" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
            <circle cx="12" cy="12" r="10" />
            <line x1="15" y1="9" x2="9" y2="15" />
            <line x1="9" y1="9" x2="15" y2="15" />
          </svg>
        )}
        <div>
          <p className={`text-xl font-bold tracking-wide ${valid ? 'text-green-400' : 'text-red-400'}`}>
            {valid ? 'VALID' : 'INVALID'}
          </p>
          <p className="text-sm text-slate-400 mt-0.5">
            {valid
              ? 'All validation rules passed. Config is ready for deployment.'
              : `${errors.length} error${errors.length !== 1 ? 's' : ''} must be resolved before deployment.`}
          </p>
        </div>

        {/* Counters */}
        <div className="ml-auto flex gap-3">
          <div className="text-center">
            <p className={`text-2xl font-bold ${hasErrors ? 'text-red-400' : 'text-green-400'}`}>
              {errors.length}
            </p>
            <p className="text-xs text-slate-500">errors</p>
          </div>
          <div className="text-center">
            <p className={`text-2xl font-bold ${hasWarnings ? 'text-amber-400' : 'text-slate-500'}`}>
              {warnings.length}
            </p>
            <p className="text-xs text-slate-500">warnings</p>
          </div>
        </div>
      </div>

      {/* Errors */}
      {hasErrors && (
        <section>
          <h3 className="text-sm font-semibold text-red-300 mb-2 flex items-center gap-2">
            <span className="w-2 h-2 rounded-full bg-red-400" />
            Errors ({errors.length})
          </h3>
          <ul className="space-y-2">
            {errors.map((err, i) => (
              <ErrorItem key={i} msg={err} isWarning={false} />
            ))}
          </ul>
        </section>
      )}

      {/* Warnings */}
      {hasWarnings && (
        <section>
          <h3 className="text-sm font-semibold text-amber-300 mb-2 flex items-center gap-2">
            <span className="w-2 h-2 rounded-full bg-amber-400" />
            Warnings ({warnings.length})
          </h3>
          <ul className="space-y-2">
            {warnings.map((w, i) => (
              <ErrorItem key={i} msg={w} isWarning />
            ))}
          </ul>
        </section>
      )}

      {/* All-pass rule grid */}
      {valid && !hasErrors && !hasWarnings && (
        <section>
          <h3 className="text-sm font-semibold text-green-300 mb-3 flex items-center gap-2">
            <span className="w-2 h-2 rounded-full bg-green-400" />
            All validation rules passed
          </h3>
          <div className="grid grid-cols-5 sm:grid-cols-8 gap-1.5">
            {['V1','V2','V3','V4','V5','V6','V7','V8','V9','V10'].map((rule) => (
              <div
                key={rule}
                className="flex flex-col items-center justify-center
                           bg-green-950/40 border border-green-700/30
                           rounded-lg p-2"
              >
                <svg className="w-3.5 h-3.5 text-green-400 mb-1" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.5">
                  <polyline points="20 6 9 17 4 12" />
                </svg>
                <span className="text-[0.625rem] font-mono font-bold text-green-400">{rule}</span>
              </div>
            ))}
          </div>
        </section>
      )}
    </div>
  );
}
