import React, { useEffect, useState } from 'react';
import { ExternalLink, Loader2, Play, RefreshCw, Square, Terminal } from 'lucide-react';
import { apiRequest } from '../api/client';
import { GlassCard, StatusBadge } from '../components/UiPrimitives';
import type { ProcessState } from '../types';

export function ProcessesPage({
  onRefresh,
  onNotify,
}: {
  onRefresh: () => Promise<void>;
  onNotify: (type: 'success' | 'error' | 'warning' | 'info', msg: string) => void;
}) {
  const [processes, setProcesses] = useState<ProcessState[]>([]);
  const [busyId, setBusyId] = useState<string | null>(null);
  const [logTarget, setLogTarget] = useState<{ project_name: string; stdout: string[]; stderr: string[] } | null>(null);

  const load = async () => {
    try {
      const list = await apiRequest<ProcessState[]>('/processes');
      setProcesses(list);
    } catch (err) {
      onNotify('error', err instanceof Error ? err.message : 'Failed to load processes');
    }
  };

  useEffect(() => {
    void load();
    const timer = setInterval(() => void load(), 4000);
    return () => clearInterval(timer);
  }, []);

  const act = async (projectId: string, action: 'start' | 'stop' | 'restart') => {
    setBusyId(projectId);
    try {
      await apiRequest(`/projects/${projectId}/${action}`, { method: 'POST', body: {} });
      onNotify('success', `Process ${action} completed.`);
      await Promise.all([load(), onRefresh()]);
    } catch (err) {
      onNotify('error', err instanceof Error ? err.message : `Process ${action} failed`);
    } finally {
      setBusyId(null);
    }
  };

  const changePolicy = async (projectId: string, policy: string) => {
    try {
      await apiRequest(`/projects/${projectId}/restart-policy`, {
        method: 'PATCH',
        body: { policy },
      });
      onNotify('info', `Restart policy updated to '${policy}'.`);
      await load();
    } catch (err) {
      onNotify('error', err instanceof Error ? err.message : 'Failed to update restart policy');
    }
  };

  const openLogs = async (projectId: string) => {
    try {
      const data = await apiRequest<{ project_name: string; stdout: string[]; stderr: string[] }>(
        `/projects/${projectId}/logs?lines=120`
      );
      setLogTarget(data);
    } catch (err) {
      onNotify('error', err instanceof Error ? err.message : 'Failed to load logs');
    }
  };

  return (
    <div className="space-y-6">
      <div>
        <h2 className="text-2xl font-bold text-white">Process Manager</h2>
        <p className="text-sm text-slate-400">
          Live Windows PID tracking, port health, uptime, restart policies, and isolated process control
        </p>
      </div>

      <GlassCard>
        <div className="overflow-x-auto">
          <table className="w-full text-left text-xs">
            <thead className="text-slate-400 border-b border-white/10">
              <tr>
                <th className="py-2.5 pr-4">Website</th>
                <th className="py-2.5 pr-4">Status</th>
                <th className="py-2.5 pr-4">PID</th>
                <th className="py-2.5 pr-4">Port / URL</th>
                <th className="py-2.5 pr-4">Uptime</th>
                <th className="py-2.5 pr-4">Restart Policy</th>
                <th className="py-2.5 text-right">Controls</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-white/5">
              {processes.length === 0 ? (
                <tr>
                  <td colSpan={7} className="py-8 text-center text-slate-500">
                    No managed websites registered.
                  </td>
                </tr>
              ) : (
                processes.map((proc) => {
                  const busy = busyId === proc.project_id;
                  const running = proc.status === 'running';
                  return (
                    <tr key={proc.project_id} className="hover:bg-white/[0.02]">
                      <td className="py-3 pr-4 font-semibold text-white">{proc.project_name}</td>
                      <td className="py-3 pr-4">
                        <StatusBadge status={proc.status} />
                      </td>
                      <td className="py-3 pr-4 font-mono text-slate-300">{proc.pid || '-'}</td>
                      <td className="py-3 pr-4 font-mono">
                        {proc.url ? (
                          <a href={proc.url} target="_blank" rel="noreferrer" className="text-cyan-300 hover:underline inline-flex items-center gap-1">
                            {proc.url} <ExternalLink className="w-3 h-3" />
                          </a>
                        ) : (
                          <span className="text-slate-500">:{proc.port || '-'}</span>
                        )}
                      </td>
                      <td className="py-3 pr-4 text-slate-300">{proc.uptime_seconds}s</td>
                      <td className="py-3 pr-4">
                        <select
                          value={proc.restart_policy || 'on-failure'}
                          onChange={(e) => void changePolicy(proc.project_id, e.target.value)}
                          className="rounded-lg bg-slate-950/70 border border-slate-700 px-2 py-1 text-xs text-slate-200"
                        >
                          <option value="on-failure">on-failure</option>
                          <option value="always">always</option>
                          <option value="never">never</option>
                        </select>
                      </td>
                      <td className="py-3 text-right">
                        <div className="inline-flex items-center gap-1.5">
                          {!running ? (
                            <button
                              disabled={busy}
                              onClick={() => void act(proc.project_id, 'start')}
                              className="px-2.5 py-1 rounded-lg bg-emerald-600/90 hover:bg-emerald-500 text-white inline-flex items-center gap-1 disabled:opacity-40"
                            >
                              {busy ? <Loader2 className="w-3 h-3 animate-spin" /> : <Play className="w-3 h-3" />} Start
                            </button>
                          ) : (
                            <button
                              disabled={busy}
                              onClick={() => void act(proc.project_id, 'stop')}
                              className="px-2.5 py-1 rounded-lg bg-amber-600/90 hover:bg-amber-500 text-white inline-flex items-center gap-1 disabled:opacity-40"
                            >
                              {busy ? <Loader2 className="w-3 h-3 animate-spin" /> : <Square className="w-3 h-3" />} Stop
                            </button>
                          )}
                          <button
                            disabled={busy}
                            onClick={() => void act(proc.project_id, 'restart')}
                            className="px-2.5 py-1 rounded-lg bg-slate-800 hover:bg-slate-700 text-slate-200 inline-flex items-center gap-1 disabled:opacity-40"
                          >
                            <RefreshCw className="w-3 h-3" /> Restart
                          </button>
                          <button
                            onClick={() => void openLogs(proc.project_id)}
                            className="px-2.5 py-1 rounded-lg bg-cyan-500/15 hover:bg-cyan-500/25 text-cyan-300 inline-flex items-center gap-1"
                          >
                            <Terminal className="w-3 h-3" /> Logs
                          </button>
                        </div>
                      </td>
                    </tr>
                  );
                })
              )}
            </tbody>
          </table>
        </div>
      </GlassCard>

      {logTarget && (
        <GlassCard className="space-y-3">
          <div className="flex justify-between items-center">
            <h3 className="font-semibold text-white text-sm">Process Logs — {logTarget.project_name}</h3>
            <button onClick={() => setLogTarget(null)} className="text-xs text-slate-400 hover:text-white">
              Close
            </button>
          </div>
          <div className="grid grid-cols-1 lg:grid-cols-2 gap-3">
            <div>
              <div className="text-xs text-cyan-300 mb-1">STDOUT</div>
              <pre className="h-48 overflow-auto rounded-xl bg-slate-950/90 border border-slate-800 p-3 text-[11px] font-mono text-slate-300">
                {logTarget.stdout.join('\n') || '(empty)'}
              </pre>
            </div>
            <div>
              <div className="text-xs text-rose-300 mb-1">STDERR</div>
              <pre className="h-48 overflow-auto rounded-xl bg-slate-950/90 border border-slate-800 p-3 text-[11px] font-mono text-rose-200">
                {logTarget.stderr.join('\n') || '(empty)'}
              </pre>
            </div>
          </div>
        </GlassCard>
      )}
    </div>
  );
}
