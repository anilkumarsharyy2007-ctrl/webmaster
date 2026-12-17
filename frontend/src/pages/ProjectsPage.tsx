import React, { useState } from 'react';
import {
  ExternalLink,
  FolderOpen,
  FolderPlus,
  Loader2,
  Play,
  Plus,
  RefreshCw,
  Search,
  SlidersHorizontal,
  Square,
  Trash2,
  Wrench,
} from 'lucide-react';
import { apiRequest, formatBytes } from '../api/client';
import { DirectoryPickerModal } from '../components/DirectoryPickerModal';
import { ConfirmModal, GlassCard, StatusBadge } from '../components/UiPrimitives';
import type { PageKey, ProjectRecord } from '../types';

export function ProjectsPage({
  projects,
  onRefresh,
  onNotify,
  onNavigate,
  onSelectInstallProject,
}: {
  projects: ProjectRecord[];
  onRefresh: () => Promise<void>;
  onNotify: (type: 'success' | 'error' | 'warning' | 'info', msg: string) => void;
  onNavigate: (page: PageKey) => void;
  onSelectInstallProject: (projectId: string) => void;
}) {
  const [busyId, setBusyId] = useState<string | null>(null);
  const [showAddModal, setShowAddModal] = useState(false);
  const [showTemplateModal, setShowTemplateModal] = useState(false);
  const [showPicker, setShowPicker] = useState(false);
  const [folderPath, setFolderPath] = useState('');
  const [customName, setCustomName] = useState('');
  const [customPort, setCustomPort] = useState('');
  const [detectedPreview, setDetectedPreview] = useState<any>(null);

  const [tmplName, setTmplName] = useState('');
  const [tmplType, setTmplType] = useState<'static' | 'express' | 'flask' | 'react-vite'>('static');
  const [tmplDest, setTmplDest] = useState('');

  const [inspectData, setInspectData] = useState<any>(null);
  const [configTarget, setConfigTarget] = useState<ProjectRecord | null>(null);
  const [configTab, setConfigTab] = useState<'commands' | 'env'>('commands');
  const [editInstallCmd, setEditInstallCmd] = useState('');
  const [editBuildCmd, setEditBuildCmd] = useState('');
  const [editDevCmd, setEditDevCmd] = useState('');
  const [editProdCmd, setEditProdCmd] = useState('');
  const [editPort, setEditPort] = useState('');
  const [envContent, setEnvContent] = useState('');
  const [envMeta, setEnvMeta] = useState<{ exists: boolean; source: string | null } | null>(null);

  const [removeTarget, setRemoveTarget] = useState<ProjectRecord | null>(null);
  const [deleteFiles, setDeleteFiles] = useState(false);

  const openConfigure = async (p: ProjectRecord) => {
    setConfigTarget(p);
    setConfigTab('commands');
    setEditInstallCmd(p.install_command || '');
    setEditBuildCmd(p.build_command || '');
    setEditDevCmd(p.dev_command || '');
    setEditProdCmd(p.prod_command || '');
    setEditPort(p.assigned_port ? String(p.assigned_port) : '');
    try {
      const envRes = await apiRequest<{ exists: boolean; source: string | null; content: string }>(
        `/projects/${p.id}/env`
      );
      setEnvContent(envRes.content || '');
      setEnvMeta({ exists: envRes.exists, source: envRes.source });
    } catch {
      setEnvContent('');
      setEnvMeta(null);
    }
  };

  const handleSaveCommands = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!configTarget) return;
    setBusyId(configTarget.id);
    try {
      await apiRequest(`/projects/${configTarget.id}`, {
        method: 'PATCH',
        body: {
          install_command: editInstallCmd.trim() || null,
          build_command: editBuildCmd.trim() || null,
          dev_command: editDevCmd.trim() || null,
          prod_command: editProdCmd.trim() || null,
          assigned_port: editPort.trim() ? Number(editPort) : null,
        },
      });
      onNotify('success', `Saved configuration for '${configTarget.name}'.`);
      setConfigTarget(null);
      await onRefresh();
    } catch (err) {
      onNotify('error', err instanceof Error ? err.message : 'Failed to save configuration');
    } finally {
      setBusyId(null);
    }
  };

  const handleRedetect = async () => {
    if (!configTarget) return;
    setBusyId(configTarget.id);
    try {
      const updated = await apiRequest<ProjectRecord>(`/projects/${configTarget.id}/redetect`, {
        method: 'POST',
        body: {},
      });
      setConfigTarget(updated);
      setEditInstallCmd(updated.install_command || '');
      setEditBuildCmd(updated.build_command || '');
      setEditDevCmd(updated.dev_command || '');
      setEditProdCmd(updated.prod_command || '');
      setEditPort(updated.assigned_port ? String(updated.assigned_port) : '');
      onNotify('success', `Re-detected '${updated.name}' (${updated.framework}).`);
      await onRefresh();
    } catch (err) {
      onNotify('error', err instanceof Error ? err.message : 'Re-detection failed');
    } finally {
      setBusyId(null);
    }
  };

  const handleSaveEnv = async () => {
    if (!configTarget) return;
    setBusyId(configTarget.id);
    try {
      await apiRequest(`/projects/${configTarget.id}/env`, {
        method: 'PUT',
        body: { content: envContent },
      });
      setEnvMeta({ exists: true, source: '.env' });
      onNotify('success', `Saved .env for '${configTarget.name}'.`);
      await onRefresh();
    } catch (err) {
      onNotify('error', err instanceof Error ? err.message : 'Failed to save .env');
    } finally {
      setBusyId(null);
    }
  };

  const handleDetectPath = async () => {
    if (!folderPath.trim()) return;
    try {
      const det = await apiRequest('/projects/detect', {
        method: 'POST',
        body: { path: folderPath.trim() },
      });
      setDetectedPreview(det);
      if (!customName) setCustomName(det.project_name || '');
    } catch (err) {
      onNotify('error', err instanceof Error ? err.message : 'Detection failed');
    }
  };

  const handleRegister = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusyId('add');
    try {
      await apiRequest('/projects', {
        method: 'POST',
        body: {
          path: folderPath.trim(),
          name: customName.trim() || undefined,
          port: customPort ? Number(customPort) : undefined,
        },
      });
      onNotify('success', 'Project registered successfully.');
      setShowAddModal(false);
      setFolderPath('');
      setCustomName('');
      setCustomPort('');
      setDetectedPreview(null);
      await onRefresh();
    } catch (err) {
      onNotify('error', err instanceof Error ? err.message : 'Registration failed');
    } finally {
      setBusyId(null);
    }
  };

  const handleCreateTemplate = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusyId('tmpl');
    try {
      await apiRequest('/projects/template', {
        method: 'POST',
        body: {
          name: tmplName.trim(),
          template: tmplType,
          destination: tmplDest.trim(),
        },
      });
      onNotify('success', `Created ${tmplType} project '${tmplName}'.`);
      setShowTemplateModal(false);
      setTmplName('');
      setTmplDest('');
      await onRefresh();
    } catch (err) {
      onNotify('error', err instanceof Error ? err.message : 'Template creation failed');
    } finally {
      setBusyId(null);
    }
  };

  const handleAction = async (id: string, action: 'start' | 'stop' | 'restart') => {
    setBusyId(id);
    try {
      await apiRequest(`/projects/${id}/${action}`, { method: 'POST', body: {} });
      onNotify('success', `Project ${action} succeeded.`);
      await onRefresh();
    } catch (err) {
      onNotify('error', err instanceof Error ? err.message : `Failed to ${action} project`);
    } finally {
      setBusyId(null);
    }
  };

  const handleInspect = async (id: string) => {
    setBusyId(id);
    try {
      const res = await apiRequest(`/projects/${id}/inspect`);
      setInspectData(res);
    } catch (err) {
      onNotify('error', err instanceof Error ? err.message : 'Inspection failed');
    } finally {
      setBusyId(null);
    }
  };

  const handleRemove = async () => {
    if (!removeTarget) return;
    setBusyId(removeTarget.id);
    try {
      await apiRequest(`/projects/${removeTarget.id}`, {
        method: 'DELETE',
        body: { deleteFiles, confirmed: true },
      });
      onNotify('info', `Removed '${removeTarget.name}' (deleted_files=${deleteFiles}).`);
      setRemoveTarget(null);
      setDeleteFiles(false);
      await onRefresh();
    } catch (err) {
      onNotify('error', err instanceof Error ? err.message : 'Remove failed');
    } finally {
      setBusyId(null);
    }
  };

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h2 className="text-2xl font-bold text-white">Project Manager</h2>
          <p className="text-sm text-slate-400">
            Register existing websites without altering code, or scaffold new projects from templates
          </p>
        </div>
        <div className="flex gap-2.5">
          <button
            onClick={() => setShowTemplateModal(true)}
            className="px-4 py-2 rounded-xl text-sm font-medium bg-slate-800/80 border border-white/10 hover:bg-slate-700 text-slate-100 flex items-center gap-2"
          >
            <FolderPlus className="w-4 h-4 text-purple-400" /> New from Template
          </button>
          <button
            onClick={() => setShowAddModal(true)}
            className="px-4 py-2 rounded-xl text-sm font-semibold bg-gradient-to-r from-cyan-500 to-blue-600 text-white hover:brightness-110 flex items-center gap-2"
          >
            <Plus className="w-4 h-4" /> Add Existing Project
          </button>
        </div>
      </div>

      {projects.length === 0 ? (
        <GlassCard className="text-center py-12">
          <p className="text-slate-300 font-medium">No websites registered yet.</p>
          <p className="text-sm text-slate-500 mt-1">
            Add an existing project folder or create a new starter website.
          </p>
        </GlassCard>
      ) : (
        <div className="grid grid-cols-1 xl:grid-cols-2 gap-4">
          {projects.map((p) => {
            const isBusy = busyId === p.id;
            const isRunning = p.running_status === 'running';
            return (
              <GlassCard key={p.id} hover className="space-y-4">
                <div className="flex items-start justify-between gap-3">
                  <div className="min-w-0">
                    <div className="flex items-center gap-2.5 flex-wrap">
                      <h3 className="text-lg font-semibold text-white truncate">{p.name}</h3>
                      <span className="px-2 py-0.5 rounded-md text-xs bg-purple-500/15 text-purple-300 border border-purple-500/25">
                        {p.framework}
                      </span>
                      <StatusBadge status={p.running_status} />
                      <StatusBadge status={p.install_status} />
                    </div>
                    <p className="text-xs font-mono text-slate-400 mt-1 truncate">{p.path}</p>
                  </div>
                  <div className="text-right text-xs text-slate-400 shrink-0">
                    <div>Port: <span className="text-cyan-300 font-mono">{p.assigned_port || '-'}</span></div>
                    <div>{formatBytes(p.storage_bytes)}</div>
                  </div>
                </div>

                {isRunning && p.assigned_port && (
                  <a
                    href={`http://127.0.0.1:${p.assigned_port}`}
                    target="_blank"
                    rel="noreferrer"
                    className="inline-flex items-center gap-1.5 text-xs text-cyan-300 hover:text-cyan-200 font-mono"
                  >
                    http://127.0.0.1:{p.assigned_port} <ExternalLink className="w-3.5 h-3.5" />
                  </a>
                )}

                <div className="flex flex-wrap gap-2 pt-2 border-t border-white/10">
                  {!isRunning ? (
                    <button
                      disabled={isBusy}
                      onClick={() => void handleAction(p.id, 'start')}
                      className="px-3 py-1.5 rounded-lg text-xs font-semibold bg-emerald-600/90 hover:bg-emerald-500 text-white flex items-center gap-1.5 disabled:opacity-40"
                    >
                      {isBusy ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Play className="w-3.5 h-3.5" />}
                      Start
                    </button>
                  ) : (
                    <button
                      disabled={isBusy}
                      onClick={() => void handleAction(p.id, 'stop')}
                      className="px-3 py-1.5 rounded-lg text-xs font-semibold bg-amber-600/90 hover:bg-amber-500 text-white flex items-center gap-1.5 disabled:opacity-40"
                    >
                      {isBusy ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Square className="w-3.5 h-3.5" />}
                      Stop
                    </button>
                  )}
                  <button
                    disabled={isBusy}
                    onClick={() => void handleAction(p.id, 'restart')}
                    className="px-3 py-1.5 rounded-lg text-xs font-medium bg-slate-800 hover:bg-slate-700 text-slate-200 flex items-center gap-1.5 disabled:opacity-40"
                  >
                    <RefreshCw className="w-3.5 h-3.5" /> Restart
                  </button>
                  <button
                    disabled={isBusy}
                    onClick={() => {
                      onSelectInstallProject(p.id);
                      onNavigate('install');
                    }}
                    className="px-3 py-1.5 rounded-lg text-xs font-medium bg-cyan-500/15 hover:bg-cyan-500/25 text-cyan-300 border border-cyan-500/25 flex items-center gap-1.5 disabled:opacity-40"
                  >
                    <Wrench className="w-3.5 h-3.5" /> Install
                  </button>
                  <button
                    disabled={isBusy}
                    onClick={() => void handleInspect(p.id)}
                    className="px-3 py-1.5 rounded-lg text-xs font-medium bg-slate-800 hover:bg-slate-700 text-slate-200 flex items-center gap-1.5 disabled:opacity-40"
                  >
                    <Search className="w-3.5 h-3.5" /> Inspect
                  </button>
                  <button
                    disabled={isBusy}
                    onClick={() => void openConfigure(p)}
                    className="px-3 py-1.5 rounded-lg text-xs font-medium bg-purple-500/15 hover:bg-purple-500/25 text-purple-300 border border-purple-500/25 flex items-center gap-1.5 disabled:opacity-40"
                  >
                    <SlidersHorizontal className="w-3.5 h-3.5" /> Configure
                  </button>
                  <button
                    disabled={isBusy || isRunning}
                    onClick={() => setRemoveTarget(p)}
                    className="ml-auto px-3 py-1.5 rounded-lg text-xs font-medium bg-rose-500/15 hover:bg-rose-500/25 text-rose-300 border border-rose-500/25 flex items-center gap-1.5 disabled:opacity-40"
                  >
                    <Trash2 className="w-3.5 h-3.5" /> Remove
                  </button>
                </div>
              </GlassCard>
            );
          })}
        </div>
      )}

      {/* Add Existing Project Modal */}
      {showAddModal && (
        <div className="fixed inset-0 z-40 flex items-center justify-center bg-black/70 backdrop-blur-sm p-4">
          <div className="glass-card rounded-2xl max-w-lg w-full p-6 border border-white/15">
            <h3 className="text-lg font-semibold text-white mb-4">Add Existing Website</h3>
            <form onSubmit={handleRegister} className="space-y-4">
              <div>
                <label className="block text-xs text-slate-300 mb-1">Project Folder Path</label>
                <div className="flex gap-2">
                  <input
                    required
                    value={folderPath}
                    onChange={(e) => setFolderPath(e.target.value)}
                    placeholder="C:\Projects\MyWebsite"
                    className="flex-1 rounded-xl bg-slate-950/70 border border-slate-700 px-3 py-2 text-sm text-white font-mono"
                  />
                  <button
                    type="button"
                    onClick={() => setShowPicker(true)}
                    className="px-3 py-2 rounded-xl bg-slate-800 hover:bg-slate-700 text-xs text-cyan-300 flex items-center gap-1.5"
                  >
                    <FolderOpen className="w-4 h-4" /> Browse
                  </button>
                  <button
                    type="button"
                    onClick={() => void handleDetectPath()}
                    className="px-3 py-2 rounded-xl bg-purple-600/30 hover:bg-purple-600/50 text-xs text-purple-200 border border-purple-500/30"
                  >
                    Detect
                  </button>
                </div>
              </div>

              {detectedPreview && (
                <div className="p-3 rounded-xl bg-cyan-500/10 border border-cyan-500/25 text-xs space-y-1">
                  <div className="text-cyan-300 font-semibold">Detected: {detectedPreview.framework}</div>
                  <div className="text-slate-300">Package Manager: {detectedPreview.package_manager || 'None'}</div>
                  <div className="text-slate-300 font-mono">Install: {detectedPreview.install_command || 'None'}</div>
                </div>
              )}

              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label className="block text-xs text-slate-300 mb-1">Project Name (optional)</label>
                  <input
                    value={customName}
                    onChange={(e) => setCustomName(e.target.value)}
                    className="w-full rounded-xl bg-slate-950/70 border border-slate-700 px-3 py-2 text-sm text-white"
                  />
                </div>
                <div>
                  <label className="block text-xs text-slate-300 mb-1">Port (auto if blank)</label>
                  <input
                    type="number"
                    min={1}
                    max={65535}
                    value={customPort}
                    onChange={(e) => setCustomPort(e.target.value)}
                    className="w-full rounded-xl bg-slate-950/70 border border-slate-700 px-3 py-2 text-sm text-white"
                  />
                </div>
              </div>

              <div className="flex justify-end gap-2 pt-2">
                <button
                  type="button"
                  onClick={() => setShowAddModal(false)}
                  className="px-4 py-2 rounded-xl text-sm bg-slate-800 text-slate-200"
                >
                  Cancel
                </button>
                <button
                  type="submit"
                  disabled={busyId === 'add'}
                  className="px-4 py-2 rounded-xl text-sm font-semibold bg-gradient-to-r from-cyan-500 to-blue-600 text-white"
                >
                  {busyId === 'add' ? 'Registering...' : 'Register Website'}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}

      {/* New Template Modal */}
      {showTemplateModal && (
        <div className="fixed inset-0 z-40 flex items-center justify-center bg-black/70 backdrop-blur-sm p-4">
          <div className="glass-card rounded-2xl max-w-lg w-full p-6 border border-white/15">
            <h3 className="text-lg font-semibold text-white mb-4">Create Project from Template</h3>
            <form onSubmit={handleCreateTemplate} className="space-y-4">
              <div>
                <label className="block text-xs text-slate-300 mb-1">Project Name</label>
                <input
                  required
                  value={tmplName}
                  onChange={(e) => setTmplName(e.target.value)}
                  placeholder="my-web-app"
                  className="w-full rounded-xl bg-slate-950/70 border border-slate-700 px-3 py-2 text-sm text-white"
                />
              </div>
              <div>
                <label className="block text-xs text-slate-300 mb-1">Template Stack</label>
                <select
                  value={tmplType}
                  onChange={(e) => setTmplType(e.target.value as any)}
                  className="w-full rounded-xl bg-slate-950/70 border border-slate-700 px-3 py-2 text-sm text-white"
                >
                  <option value="static">Static HTML / CSS / JS</option>
                  <option value="express">Node.js + Express.js API</option>
                  <option value="flask">Python + Flask</option>
                  <option value="react-vite">React + Vite</option>
                </select>
              </div>
              <div>
                <label className="block text-xs text-slate-300 mb-1">Destination Directory</label>
                <input
                  required
                  value={tmplDest}
                  onChange={(e) => setTmplDest(e.target.value)}
                  placeholder="C:\Projects\my-web-app"
                  className="w-full rounded-xl bg-slate-950/70 border border-slate-700 px-3 py-2 text-sm text-white font-mono"
                />
              </div>
              <div className="flex justify-end gap-2 pt-2">
                <button
                  type="button"
                  onClick={() => setShowTemplateModal(false)}
                  className="px-4 py-2 rounded-xl text-sm bg-slate-800 text-slate-200"
                >
                  Cancel
                </button>
                <button
                  type="submit"
                  disabled={busyId === 'tmpl'}
                  className="px-4 py-2 rounded-xl text-sm font-semibold bg-gradient-to-r from-purple-500 to-blue-600 text-white"
                >
                  {busyId === 'tmpl' ? 'Creating...' : 'Create & Register'}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}

      {/* Configure Commands & .env Modal */}
      {configTarget && (
        <div className="fixed inset-0 z-40 flex items-center justify-center bg-black/70 backdrop-blur-sm p-4">
          <div className="glass-card rounded-2xl max-w-xl w-full p-6 border border-white/15 space-y-4">
            <div className="flex items-center justify-between">
              <h3 className="text-lg font-semibold text-white">Configure: {configTarget.name}</h3>
              <button
                type="button"
                disabled={busyId === configTarget.id}
                onClick={() => void handleRedetect()}
                className="px-3 py-1.5 rounded-lg text-xs bg-cyan-500/15 hover:bg-cyan-500/25 text-cyan-300 border border-cyan-500/25"
              >
                Re-detect Framework
              </button>
            </div>

            <div className="flex gap-2 border-b border-white/10 pb-2">
              <button
                type="button"
                onClick={() => setConfigTab('commands')}
                className={`px-3 py-1.5 rounded-lg text-xs font-medium ${
                  configTab === 'commands' ? 'bg-cyan-500/20 text-cyan-200' : 'text-slate-400 hover:text-white'
                }`}
              >
                Commands &amp; Port
              </button>
              <button
                type="button"
                onClick={() => setConfigTab('env')}
                className={`px-3 py-1.5 rounded-lg text-xs font-medium ${
                  configTab === 'env' ? 'bg-purple-500/20 text-purple-200' : 'text-slate-400 hover:text-white'
                }`}
              >
                .env Configuration {envMeta && !envMeta.exists && envMeta.source === '.env.example' ? '(Template)' : ''}
              </button>
            </div>

            {configTab === 'commands' ? (
              <form onSubmit={handleSaveCommands} className="space-y-3 text-xs">
                <div>
                  <label className="block text-slate-300 mb-1">Install Command</label>
                  <input
                    value={editInstallCmd}
                    onChange={(e) => setEditInstallCmd(e.target.value)}
                    placeholder="pip install -e .  or  npm install"
                    className="w-full rounded-xl bg-slate-950/70 border border-slate-700 px-3 py-2 text-white font-mono"
                  />
                </div>
                <div>
                  <label className="block text-slate-300 mb-1">Build Command (optional)</label>
                  <input
                    value={editBuildCmd}
                    onChange={(e) => setEditBuildCmd(e.target.value)}
                    placeholder="npm run build"
                    className="w-full rounded-xl bg-slate-950/70 border border-slate-700 px-3 py-2 text-white font-mono"
                  />
                </div>
                <div>
                  <label className="block text-slate-300 mb-1">Start Command (Production)</label>
                  <input
                    value={editProdCmd}
                    onChange={(e) => setEditProdCmd(e.target.value)}
                    placeholder="uvicorn app:app --host 127.0.0.1 --port {PORT}"
                    className="w-full rounded-xl bg-slate-950/70 border border-slate-700 px-3 py-2 text-white font-mono"
                  />
                </div>
                <div className="grid grid-cols-2 gap-3">
                  <div>
                    <label className="block text-slate-300 mb-1">Dev Command</label>
                    <input
                      value={editDevCmd}
                      onChange={(e) => setEditDevCmd(e.target.value)}
                      className="w-full rounded-xl bg-slate-950/70 border border-slate-700 px-3 py-2 text-white font-mono"
                    />
                  </div>
                  <div>
                    <label className="block text-slate-300 mb-1">Assigned Port</label>
                    <input
                      type="number"
                      min={1}
                      max={65535}
                      value={editPort}
                      onChange={(e) => setEditPort(e.target.value)}
                      className="w-full rounded-xl bg-slate-950/70 border border-slate-700 px-3 py-2 text-white font-mono"
                    />
                  </div>
                </div>
                <div className="flex justify-end gap-2 pt-2">
                  <button
                    type="button"
                    onClick={() => setConfigTarget(null)}
                    className="px-4 py-2 rounded-xl bg-slate-800 text-slate-200"
                  >
                    Close
                  </button>
                  <button
                    type="submit"
                    disabled={busyId === configTarget.id}
                    className="px-4 py-2 rounded-xl font-semibold bg-gradient-to-r from-cyan-500 to-blue-600 text-white"
                  >
                    Save Commands
                  </button>
                </div>
              </form>
            ) : (
              <div className="space-y-3 text-xs">
                <p className="text-slate-400">
                  {envMeta?.exists
                    ? 'Editing existing .env file inside project folder.'
                    : envMeta?.source === '.env.example'
                      ? 'Loaded from .env.example. Fill in values and click Save .env to create .env.'
                      : 'No .env file found. Add KEY=VALUE lines below and click Save .env.'}
                </p>
                <textarea
                  rows={10}
                  value={envContent}
                  onChange={(e) => setEnvContent(e.target.value)}
                  placeholder="PORT=8000"
                  className="w-full rounded-xl bg-slate-950/80 border border-slate-700 px-3 py-2 text-cyan-200 font-mono"
                />
                <div className="flex justify-end gap-2">
                  <button
                    type="button"
                    onClick={() => setConfigTarget(null)}
                    className="px-4 py-2 rounded-xl bg-slate-800 text-slate-200"
                  >
                    Close
                  </button>
                  <button
                    type="button"
                    disabled={busyId === configTarget.id}
                    onClick={() => void handleSaveEnv()}
                    className="px-4 py-2 rounded-xl font-semibold bg-gradient-to-r from-purple-500 to-cyan-500 text-white"
                  >
                    Save .env
                  </button>
                </div>
              </div>
            )}
          </div>
        </div>
      )}

      {/* Inspect Modal */}
      {inspectData && (
        <div className="fixed inset-0 z-40 flex items-center justify-center bg-black/70 backdrop-blur-sm p-4">
          <div className="glass-card rounded-2xl max-w-xl w-full p-6 border border-white/15">
            <h3 className="text-lg font-semibold text-white mb-3">
              Inspection: {inspectData.project?.name}
            </h3>
            <pre className="text-xs font-mono bg-slate-950/80 border border-slate-800 rounded-xl p-4 overflow-auto max-h-96 text-cyan-200">
              {JSON.stringify(inspectData.detected, null, 2)}
            </pre>
            <div className="mt-4 flex justify-end">
              <button
                onClick={() => setInspectData(null)}
                className="px-4 py-2 rounded-xl text-sm bg-slate-800 text-white"
              >
                Close
              </button>
            </div>
          </div>
        </div>
      )}

      <DirectoryPickerModal
        open={showPicker}
        onClose={() => setShowPicker(false)}
        onSelect={(p) => {
          setFolderPath(p);
          setDetectedPreview(null);
        }}
      />

      <ConfirmModal
        open={Boolean(removeTarget)}
        title="Remove Project"
        description={`Remove '${removeTarget?.name}' from WEBMASTER registry?`}
        confirmLabel="Remove Project"
        danger
        loading={Boolean(busyId)}
        onCancel={() => {
          setRemoveTarget(null);
          setDeleteFiles(false);
        }}
        onConfirm={() => void handleRemove()}
      >
        <label className="flex items-center gap-2 text-xs text-rose-300 bg-rose-500/10 border border-rose-500/25 rounded-xl p-3 cursor-pointer">
          <input
            type="checkbox"
            checked={deleteFiles}
            onChange={(e) => setDeleteFiles(e.target.checked)}
          />
          Also permanently delete project files at {removeTarget?.path}
        </label>
      </ConfirmModal>
    </div>
  );
}
