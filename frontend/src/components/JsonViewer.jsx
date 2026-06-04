import { useState, useCallback } from 'react';

/**
 * Syntax-highlights a JSON value as an HTML string.
 * Returns an array of React span elements.
 */
function highlight(raw) {
  // Tokenize with a regex that captures JSON tokens
  const tokenRegex =
    /("(?:\\.|[^"\\])*")\s*:?|(\btrue\b|\bfalse\b)|\bnull\b|(-?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?)|([{}[\],])/g;

  const parts = [];
  let lastIndex = 0;
  let match;

  while ((match = tokenRegex.exec(raw)) !== null) {
    // Push any plain text between tokens
    if (match.index > lastIndex) {
      parts.push(
        <span key={lastIndex} className="text-slate-400">
          {raw.slice(lastIndex, match.index)}
        </span>
      );
    }

    const [full, strToken, boolToken, nullToken, numToken, punctToken] = [
      match[0],
      match[1],
      match[2],
      match[0] === 'null' ? 'null' : null,
      match[3],
      match[4],
    ];

    if (strToken) {
      const isKey = raw[match.index + strToken.length]?.trim() === ':' ||
        raw.slice(match.index + strToken.length).trimStart().startsWith(':');
      parts.push(
        <span key={match.index} className={isKey ? 'json-key' : 'json-string'}>
          {strToken}
        </span>
      );
    } else if (boolToken) {
      parts.push(
        <span key={match.index} className="json-bool">
          {boolToken}
        </span>
      );
    } else if (match[0] === 'null') {
      parts.push(
        <span key={match.index} className="json-null">
          null
        </span>
      );
    } else if (numToken) {
      parts.push(
        <span key={match.index} className="json-number">
          {numToken}
        </span>
      );
    } else if (punctToken) {
      parts.push(
        <span key={match.index} className="json-bracket">
          {punctToken}
        </span>
      );
    }

    lastIndex = match.index + full.length;
  }

  if (lastIndex < raw.length) {
    parts.push(
      <span key={lastIndex} className="text-slate-400">
        {raw.slice(lastIndex)}
      </span>
    );
  }

  return parts;
}

const DOT_COLORS = [
  'bg-sky-400',
  'bg-green-400',
  'bg-amber-400',
  'bg-purple-400',
  'bg-pink-400',
  'bg-teal-400',
  'bg-orange-400',
];
let dotColorIndex = 0;

/**
 * JsonViewer
 *
 * Props:
 *   title           string
 *   data            any   (will be JSON.stringify'd)
 *   defaultCollapsed  boolean
 *   colorDot        string  (optional Tailwind bg class)
 */
export default function JsonViewer({
  title,
  data,
  defaultCollapsed = false,
  colorDot,
}) {
  const [collapsed, setCollapsed] = useState(defaultCollapsed);
  const [copied, setCopied] = useState(false);

  const dotClass = colorDot ?? DOT_COLORS[dotColorIndex++ % DOT_COLORS.length];

  const raw =
    data === null || data === undefined
      ? 'null'
      : JSON.stringify(data, null, 2);

  const copy = useCallback(() => {
    navigator.clipboard.writeText(raw).then(() => {
      setCopied(true);
      setTimeout(() => setCopied(false), 2000);
    });
  }, [raw]);

  return (
    <div className="rounded-xl border border-slate-700 bg-slate-900/70 overflow-hidden">
      {/* Header */}
      <div className="flex items-center justify-between px-4 py-3 bg-slate-800/80 border-b border-slate-700">
        <div className="flex items-center gap-2">
          <span className={`w-2.5 h-2.5 rounded-full flex-shrink-0 ${dotClass}`} />
          <span className="text-sm font-semibold text-slate-200">{title}</span>
          <span className="text-xs text-slate-500 tabular-nums">
            {raw.split('\n').length} lines
          </span>
        </div>
        <div className="flex items-center gap-1">
          {/* Copy button */}
          <button
            onClick={copy}
            title="Copy JSON"
            className="flex items-center gap-1 px-2 py-1 rounded text-xs
                       text-slate-400 hover:text-slate-200 hover:bg-slate-700
                       transition-colors"
          >
            {copied ? (
              <>
                <svg className="w-3.5 h-3.5 text-green-400" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.5">
                  <polyline points="20 6 9 17 4 12" />
                </svg>
                <span className="text-green-400">Copied!</span>
              </>
            ) : (
              <>
                <svg className="w-3.5 h-3.5" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
                  <rect x="9" y="9" width="13" height="13" rx="2" ry="2" />
                  <path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1" />
                </svg>
                Copy
              </>
            )}
          </button>

          {/* Collapse toggle */}
          <button
            onClick={() => setCollapsed((c) => !c)}
            title={collapsed ? 'Expand' : 'Collapse'}
            className="px-2 py-1 rounded text-xs text-slate-400
                       hover:text-slate-200 hover:bg-slate-700 transition-colors"
          >
            {collapsed ? (
              <svg className="w-3.5 h-3.5" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
                <polyline points="6 9 12 15 18 9" />
              </svg>
            ) : (
              <svg className="w-3.5 h-3.5" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
                <polyline points="18 15 12 9 6 15" />
              </svg>
            )}
          </button>
        </div>
      </div>

      {/* Body */}
      {!collapsed && (
        <div className="overflow-auto max-h-[520px] p-4 json-viewer">
          <pre className="whitespace-pre text-[0.8125rem] leading-relaxed">
            {highlight(raw)}
          </pre>
        </div>
      )}
    </div>
  );
}
