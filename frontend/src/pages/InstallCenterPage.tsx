import React, { useEffect, useState } from 'react';
import { CheckCircle2, FileKey2, Loader2, RefreshCw, ShieldAlert, Terminal, Wrench } from 'lucide-react';
import { apiRequest } from '../api/client';
import { GlassCard, StatusBadge } from '../components/UiPrimitives';
import type { InstallationPlan, ProjectRecord } from '../types';

export function InstallCenterPage({
  projects,
  selectedProjectId,
  installLogs,
  onClearLogs,
  onRefresh,
  onNotify,
}: {
  projects: ProjectRecord[];
  selectedProjectId: string;
  installLogs: string[];
  onClearLogs: () => void;
  onRefresh: () => Promise<void>;
  onNotify: (type: 'success' | 'error' | 'warning' | 'info', msg: string) => void;
}) {
  const [projectId, setProjectId] = useState(selectedProjectId || projects[0]?.id || '');
  const [includeBuild, setIncludeBuild] = useState(false);
  const [plan, setPlan] = useState<InstallationPlan | null>(null);
  const [loadingPlan, setLoadingPlan] = useState(false);
  const [installing, setInstalling] = useState(false);
  const [approved, setApproved] = useState(false);
  const [finalLogs, setFinalLogs] = useState<string[]>([]);
  const [showEnvModal, setShowEnvModal] = useState(false);
  const [envContent, setEnvContent] = useState('');
  const [savingEnv, setSavingEnv] = useState(false);

  const openEnvHelper = async () => {
    if (!projectId) return;
    try {
      const res = await apiRequest<{ content: string }>(`/projects/${projectId}/env`);
      setEnvContent(res.content || '');
      setShowEnvModal(true);
    } catch (err) {
      onNotify('error', err instanceof Error ? err.message : 'Failed to load .env');
    }
  };

  const saveEnvHelper = async () => {
    if (!projectId) return;
    setSavingEnv(true);
    try {
      await apiRequest(`/projects/${projectId}/env`, {
        method: 'PUT',
        body: { content: envContent },
      });
      setShowEnvModal(false);
      onNotify('success', 'Created/updated .env file.');
      await loadPlan(projectId, includeBuild);
      await onRefresh();
    } catch (err) {
      onNotify('error', err instanceof Error ? err.message : 'Failed to save .env');
    } finally {
      setSavingEnv(false);
    }
  };

  useEffect(() => {
    if (selectedProjectId) setProjectId(selectedProjectId);
    else if (!projectId && projects[0]?.id) setProjectId(projects[0].id);
  }, [selectedProjectId, projects, projectId]);

  const loadPlan = async (targetId: string, buildFlag: boolean) => {
    if (!targetId) return;
    setLoadingPlan(true);
    setApproved(false);
    try {
      const p = await apiRequest<InstallationPlan>(
        `/projects/${targetId}/install-plan?includeBuild=${buildFlag}`
      );
      setPlan(p);
    } catch (err) {
      onNotify('error', err instanceof Error ? err.message : 'Failed to generate installation plan');
    } finally {
      setLoadingPlan(false);
    }
  };

  useEffect(() => {
    if (projectId) {
      void loadPlan(projectId, includeBuild);
    }
  }, [projectId, includeBuild]);

  const handleInstall = async () => {
    if (!projectId || !approved) return;
    setInstalling(true);
    onClearLogs();
    setFinalLogs([]);
    try {
      const res = await apiRequest<{ success: boolean; logs: string[]; error?: string }>(
        `/projects/${projectId}/install`,
        {
          method: 'POST',
          body: { approved: true, includeBuild },
        }
      );
      setFinalLogs(res.logs || []);
      if (res.success) {
        onNotify('success', `Installation completed for '${plan?.project_name}'.`);
      } else {
        onNotify('error', res.error || 'Installation failed.');
      }
      await onRefresh();
    } catch (err) {
      onNotify('error', err instanceof Error ? err.message : 'Installation request failed');
    } finally {
      setInstalling(false);
    }
  };

  const displayLogs = installLogs.length > 0 ? installLogs : finalLogs;

  return (
    <div className="space-y-6">
      <div>
        <h2 className="text-2xl font-bold text-white">Universal Installation Center</h2>
        <p className="text-sm text-slate-400">
          Inspect detected framework manifests, review execution commands, and approve before running
        </p>
      </div>

      <GlassCard className="space-y-4">
        <div className="flex flex-wrap items-center gap-4">
          <div className="flex-1 min-w-[240px]">
            <label className="block text-xs text-slate-400 mb-1">Target Website</label>
            <select
              value={projectId}
              disabled={installing}
              onChange={(e) => setProjectId(e.target.value)}
              className="w-full rounded-xl bg-slate-950/70 border border-slate-700 px-3 py-2 text-sm text-white"
            >
              <option value="">Select a registered project...</option>
              {projects.map((p) => (
                <option key={p.id} value={p.id}>
                  {p.name} ({p.framework}) — {p.install_status}
                </option>
              ))}
            </select>
          </div>

          <label className="flex items-center gap-2 text-sm text-slate-300 pt-4 cursor-pointer">
            <input
              type="checkbox"
              checked={includeBuild}
              disabled={installing}
              onChange={(e) => setIncludeBuild(e.target.checked)}
            />
            Include production build step
          </label>

          {projectId && (
            <div className="flex gap-2 pt-4">
              <button
                type="button"
                disabled={installing || loadingPlan}
                onClick={async () => {
                  await apiRequest(`/projects/${projectId}/redetect`, { method: 'POST', body: {} });
                  await loadPlan(projectId, includeBuild);
                  await onRefresh();
                  onNotify('info', 'Re-detected project plan.');
                }}
                className="px-3 py-2 rounded-xl text-xs bg-slate-800 hover:bg-slate-700 text-slate-200 flex items-center gap-1.5"
              >
                <RefreshCw className="w-3.5 h-3.5" /> Re-detect
              </button>
              <button
                type="button"
                disabled={installing}
                onClick={() => void openEnvHelper()}
                className="px-3 py-2 rounded-xl text-xs bg-purple-500/15 hover:bg-purple-500/25 text-purple-200 border border-purple-500/25 flex items-center gap-1.5"
              >
                <FileKey2 className="w-3.5 h-3.5" /> Configure .env
              </button>
            </div>
          )}
        </div>

        {loadingPlan ? (
          <div className="flex items-center gap-2 text-sm text-slate-400 py-4">
            <Loader2 className="w-4 h-4 animate-spin" /> Inspecting project files and manifests...
          </div>
        ) : plan ? (
          <div className="space-y-4 pt-2">
            <div className="flex flex-wrap items-center justify-between gap-2 p-3 rounded-xl bg-slate-950/60 border border-white/10">
              <div>
                <div className="text-sm font-semibold text-white">
                  {plan.project_name} · <span className="text-cyan-300">{plan.framework}</span>
                </div>
                <div className="text-xs text-slate-400 font-mono">{plan.project_path}</div>
              </div>
              <StatusBadge status={plan.package_manager || 'no-pm'} />
            </div>

            {plan.warnings.length > 0 && (
              <div className="p-3 rounded-xl bg-amber-500/10 border border-amber-500/30 text-xs text-amber-200 space-y-1">
                {plan.warnings.map((w, i) => (
                  <div key={i} className="flex items-center gap-2">
                    <ShieldAlert className="w-4 h-4 shrink-0" /> {w}
                  </div>
                ))}
              </div>
            )}

            <div className="space-y-2">
              <h4 className="text-xs uppercase tracking-wider text-slate-400 font-semibold">
                Detected Installation Plan
              </h4>
              {plan.steps.map((step, idx) => (
                <div key={idx} className="p-3 rounded-xl bg-slate-950/70 border border-slate-800 flex items-start justify-between gap-4">
                  <div>
                    <div className="text-sm font-medium text-white">
                      {idx + 1}. {step.title}
                    </div>
                    <div className="text-xs text-slate-400 mt-0.5">{step.description}</div>
                    {step.command && (
                      <code className="mt-1.5 inline-block text-xs font-mono text-cyan-300 bg-cyan-500/10 px-2 py-0.5 rounded">
                        {step.command}
                      </code>
                    )}
                  </div>
                  <span className="text-[11px] text-slate-500 font-mono shrink-0">{step.cwd}</span>
                </div>
              ))}
            </div>

            <div className="flex flex-wrap items-center justify-between gap-4 pt-2 border-t border-white/10">
              <label className="flex items-center gap-2 text-xs text-slate-200 cursor-pointer">
                <input
                  type="checkbox"
                  checked={approved}
                  disabled={installing}
                  onChange={(e) => setApproved(e.target.checked)}
                />
                I have reviewed the installation plan above and approve executing these commands.
              </label>

              <button
                onClick={() => void handleInstall()}
                disabled={!approved || installing}
                className="px-5 py-2.5 rounded-xl text-sm font-semibold text-white bg-gradient-to-r from-cyan-500 to-blue-600 hover:brightness-110 disabled:opacity-40 flex items-center gap-2"
              >
                {installing ? (
                  <>
                    <Loader2 className="w-4 h-4 animate-spin" /> Installing...
                  </>
                ) : (
                  <>
                    <Wrench className="w-4 h-4" /> Approve &amp; Install
                  </>
                )}
              </button>
            </div>
          </div>
        ) : null}
      </GlassCard>

      <GlassCard>
        <div className="flex items-center gap-2 mb-3">
          <Terminal className="w-4 h-4 text-cyan-400" />
          <h3 className="font-semibold text-white">Live Installation Output</h3>
        </div>
        <div className="h-64 overflow-y-auto rounded-xl bg-slate-950/90 border border-slate-800 p-4 font-mono text-xs space-y-1 text-slate-300">
          {displayLogs.length === 0 ? (
            <span className="text-slate-500">Waiting for installation execution...</span>
          ) : (
            displayLogs.map((line, i) => (
              <div key={i} className="whitespace-pre-wrap break-all">
                {line}
              </div>
            ))
          )}
        </div>
      </GlassCard>

      {showEnvModal && (
        <div className="fixed inset-0 z-40 flex items-center justify-center bg-black/70 backdrop-blur-sm p-4">
          <div className="glass-card rounded-2xl max-w-lg w-full p-6 border border-white/15 space-y-4">
            <h3 className="text-lg font-semibold text-white">Review &amp; Save .env</h3>
            <p className="text-xs text-slate-400">
              Review variables (pre-filled from .env.example if present) and save to create .env in the project root.
            </p>
            <textarea
              rows={10}
              value={envContent}
              onChange={(e) => setEnvContent(e.target.value)}
              className="w-full rounded-xl bg-slate-950/80 border border-slate-700 px-3 py-2 text-xs font-mono text-cyan-200"
            />
            <div className="flex justify-end gap-2">
              <button
                type="button"
                onClick={() => setShowEnvModal(false)}
                className="px-4 py-2 rounded-xl text-xs bg-slate-800 text-slate-200"
              >
                Cancel
              </button>
              <button
                type="button"
                disabled={savingEnv}
                onClick={() => void saveEnvHelper()}
                className="px-4 py-2 rounded-xl text-xs font-semibold bg-gradient-to-r from-cyan-500 to-blue-600 text-white"
              >
                {savingEnv ? 'Saving...' : 'Save .env'}
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
