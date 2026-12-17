import React, { useEffect, useState } from 'react';
import { Archive, CheckCircle2, Loader2, RotateCcw, ShieldCheck } from 'lucide-react';
import { apiRequest, formatBytes } from '../api/client';
import { ConfirmModal, GlassCard, StatusBadge } from '../components/UiPrimitives';
import type { BackupRecord, ManagedDatabaseRecord, ProjectRecord } from '../types';

export function BackupsPage({
  projects,
  onNotify,
}: {
  projects: ProjectRecord[];
  onNotify: (type: 'success' | 'error' | 'warning' | 'info', msg: string) => void;
}) {
  const [backups, setBackups] = useState<BackupRecord[]>([]);
  const [databases, setDatabases] = useState<ManagedDatabaseRecord[]>([]);
  const [backupType, setBackupType] = useState<'full' | 'database' | 'storage'>('full');
  const [projectId, setProjectId] = useState(projects[0]?.id || '');
  const [databaseId, setDatabaseId] = useState('');
  const [notes, setNotes] = useState('');
  const [creating, setCreating] = useState(false);

  const [previewData, setPreviewData] = useState<any>(null);
  const [restoreTargetDir, setRestoreTargetDir] = useState('');
  const [restoreOverwrite, setRestoreOverwrite] = useState(false);
  const [restoring, setRestoring] = useState(false);

  const load = async () => {
    try {
      const [bkps, dbs] = await Promise.all([
        apiRequest<BackupRecord[]>('/backups'),
        apiRequest<ManagedDatabaseRecord[]>('/databases'),
      ]);
      setBackups(bkps);
      setDatabases(dbs);
      if (!projectId && projects[0]?.id) setProjectId(projects[0].id);
    } catch (err) {
      onNotify('error', err instanceof Error ? err.message : 'Failed to load backups');
    }
  };

  useEffect(() => {
    void load();
  }, []);

  const handleCreate = async (e: React.FormEvent) => {
    e.preventDefault();
    setCreating(true);
    try {
      const rec = await apiRequest<BackupRecord>('/backups', {
        method: 'POST',
        body: {
          backupType,
          projectId: backupType !== 'database' ? projectId || undefined : undefined,
          databaseId: backupType === 'database' ? databaseId || undefined : undefined,
          notes: notes.trim() || undefined,
        },
      });
      onNotify('success', `Created verified backup '${rec.id}' (${rec.file_count} files).`);
      setNotes('');
      await load();
    } catch (err) {
      onNotify('error', err instanceof Error ? err.message : 'Backup creation failed');
    } finally {
      setCreating(false);
    }
  };

  const handleVerify = async (id: string) => {
    try {
      const res = await apiRequest(`/backups/${id}/verify`);
      onNotify(
        res.ok ? 'success' : 'error',
        res.ok ? `Backup '${id}' SHA-256 verified (${res.file_count} files).` : res.error
      );
    } catch (err) {
      onNotify('error', err instanceof Error ? err.message : 'Verification failed');
    }
  };

  const handlePreviewRestore = async (id: string) => {
    try {
      const res = await apiRequest(`/backups/${id}/preview`);
      setRestoreTargetDir('');
      setRestoreOverwrite(false);
      setPreviewData(res);
    } catch (err) {
      onNotify('error', err instanceof Error ? err.message : 'Preview failed');
    }
  };

  const handleConfirmRestore = async () => {
    if (!previewData) return;
    setRestoring(true);
    try {
      const res = await apiRequest(`/backups/${previewData.backup_id}/restore`, {
        method: 'POST',
        body: {
          targetDir: restoreTargetDir.trim() || undefined,
          overwrite: restoreOverwrite,
          confirmed: true,
        },
      });
      onNotify('success', `Restored to: ${res.restored_paths.join(', ')}`);
      setPreviewData(null);
      await load();
    } catch (err) {
      onNotify('error', err instanceof Error ? err.message : 'Restore failed');
    } finally {
      setRestoring(false);
    }
  };

  return (
    <div className="space-y-6">
      <div>
        <h2 className="text-2xl font-bold text-white">Backup &amp; Restore Center</h2>
        <p className="text-sm text-slate-400">
          ZIP archives with SHA-256 manifests, integrity verification, restore previews, and alternate-directory recovery
        </p>
      </div>

      <GlassCard>
        <h3 className="font-semibold text-white mb-3">Create New Backup</h3>
        <form onSubmit={handleCreate} className="grid grid-cols-1 md:grid-cols-4 gap-3 items-end">
          <div>
            <label className="block text-xs text-slate-400 mb-1">Backup Scope</label>
            <select
              value={backupType}
              onChange={(e) => setBackupType(e.target.value as any)}
              className="w-full rounded-xl bg-slate-950/70 border border-slate-700 px-3 py-2 text-sm text-white"
            >
              <option value="full">Full Project + DB + Storage</option>
              <option value="database">Database Only</option>
              <option value="storage">Storage Only</option>
            </select>
          </div>

          {backupType === 'database' ? (
            <div>
              <label className="block text-xs text-slate-400 mb-1">Database</label>
              <select
                required
                value={databaseId}
                onChange={(e) => setDatabaseId(e.target.value)}
                className="w-full rounded-xl bg-slate-950/70 border border-slate-700 px-3 py-2 text-sm text-white"
              >
                <option value="">Select database...</option>
                {databases.map((d) => (
                  <option key={d.id} value={d.id}>
                    {d.name}
                  </option>
                ))}
              </select>
            </div>
          ) : (
            <div>
              <label className="block text-xs text-slate-400 mb-1">
                Project {backupType === 'storage' && '(optional)'}
              </label>
              <select
                required={backupType === 'full'}
                value={projectId}
                onChange={(e) => setProjectId(e.target.value)}
                className="w-full rounded-xl bg-slate-950/70 border border-slate-700 px-3 py-2 text-sm text-white"
              >
                <option value="">{backupType === 'storage' ? 'Global Managed Storage' : 'Select project...'}</option>
                {projects.map((p) => (
                  <option key={p.id} value={p.id}>
                    {p.name}
                  </option>
                ))}
              </select>
            </div>
          )}

          <div>
            <label className="block text-xs text-slate-400 mb-1">Notes (optional)</label>
            <input
              value={notes}
              onChange={(e) => setNotes(e.target.value)}
              placeholder="Pre-release snapshot"
              className="w-full rounded-xl bg-slate-950/70 border border-slate-700 px-3 py-2 text-sm text-white"
            />
          </div>

          <button
            type="submit"
            disabled={creating}
            className="py-2.5 px-4 rounded-xl text-sm font-semibold bg-gradient-to-r from-cyan-500 to-purple-600 text-white hover:brightness-110 flex items-center justify-center gap-2 disabled:opacity-40"
          >
            {creating ? <Loader2 className="w-4 h-4 animate-spin" /> : <Archive className="w-4 h-4" />}
            Create Backup
          </button>
        </form>
      </GlassCard>

      <GlassCard>
        <h3 className="font-semibold text-white mb-3">Backup History</h3>
        <div className="overflow-x-auto">
          <table className="w-full text-left text-xs">
            <thead className="text-slate-400 border-b border-white/10">
              <tr>
                <th className="py-2 pr-4">ID</th>
                <th className="py-2 pr-4">Type</th>
                <th className="py-2 pr-4">Files</th>
                <th className="py-2 pr-4">Size</th>
                <th className="py-2 pr-4">Status</th>
                <th className="py-2 pr-4">Created</th>
                <th className="py-2 text-right">Actions</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-white/5">
              {backups.length === 0 ? (
                <tr>
                  <td colSpan={7} className="py-8 text-center text-slate-500">
                    No backups created yet.
                  </td>
                </tr>
              ) : (
                backups.map((b) => (
                  <tr key={b.id}>
                    <td className="py-2.5 pr-4 font-mono text-cyan-300">{b.id}</td>
                    <td className="py-2.5 pr-4 uppercase">{b.backup_type}</td>
                    <td className="py-2.5 pr-4">{b.file_count}</td>
                    <td className="py-2.5 pr-4">{formatBytes(b.size_bytes)}</td>
                    <td className="py-2.5 pr-4">
                      <StatusBadge status={b.verified ? 'verified' : 'unverified'} />
                    </td>
                    <td className="py-2.5 pr-4 text-slate-400">{new Date(b.created_at).toLocaleString()}</td>
                    <td className="py-2.5 text-right space-x-2">
                      <button
                        onClick={() => void handleVerify(b.id)}
                        className="px-2.5 py-1 rounded-lg bg-slate-800 hover:bg-slate-700 text-slate-200 inline-flex items-center gap-1"
                      >
                        <ShieldCheck className="w-3.5 h-3.5 text-emerald-400" /> Verify
                      </button>
                      <button
                        onClick={() => void handlePreviewRestore(b.id)}
                        className="px-2.5 py-1 rounded-lg bg-cyan-500/15 hover:bg-cyan-500/25 text-cyan-300 inline-flex items-center gap-1"
                      >
                        <RotateCcw className="w-3.5 h-3.5" /> Restore
                      </button>
                    </td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>
      </GlassCard>

      <ConfirmModal
        open={Boolean(previewData)}
        title={`Restore Preview — ${previewData?.backup_id}`}
        description={`Verified: ${previewData?.verified ? 'YES' : 'FAILED'} · ${previewData?.file_count ?? 0} files · Default path: ${previewData?.default_project_path || 'N/A'}`}
        confirmLabel="Confirm Restore"
        loading={restoring}
        onCancel={() => setPreviewData(null)}
        onConfirm={() => void handleConfirmRestore()}
      >
        <div className="space-y-3 text-xs">
          <div>
            <label className="block text-slate-300 mb-1">Alternate Target Directory (optional)</label>
            <input
              value={restoreTargetDir}
              onChange={(e) => setRestoreTargetDir(e.target.value)}
              placeholder="Leave blank to restore to original location"
              className="w-full rounded-xl bg-slate-950/70 border border-slate-700 px-3 py-2 text-white font-mono"
            />
          </div>
          <label className="flex items-center gap-2 text-amber-300 cursor-pointer">
            <input
              type="checkbox"
              checked={restoreOverwrite}
              onChange={(e) => setRestoreOverwrite(e.target.checked)}
            />
            Overwrite existing files at destination (creates safety snapshot first)
          </label>
          <div className="max-h-32 overflow-y-auto bg-slate-950/80 border border-slate-800 rounded-xl p-2 font-mono text-[11px] text-slate-400">
            {(previewData?.files_sample || []).map((f: string) => (
              <div key={f}>{f}</div>
            ))}
          </div>
        </div>
      </ConfirmModal>
    </div>
  );
}
