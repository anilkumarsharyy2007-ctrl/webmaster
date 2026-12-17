import React, { useEffect, useState } from 'react';
import { Loader2, Rocket, RotateCcw } from 'lucide-react';
import { apiRequest } from '../api/client';
import { ConfirmModal, GlassCard, StatusBadge } from '../components/UiPrimitives';
import type { DeploymentRecord, ProjectRecord } from '../types';

export function DeploymentsPage({
  projects,
  onNotify,
}: {
  projects: ProjectRecord[];
  onNotify: (type: 'success' | 'error' | 'warning' | 'info', msg: string) => void;
}) {
  const [deployments, setDeployments] = useState<DeploymentRecord[]>([]);
  const [adapters, setAdapters] = useState<string[]>(['local', 'vercel', 'netlify', 'firebase', 'ftp', 'sftp']);
  const [projectId, setProjectId] = useState(projects[0]?.id || '');
  const [adapter, setAdapter] = useState('local');
  const [environment, setEnvironment] = useState<'production' | 'staging' | 'preview'>('production');
  const [confirmDeploy, setConfirmDeploy] = useState(false);
  const [deploying, setDeploying] = useState(false);

  const load = async () => {
    try {
      const [deps, adps] = await Promise.all([
        apiRequest<DeploymentRecord[]>('/deployments'),
        apiRequest<string[]>('/deployments/adapters'),
      ]);
      setDeployments(deps);
      if (adps.length) setAdapters(adps);
      if (!projectId && projects[0]?.id) setProjectId(projects[0].id);
    } catch (err) {
      onNotify('error', err instanceof Error ? err.message : 'Failed to load deployments');
    }
  };

  useEffect(() => {
    void load();
  }, []);

  const handleDeploy = async () => {
    if (!projectId) return;
    setDeploying(true);
    try {
      const rec = await apiRequest<DeploymentRecord>('/deployments', {
        method: 'POST',
        body: { projectId, adapter, environment, confirmed: true },
      });
      onNotify('success', `Deployment '${rec.id}' succeeded (${rec.target_url || 'done'}).`);
      setConfirmDeploy(false);
      await load();
    } catch (err) {
      onNotify('error', err instanceof Error ? err.message : 'Deployment failed');
      await load();
    } finally {
      setDeploying(false);
    }
  };

  const handleRollback = async (id: string) => {
    try {
      await apiRequest(`/deployments/${id}/rollback`, {
        method: 'POST',
        body: { confirmed: true },
      });
      onNotify('warning', `Rolled back release to deployment '${id}'.`);
      await load();
    } catch (err) {
      onNotify('error', err instanceof Error ? err.message : 'Rollback failed');
    }
  };

  return (
    <div className="space-y-6">
      <div>
        <h2 className="text-2xl font-bold text-white">Deployment Center</h2>
        <p className="text-sm text-slate-400">
          Production builds, configurable hosting adapters (Local, Vercel, Netlify, Firebase, FTP/SFTP), and rollback
        </p>
      </div>

      <GlassCard className="space-y-4">
        <div className="grid grid-cols-1 md:grid-cols-4 gap-3 items-end">
          <div>
            <label className="block text-xs text-slate-400 mb-1">Project</label>
            <select
              value={projectId}
              onChange={(e) => setProjectId(e.target.value)}
              className="w-full rounded-xl bg-slate-950/70 border border-slate-700 px-3 py-2 text-sm text-white"
            >
              <option value="">Select project...</option>
              {projects.map((p) => (
                <option key={p.id} value={p.id}>
                  {p.name} ({p.framework})
                </option>
              ))}
            </select>
          </div>
          <div>
            <label className="block text-xs text-slate-400 mb-1">Target Adapter</label>
            <select
              value={adapter}
              onChange={(e) => setAdapter(e.target.value)}
              className="w-full rounded-xl bg-slate-950/70 border border-slate-700 px-3 py-2 text-sm text-white uppercase"
            >
              {adapters.map((a) => (
                <option key={a} value={a}>
                  {a}
                </option>
              ))}
            </select>
          </div>
          <div>
            <label className="block text-xs text-slate-400 mb-1">Environment</label>
            <select
              value={environment}
              onChange={(e) => setEnvironment(e.target.value as any)}
              className="w-full rounded-xl bg-slate-950/70 border border-slate-700 px-3 py-2 text-sm text-white"
            >
              <option value="production">production</option>
              <option value="staging">staging</option>
              <option value="preview">preview</option>
            </select>
          </div>
          <button
            disabled={!projectId || deploying}
            onClick={() => setConfirmDeploy(true)}
            className="py-2.5 px-4 rounded-xl text-sm font-semibold bg-gradient-to-r from-blue-600 to-purple-600 text-white hover:brightness-110 flex items-center justify-center gap-2 disabled:opacity-40"
          >
            {deploying ? <Loader2 className="w-4 h-4 animate-spin" /> : <Rocket className="w-4 h-4" />}
            Build &amp; Deploy
          </button>
        </div>
        {adapter !== 'local' && (
          <p className="text-xs text-slate-400">
            External adapters read credentials strictly from environment variables (e.g., <code className="text-cyan-300">VERCEL_TOKEN</code>, <code className="text-cyan-300">NETLIFY_AUTH_TOKEN</code>, <code className="text-cyan-300">FIREBASE_TOKEN</code>, or <code className="text-cyan-300">WEBMASTER_FTP_PASS</code>) — never embedded in source.
          </p>
        )}
      </GlassCard>

      <GlassCard>
        <h3 className="font-semibold text-white mb-3">Deployment History</h3>
        <div className="overflow-x-auto">
          <table className="w-full text-left text-xs">
            <thead className="text-slate-400 border-b border-white/10">
              <tr>
                <th className="py-2 pr-4">ID</th>
                <th className="py-2 pr-4">Adapter</th>
                <th className="py-2 pr-4">Env</th>
                <th className="py-2 pr-4">Status</th>
                <th className="py-2 pr-4">Target / Error</th>
                <th className="py-2 pr-4">Created</th>
                <th className="py-2 text-right">Actions</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-white/5">
              {deployments.length === 0 ? (
                <tr>
                  <td colSpan={7} className="py-8 text-center text-slate-500">
                    No deployments recorded yet.
                  </td>
                </tr>
              ) : (
                deployments.map((d) => (
                  <tr key={d.id}>
                    <td className="py-2.5 pr-4 font-mono text-cyan-300">{d.id}</td>
                    <td className="py-2.5 pr-4 uppercase">{d.adapter}</td>
                    <td className="py-2.5 pr-4">{d.environment}</td>
                    <td className="py-2.5 pr-4">
                      <StatusBadge status={d.status} />
                    </td>
                    <td className="py-2.5 pr-4 font-mono text-slate-300 max-w-xs truncate">
                      {d.target_url || d.error_message || '-'}
                    </td>
                    <td className="py-2.5 pr-4 text-slate-400">{new Date(d.created_at).toLocaleString()}</td>
                    <td className="py-2.5 text-right">
                      {d.adapter === 'local' && d.status !== 'failed' && (
                        <button
                          onClick={() => void handleRollback(d.id)}
                          className="px-2.5 py-1 rounded-lg bg-slate-800 hover:bg-slate-700 text-amber-300 inline-flex items-center gap-1"
                        >
                          <RotateCcw className="w-3 h-3" /> Rollback
                        </button>
                      )}
                    </td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>
      </GlassCard>

      <ConfirmModal
        open={confirmDeploy}
        title="Confirm Deployment"
        description={`Build and deploy the selected project via '${adapter}' to '${environment}'?`}
        confirmLabel="Deploy Now"
        loading={deploying}
        onCancel={() => setConfirmDeploy(false)}
        onConfirm={() => void handleDeploy()}
      />
    </div>
  );
}
