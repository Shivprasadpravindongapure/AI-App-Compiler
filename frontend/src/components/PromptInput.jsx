import { useState, useCallback } from 'react';

const EXAMPLE_PROMPT =
  'Build a CRM with login, contacts, dashboard, role-based access, and premium plan with payments. Admins can see analytics.';

/**
 * PromptInput
 *
 * Props:
 *   onGenerate  (prompt: string) => void
 *   loading     boolean
 */
export default function PromptInput({ onGenerate, loading }) {
  const [prompt, setPrompt] = useState('');

  const handleGenerate = useCallback(() => {
    const trimmed = prompt.trim();
    if (!trimmed || loading) return;
    onGenerate(trimmed);
  }, [prompt, loading, onGenerate]);

  const handleKeyDown = (e) => {
    if (e.key === 'Enter' && (e.metaKey || e.ctrlKey)) {
      handleGenerate();
    }
  };

  const loadExample = () => setPrompt(EXAMPLE_PROMPT);
  const clearPrompt = () => setPrompt('');

  const charCount = prompt.length;
  const charLimit = 1000;
  const isOverLimit = charCount > charLimit;

  return (
    <div className="bg-slate-800/60 border border-slate-700 rounded-xl p-5 space-y-3">
      {/* Label row */}
      <div className="flex items-center justify-between">
        <label
          htmlFor="prompt-textarea"
          className="text-sm font-semibold text-slate-200"
        >
          Describe your application
        </label>
        <button
          type="button"
          onClick={loadExample}
          disabled={loading}
          className="text-xs text-sky-400 hover:text-sky-300 disabled:opacity-40 disabled:cursor-not-allowed transition-colors"
        >
          Load example ↗
        </button>
      </div>

      {/* Textarea */}
      <textarea
        id="prompt-textarea"
        rows={4}
        value={prompt}
        onChange={(e) => setPrompt(e.target.value)}
        onKeyDown={handleKeyDown}
        disabled={loading}
        placeholder='e.g. "Build a SaaS project management tool with team roles, sprint boards, and analytics dashboards."'
        className={[
          'w-full resize-none rounded-lg px-4 py-3',
          'bg-slate-900 text-slate-100 placeholder-slate-500',
          'border focus:outline-none focus:ring-2',
          isOverLimit
            ? 'border-red-500 focus:ring-red-500/40'
            : 'border-slate-600 focus:ring-sky-500/40 focus:border-sky-500',
          'text-sm leading-relaxed font-mono',
          'disabled:opacity-50 disabled:cursor-not-allowed',
          'transition-colors',
        ].join(' ')}
      />

      {/* Bottom row */}
      <div className="flex items-center justify-between gap-3">
        {/* Character count */}
        <span
          className={`text-xs tabular-nums ${
            isOverLimit ? 'text-red-400' : 'text-slate-500'
          }`}
        >
          {charCount.toLocaleString()} / {charLimit.toLocaleString()} chars
          {!isOverLimit && (
            <span className="text-slate-600 ml-2">· Ctrl+Enter to generate</span>
          )}
          {isOverLimit && (
            <span className="ml-1">— please shorten your prompt</span>
          )}
        </span>

        {/* Action buttons */}
        <div className="flex gap-2 flex-shrink-0">
          {prompt && (
            <button
              type="button"
              onClick={clearPrompt}
              disabled={loading}
              className="px-3 py-2 rounded-lg text-xs font-medium text-slate-400
                         hover:text-slate-200 hover:bg-slate-700
                         disabled:opacity-40 disabled:cursor-not-allowed
                         border border-slate-700 hover:border-slate-600
                         transition-all"
            >
              Clear
            </button>
          )}

          <button
            type="button"
            onClick={handleGenerate}
            disabled={loading || !prompt.trim() || isOverLimit}
            className="inline-flex items-center gap-2 px-5 py-2 rounded-lg text-sm
                       font-semibold bg-sky-600 hover:bg-sky-500 text-white
                       disabled:opacity-50 disabled:cursor-not-allowed
                       shadow-lg shadow-sky-900/30
                       transition-all active:scale-95"
          >
            {loading ? (
              <>
                {/* Spinner SVG */}
                <svg
                  className="spinner w-4 h-4"
                  viewBox="0 0 24 24"
                  fill="none"
                  stroke="currentColor"
                  strokeWidth="2.5"
                >
                  <path d="M12 2v4M12 18v4M4.93 4.93l2.83 2.83M16.24 16.24l2.83 2.83M2 12h4M18 12h4M4.93 19.07l2.83-2.83M16.24 7.76l2.83-2.83" />
                </svg>
                Compiling…
              </>
            ) : (
              <>
                <svg
                  className="w-4 h-4"
                  viewBox="0 0 24 24"
                  fill="none"
                  stroke="currentColor"
                  strokeWidth="2"
                >
                  <polygon points="5 3 19 12 5 21 5 3" />
                </svg>
                Generate
              </>
            )}
          </button>
        </div>
      </div>
    </div>
  );
}
