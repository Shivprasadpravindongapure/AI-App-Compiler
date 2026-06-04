import { useState } from 'react';

/* ─── Helpers ────────────────────────────────────────────────────────────────── */

function MethodBadge({ method }) {
  const m = (method || 'GET').toUpperCase();
  const cls = {
    GET: 'method-get',
    POST: 'method-post',
    PUT: 'method-put',
    PATCH: 'method-patch',
    DELETE: 'method-delete',
  }[m] ?? 'method-get';
  return <span className={`method-badge ${cls}`}>{m}</span>;
}

function StatCard({ label, value, color = 'text-sky-400' }) {
  return (
    <div className="flex flex-col items-center justify-center bg-slate-800/70 rounded-xl border border-slate-700 py-5 px-4">
      <span className={`text-3xl font-bold tabular-nums ${color}`}>{value}</span>
      <span className="text-xs text-slate-400 mt-1 text-center">{label}</span>
    </div>
  );
}

function Badge({ text, color = 'bg-slate-700 text-slate-300' }) {
  return (
    <span className={`inline-block px-1.5 py-0.5 rounded text-[0.625rem] font-semibold ${color}`}>
      {text}
    </span>
  );
}

/* ─── Sub-panels ──────────────────────────────────────────────────────────────── */

function PagesTab({ pages }) {
  if (!pages?.length) return <Empty msg="No pages generated." />;
  return (
    <div className="overflow-auto rounded-lg border border-slate-700">
      <table className="w-full text-xs">
        <thead className="bg-slate-800/80 text-slate-400 uppercase tracking-wide">
          <tr>
            <th className="text-left px-4 py-2.5">Name</th>
            <th className="text-left px-4 py-2.5">Route</th>
            <th className="text-left px-4 py-2.5">Auth</th>
            <th className="text-left px-4 py-2.5">Roles</th>
            <th className="text-left px-4 py-2.5">Components</th>
          </tr>
        </thead>
        <tbody className="divide-y divide-slate-700/50">
          {pages.map((p, i) => {
            // Support both runtime_simulator output format and SimulatedPage format
            const auth = p.auth ?? { required: p.requires_auth, roles: p.allowed_roles };
            return (
              <tr key={i} className="hover:bg-slate-800/40 transition-colors">
                <td className="px-4 py-2.5 font-semibold text-slate-200">{p.name}</td>
                <td className="px-4 py-2.5 font-mono text-sky-400">{p.route}</td>
                <td className="px-4 py-2.5">
                  {auth?.required ? (
                    <Badge text="Auth" color="bg-amber-900/60 text-amber-300" />
                  ) : (
                    <Badge text="Public" color="bg-slate-700 text-slate-400" />
                  )}
                </td>
                <td className="px-4 py-2.5">
                  <div className="flex flex-wrap gap-1">
                    {(auth?.roles ?? []).map((r) => (
                      <Badge key={r} text={r} color="bg-purple-900/60 text-purple-300" />
                    ))}
                  </div>
                </td>
                <td className="px-4 py-2.5 text-slate-400">
                  {(p.components ?? []).join(', ') || '—'}
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

function ApisTab({ apis }) {
  if (!apis?.length) return <Empty msg="No API endpoints generated." />;
  return (
    <div className="overflow-auto rounded-lg border border-slate-700">
      <table className="w-full text-xs">
        <thead className="bg-slate-800/80 text-slate-400 uppercase tracking-wide">
          <tr>
            <th className="text-left px-4 py-2.5">Method</th>
            <th className="text-left px-4 py-2.5">Path</th>
            <th className="text-left px-4 py-2.5">Auth</th>
            <th className="text-left px-4 py-2.5">Roles</th>
            <th className="text-left px-4 py-2.5">Description</th>
          </tr>
        </thead>
        <tbody className="divide-y divide-slate-700/50">
          {apis.map((ep, i) => {
            const auth = ep.auth ?? { required: ep.auth_required, roles: ep.allowed_roles };
            return (
              <tr key={i} className="hover:bg-slate-800/40 transition-colors">
                <td className="px-4 py-2.5">
                  <MethodBadge method={ep.method} />
                </td>
                <td className="px-4 py-2.5 font-mono text-sky-400">{ep.path}</td>
                <td className="px-4 py-2.5">
                  {auth?.required ? (
                    <Badge text="Auth" color="bg-amber-900/60 text-amber-300" />
                  ) : (
                    <Badge text="Public" color="bg-slate-700 text-slate-400" />
                  )}
                </td>
                <td className="px-4 py-2.5">
                  <div className="flex flex-wrap gap-1">
                    {(auth?.roles ?? []).map((r) => (
                      <Badge key={r} text={r} color="bg-purple-900/60 text-purple-300" />
                    ))}
                  </div>
                </td>
                <td className="px-4 py-2.5 text-slate-400 max-w-xs truncate">{ep.description || '—'}</td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

function DatabaseTab({ tables }) {
  if (!tables?.length) return <Empty msg="No database tables generated." />;
  return (
    <div className="space-y-4">
      {tables.map((t, i) => {
        const tableName = t.table ?? t.name;
        const columns = t.columns ?? [];
        return (
          <div key={i} className="rounded-lg border border-slate-700 overflow-hidden">
            <div className="flex items-center gap-2 px-4 py-2.5 bg-slate-800/80 border-b border-slate-700">
              <svg className="w-3.5 h-3.5 text-teal-400" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
                <rect x="2" y="5" width="20" height="14" rx="2" />
                <line x1="2" y1="10" x2="22" y2="10" />
              </svg>
              <span className="text-sm font-semibold text-teal-300 font-mono">{tableName}</span>
              {t.description && (
                <span className="text-xs text-slate-500 ml-2">{t.description}</span>
              )}
            </div>
            <table className="w-full text-xs">
              <thead className="text-slate-500 bg-slate-900/40">
                <tr>
                  <th className="text-left px-4 py-1.5">Column</th>
                  <th className="text-left px-4 py-1.5">Type</th>
                  <th className="text-left px-4 py-1.5">PK</th>
                  <th className="text-left px-4 py-1.5">Nullable</th>
                  <th className="text-left px-4 py-1.5">FK</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-800">
                {columns.map((col, ci) => (
                  <tr key={ci} className="hover:bg-slate-800/30">
                    <td className="px-4 py-1.5 font-mono text-slate-200">{col.name}</td>
                    <td className="px-4 py-1.5 font-mono text-amber-400">{col.type}</td>
                    <td className="px-4 py-1.5">
                      {col.pk || col.primary_key ? (
                        <Badge text="PK" color="bg-sky-900/60 text-sky-300" />
                      ) : '—'}
                    </td>
                    <td className="px-4 py-1.5 text-slate-400">
                      {col.nullable ? 'yes' : 'no'}
                    </td>
                    <td className="px-4 py-1.5 font-mono text-slate-500 text-[0.6875rem]">
                      {col.fk || col.foreign_key || '—'}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        );
      })}
    </div>
  );
}

function RolesTab({ roleMatrix }) {
  if (!roleMatrix) return <Empty msg="No roles generated." />;

  const entries = Array.isArray(roleMatrix)
    ? roleMatrix.map((r) => [r.name, r.permissions])
    : Object.entries(roleMatrix);

  if (!entries.length) return <Empty msg="No roles generated." />;

  return (
    <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-4">
      {entries.map(([name, perms]) => (
        <div
          key={name}
          className="rounded-xl border border-slate-700 bg-slate-800/50 p-4"
        >
          <div className="flex items-center gap-2 mb-3">
            <svg className="w-4 h-4 text-purple-400" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
              <path d="M17 21v-2a4 4 0 0 0-4-4H5a4 4 0 0 0-4 4v2" />
              <circle cx="9" cy="7" r="4" />
              <path d="M23 21v-2a4 4 0 0 0-3-3.87" />
              <path d="M16 3.13a4 4 0 0 1 0 7.75" />
            </svg>
            <span className="text-sm font-bold text-purple-300">{name}</span>
          </div>
          <ul className="space-y-1">
            {(perms ?? []).map((p, i) => (
              <li key={i} className="flex items-start gap-2 text-xs text-slate-300">
                <svg className="w-3.5 h-3.5 text-green-400 flex-shrink-0 mt-0.5" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.5">
                  <polyline points="20 6 9 17 4 12" />
                </svg>
                {p}
              </li>
            ))}
            {(!perms || perms.length === 0) && (
              <li className="text-xs text-slate-500 italic">No permissions listed</li>
            )}
          </ul>
        </div>
      ))}
    </div>
  );
}

function SqlTab({ simulation }) {
  // Build SQL CREATE TABLE statements from database tables
  const tables = simulation?.database ?? simulation?.generated_tables ?? [];

  if (!tables.length) return <Empty msg="No SQL preview available." />;

  const sql = tables.map((t) => {
    const tableName = t.table ?? t.name;
    const columns = t.columns ?? [];
    const defs = columns.map((col) => {
      let def = `  ${col.name} ${col.type ?? 'TEXT'}`;
      if (col.pk || col.primary_key) def += ' PRIMARY KEY';
      if (!col.nullable) def += ' NOT NULL';
      if (col.fk || col.foreign_key) {
        const fk = col.fk || col.foreign_key;
        const parts = fk.split('.');
        if (parts.length === 2) {
          def += `,\n  FOREIGN KEY (${col.name}) REFERENCES ${parts[0]}(${parts[1]})`;
        }
      }
      return def;
    });
    return `CREATE TABLE IF NOT EXISTS ${tableName} (\n${defs.join(',\n')}\n);`;
  });

  return (
    <div className="rounded-lg border border-slate-700 overflow-hidden">
      <div className="flex items-center gap-2 px-4 py-2.5 bg-slate-800/80 border-b border-slate-700">
        <svg className="w-3.5 h-3.5 text-amber-400" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
          <polyline points="16 18 22 12 16 6" />
          <polyline points="8 6 2 12 8 18" />
        </svg>
        <span className="text-sm font-semibold text-amber-300">SQLite Schema Preview</span>
      </div>
      <pre className="text-xs font-mono text-slate-300 bg-slate-900 p-4 overflow-auto max-h-96 leading-relaxed">
        {sql.join('\n\n')}
      </pre>
    </div>
  );
}

function CoverageBar({ coverage }) {
  if (!coverage) return null;
  const pct = coverage.coverage_pct ?? 0;
  return (
    <div className="bg-slate-800/50 rounded-xl border border-slate-700 p-4 space-y-2">
      <div className="flex items-center justify-between">
        <span className="text-sm font-semibold text-slate-300">API ↔ Table Coverage</span>
        <span className={`text-lg font-bold ${pct >= 80 ? 'text-green-400' : pct >= 50 ? 'text-amber-400' : 'text-red-400'}`}>
          {pct}%
        </span>
      </div>
      <div className="w-full bg-slate-700 rounded-full h-2.5">
        <div
          className={`h-2.5 rounded-full progress-bar-fill ${
            pct >= 80 ? 'bg-green-500' : pct >= 50 ? 'bg-amber-500' : 'bg-red-500'
          }`}
          style={{ width: `${pct}%` }}
        />
      </div>
      <div className="flex flex-wrap gap-3 text-xs text-slate-400">
        <span>{coverage.covered_by_api ?? 0} / {coverage.total_tables ?? 0} tables covered by API routes</span>
        {coverage.uncovered_tables?.length > 0 && (
          <span className="text-amber-400">
            Uncovered: {coverage.uncovered_tables.join(', ')}
          </span>
        )}
      </div>
    </div>
  );
}

function Empty({ msg }) {
  return (
    <div className="flex items-center justify-center py-12 text-slate-500 text-sm">
      {msg}
    </div>
  );
}

/* ─── Main Component ─────────────────────────────────────────────────────────── */

const SUBTABS = ['Summary', 'Pages', 'APIs', 'Database', 'Roles', 'SQL Preview'];

export default function RuntimePreview({ simulation }) {
  const [activeTab, setActiveTab] = useState('Summary');

  if (!simulation) {
    return (
      <div className="flex flex-col items-center justify-center py-16 text-slate-500 gap-3">
        <svg className="w-10 h-10 opacity-40" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.5">
          <rect x="2" y="3" width="20" height="14" rx="2" />
          <path d="M8 21h8M12 17v4" />
        </svg>
        <p className="text-sm">Run a compilation to see the runtime preview.</p>
      </div>
    );
  }

  // Normalise both output formats from the backend
  const pages = simulation.pages ?? simulation.generated_pages ?? [];
  const apis = simulation.api_routes ?? simulation.generated_apis ?? [];
  const tables = simulation.database ?? simulation.generated_tables ?? [];
  const roleMatrix = simulation.role_matrix ?? simulation.generated_roles ?? {};
  const coverage = simulation.coverage ?? simulation.preview?.coverage;
  const summary = simulation.summary ?? simulation.preview?.summary ?? simulation.preview ?? {};

  return (
    <div className="space-y-4">
      {/* Status pill */}
      <div className="flex items-center gap-2">
        <span className={`inline-flex items-center gap-1.5 text-xs font-semibold px-3 py-1 rounded-full
          ${simulation.status === 'success'
            ? 'bg-green-900/50 text-green-300 border border-green-700/40'
            : simulation.status === 'partial'
            ? 'bg-amber-900/50 text-amber-300 border border-amber-700/40'
            : 'bg-red-900/50 text-red-300 border border-red-700/40'
          }`}
        >
          <span className={`w-1.5 h-1.5 rounded-full ${
            simulation.status === 'success' ? 'bg-green-400' :
            simulation.status === 'partial' ? 'bg-amber-400' : 'bg-red-400'
          }`} />
          Runtime Simulation: {simulation.status ?? 'unknown'}
        </span>
        {simulation.app_name && (
          <span className="text-sm font-semibold text-slate-300">{simulation.app_name}</span>
        )}
        {simulation.category && (
          <span className="text-xs text-slate-500 bg-slate-800 px-2 py-0.5 rounded">
            {simulation.category}
          </span>
        )}
      </div>

      {/* Sub-tabs */}
      <div className="flex gap-1 flex-wrap border-b border-slate-700 pb-px">
        {SUBTABS.map((tab) => (
          <button
            key={tab}
            onClick={() => setActiveTab(tab)}
            className={`px-3 py-1.5 text-xs font-medium rounded-t transition-colors
              ${activeTab === tab
                ? 'text-sky-300 border-b-2 border-sky-400 -mb-px bg-slate-800/60'
                : 'text-slate-400 hover:text-slate-200'
              }`}
          >
            {tab}
          </button>
        ))}
      </div>

      {/* Tab content */}
      <div className="tab-panel">
        {activeTab === 'Summary' && (
          <div className="space-y-4">
            <div className="grid grid-cols-2 sm:grid-cols-4 gap-3">
              <StatCard
                label="Pages"
                value={summary.page_count ?? pages.length}
                color="text-sky-400"
              />
              <StatCard
                label="API Endpoints"
                value={summary.endpoint_count ?? apis.length}
                color="text-green-400"
              />
              <StatCard
                label="DB Tables"
                value={summary.table_count ?? tables.length}
                color="text-amber-400"
              />
              <StatCard
                label="Roles"
                value={summary.role_count ?? (Array.isArray(roleMatrix) ? roleMatrix.length : Object.keys(roleMatrix).length)}
                color="text-purple-400"
              />
            </div>
            {coverage && <CoverageBar coverage={coverage} />}
            {simulation.business_rules?.length > 0 && (
              <div className="rounded-xl border border-slate-700 bg-slate-800/40 p-4">
                <h4 className="text-sm font-semibold text-slate-300 mb-2">Business Rules</h4>
                <ul className="space-y-1">
                  {simulation.business_rules.map((rule, i) => (
                    <li key={i} className="flex items-start gap-2 text-xs text-slate-400">
                      <span className="text-sky-400 flex-shrink-0">·</span>
                      {rule}
                    </li>
                  ))}
                </ul>
              </div>
            )}
          </div>
        )}
        {activeTab === 'Pages' && <PagesTab pages={pages} />}
        {activeTab === 'APIs' && <ApisTab apis={apis} />}
        {activeTab === 'Database' && <DatabaseTab tables={tables} />}
        {activeTab === 'Roles' && <RolesTab roleMatrix={roleMatrix} />}
        {activeTab === 'SQL Preview' && <SqlTab simulation={simulation} />}
      </div>
    </div>
  );
}
