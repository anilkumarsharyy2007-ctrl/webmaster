import React, { useEffect, useState } from 'react';
import { RefreshCw, ScrollText } from 'lucide-react';
import { apiRequest } from '../api/client';
import { GlassCard, StatusBadge } from '../components/UiPrimitives';
import type { ProjectRecord } from '../types';

export function LogsPage({
  projects,
  onNotify,
}: {
  projects: ProjectRecord[];
  onNotify: (type: 'success' | 'error' | 'warning' | 'info', msg: string) => void;
}) {
  const [source, setSource] = useState<'system' | string>('system');
  const [levelFilter, setLevelFilter] = useState('');
  const [systemLogs, setSystemLogs] = useState<any[]>([]);
  const [projectLogs, setProjectLogs] = useState<{ stdout: string[]; stderr: string[] } | null>(null);

  const load = async () => {
    try {
      if (source === 'system') {
        const qs = new URLSearchParams({ limit: '200' });
        if (levelFilter) qs.set('level', levelFilter);
        const rows = await apiRequest<any[]>(`/logs?${qs.toString()}`);
        setSystemLogs(rows);
        setProjectLogs(null);
      } else {
        const res = await apiRequest<{ stdout: string[]; stderr: string[] }>(`/projects/${source}/logs?lines=200`);
        setProjectLogs(res);
      }
    } catch (err) {
      onNotify('error', err instanceof Error ? err.message : 'Failed to load logs');
    }
  };

  useEffect(() => {
    void load();
  }, [source, levelFilter]);

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h2 className="text-2xl font-bold text-white">Logs Center</h2>
          <p className="text-sm text-slate-400">
            Structured platform logs with secret redaction &amp; live per-project stdout/stderr output
          </p>
        </div>
        <button
          onClick={() => void load()}
          className="px-4 py-2 rounded-xl text-sm bg-slate-800 hover:bg-slate-700 text-white flex items-center gap-2"
        >
          <RefreshCw className="w-4 h-4" /> Refresh
        </button>
      </div>

      <GlassCard className="space-y-4">
        <div className="flex flex-wrap gap-3">
          <select
            value={source}
            onChange={(e) => setSource(e.target.value)}
            className="rounded-xl bg-slate-950/70 border border-slate-700 px-3 py-2 text-sm text-white min-w-[220px]"
          >
            <option value="system">WEBMASTER System Logs</option>
            {projects.map((p) => (
              <option key={p.id} value={p.id}>
                Project Logs: {p.name}
              </option>
            ))}
          </select>

          {source === 'system' && (
            <select
              value={levelFilter}
              onChange={(e) => setLevelFilter(e.target.value)}
              className="rounded-xl bg-slate-950/70 border border-slate-700 px-3 py-2 text-sm text-white"
            >
              <option value="">All Levels</option>
              <option value="info">Info</option>
              <option value="success">Success</option>
              <option value="warning">Warning</option>
              <option value="error">Error</option>
            </select>
          )}
        </div>

        {source === 'system' ? (
          <div className="max-h-[520px] overflow-y-auto space-y-2">
            {systemLogs.length === 0 ? (
              <p className="text-sm text-slate-500 py-6 text-center">No log entries found.</p>
            ) : (
              systemLogs.map((entry, idx) => (
                <div key={idx} className="p-3 rounded-xl bg-slate-950/60 border border-white/5 text-xs flex items-start justify-between gap-3">
                  <div className="space-y-1">
                    <div className="flex items-center gap-2">
                      <StatusBadge status={entry.level || 'info'} />
                      <span className="font-mono text-cyan-300">
                        {entry.category}/{entry.action}
                      </span>
                    </div>
                    <p className="text-slate-200">{entry.message}</p>
                  </div>
                  <span className="font-mono text-[11px] text-slate-500 whitespace-nowrap">
                    {entry.timestamp}
                  </span>
                </div>
              ))
            )}
          </div>
        ) : (
          <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
            <div>
              <div className="text-xs font-semibold text-cyan-300 mb-1.5 flex items-center gap-1.5">
                <ScrollText className="w-3.5 h-3.5" /> STDOUT
              </div>
              <pre className="h-[440px] overflow-auto rounded-xl bg-slate-950/90 border border-slate-800 p-3 text-xs font-mono text-slate-300">
                {projectLogs?.stdout.join('\n') || '(empty)'}
              </pre>
            </div>
            <div>
              <div className="text-xs font-semibold text-rose-300 mb-1.5 flex items-center gap-1.5">
                <ScrollText className="w-3.5 h-3.5" /> STDERR
              </div>
              <pre className="h-[440px] overflow-auto rounded-xl bg-slate-950/90 border border-slate-800 p-3 text-xs font-mono text-rose-200">
                {projectLogs?.stderr.join('\n') || '(empty)'}
              </pre>
            </div>
          </div>
        )}
      </GlassCard>
    </div>
  );
}
