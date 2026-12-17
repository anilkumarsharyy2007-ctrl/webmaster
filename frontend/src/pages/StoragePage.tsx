import React, { useEffect, useState } from 'react';
import {
  ArrowUp,
  Copy,
  Download,
  File,
  Folder,
  FolderSearch,
  HardDrive,
  Info,
  Move,
  Pencil,
  Search,
  Trash2,
  Upload,
} from 'lucide-react';
import { apiRequest, formatBytes } from '../api/client';
import { ConfirmModal, GlassCard } from '../components/UiPrimitives';
import type { ProjectRecord } from '../types';

export function StoragePage({
  projects,
  onNotify,
}: {
  projects: ProjectRecord[];
  onNotify: (type: 'success' | 'error' | 'warning' | 'info', msg: string) => void;
}) {
  const [selectedProjectId, setSelectedProjectId] = useState('');
  const [relPath, setRelPath] = useState('');
  const [browseData, setBrowseData] = useState<{ root: string; current_path: string; entries: any[] } | null>(null);
  const [summary, setSummary] = useState<any>(null);
  const [searchQuery, setSearchQuery] = useState('');
  const [searchResults, setSearchResults] = useState<any[] | null>(null);
  const [duplicates, setDuplicates] = useState<any[] | null>(null);
  const [missingPaths, setMissingPaths] = useState<any[] | null>(null);
  const [propsModal, setPropsModal] = useState<any>(null);
  const [deleteTarget, setDeleteTarget] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const loadAll = async (projId = selectedProjectId, pathArg = relPath) => {
    try {
      const qs = new URLSearchParams();
      if (pathArg) qs.set('path', pathArg);
      if (projId) qs.set('projectId', projId);
      const [br, sum] = await Promise.all([
        apiRequest(`/storage/browse?${qs.toString()}`),
        apiRequest('/storage'),
      ]);
      setBrowseData(br);
      setSummary(sum);
    } catch (err) {
      onNotify('error', err instanceof Error ? err.message : 'Failed to load storage');
    }
  };

  useEffect(() => {
    void loadAll(selectedProjectId, '');
    setRelPath('');
  }, [selectedProjectId]);

  const navigateTo = (nextPath: string) => {
    setRelPath(nextPath);
    setSearchResults(null);
    void loadAll(selectedProjectId, nextPath);
  };

  const navigateUp = () => {
    if (!relPath) return;
    const parts = relPath.split('/').filter(Boolean);
    parts.pop();
    navigateTo(parts.join('/'));
  };

  const handleUpload = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;
    setBusy(true);
    try {
      const buf = await file.arrayBuffer();
      const bytes = new Uint8Array(buf);
      let binary = '';
      for (let i = 0; i < bytes.byteLength; i += 1) {
        binary += String.fromCharCode(bytes[i]);
      }
      const b64 = btoa(binary);
      const destRel = relPath ? `${relPath}/${file.name}` : file.name;
      await apiRequest('/storage/upload', {
        method: 'POST',
        body: {
          relPath: destRel,
          contentBase64: b64,
          projectId: selectedProjectId || undefined,
          overwrite: true,
        },
      });
      onNotify('success', `Uploaded '${file.name}'.`);
      await loadAll(selectedProjectId, relPath);
    } catch (err) {
      onNotify('error', err instanceof Error ? err.message : 'Upload failed');
    } finally {
      setBusy(false);
      e.target.value = '';
    }
  };

  const handleDownload = (entryPath: string) => {
    const qs = new URLSearchParams({ relPath: entryPath });
    if (selectedProjectId) qs.set('projectId', selectedProjectId);
    window.open(`/api/storage/download?${qs.toString()}`, '_blank');
  };

  const handleRename = async (entryPath: string, currentName: string) => {
    const next = window.prompt('Enter new name:', currentName);
    if (!next || next === currentName) return;
    try {
      await apiRequest('/storage/rename', {
        method: 'POST',
        body: { relPath: entryPath, newName: next, projectId: selectedProjectId || undefined },
      });
      onNotify('success', `Renamed to '${next}'.`);
      await loadAll(selectedProjectId, relPath);
    } catch (err) {
      onNotify('error', err instanceof Error ? err.message : 'Rename failed');
    }
  };

  const handleCopyOrMove = async (mode: 'copy' | 'move', entryPath: string) => {
    const dst = window.prompt(`Enter destination relative path to ${mode}:`, `${entryPath}.${mode}`);
    if (!dst) return;
    try {
      await apiRequest(`/storage/${mode}`, {
        method: 'POST',
        body: {
          srcRelPath: entryPath,
          dstRelPath: dst,
          projectId: selectedProjectId || undefined,
        },
      });
      onNotify('success', `${mode === 'copy' ? 'Copied' : 'Moved'} to '${dst}'.`);
      await loadAll(selectedProjectId, relPath);
    } catch (err) {
      onNotify('error', err instanceof Error ? err.message : `${mode} failed`);
    }
  };

  const handleDelete = async () => {
    if (!deleteTarget) return;
    setBusy(true);
    try {
      await apiRequest('/storage/entry', {
        method: 'DELETE',
        body: { relPath: deleteTarget, projectId: selectedProjectId || undefined, confirmed: true },
      });
      onNotify('info', `Deleted '${deleteTarget}'.`);
      setDeleteTarget(null);
      await loadAll(selectedProjectId, relPath);
    } catch (err) {
      onNotify('error', err instanceof Error ? err.message : 'Delete failed');
    } finally {
      setBusy(false);
    }
  };

  const handleSearch = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!searchQuery.trim()) {
      setSearchResults(null);
      return;
    }
    try {
      const qs = new URLSearchParams({ q: searchQuery.trim() });
      if (selectedProjectId) qs.set('projectId', selectedProjectId);
      const res = await apiRequest<any[]>(`/storage/search?${qs.toString()}`);
      setSearchResults(res);
    } catch (err) {
      onNotify('error', err instanceof Error ? err.message : 'Search failed');
    }
  };

  const handleScanDuplicates = async () => {
    try {
      const qs = selectedProjectId ? `?projectId=${encodeURIComponent(selectedProjectId)}` : '';
      const res = await apiRequest<any[]>(`/storage/duplicates${qs}`);
      setDuplicates(res);
      onNotify('info', `Duplicate scan found ${res.length} duplicate group(s).`);
    } catch (err) {
      onNotify('error', err instanceof Error ? err.message : 'Duplicate scan failed');
    }
  };

  const handleCheckMissing = async () => {
    try {
      const res = await apiRequest<any[]>('/storage/missing');
      setMissingPaths(res);
      onNotify(res.length ? 'warning' : 'success', res.length ? `${res.length} missing path(s) found.` : 'All project files exist.');
    } catch (err) {
      onNotify('error', err instanceof Error ? err.message : 'Missing check failed');
    }
  };

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h2 className="text-2xl font-bold text-white">Local Storage Manager</h2>
          <p className="text-sm text-slate-400">
            Safe file management with path-traversal protection, size tracking, and SHA-256 duplicate detection
          </p>
        </div>
        <div className="flex flex-wrap gap-2">
          <button
            onClick={() => void handleScanDuplicates()}
            className="px-3 py-2 rounded-xl text-xs bg-slate-800 hover:bg-slate-700 text-slate-200 border border-white/10"
          >
            Find Duplicates
          </button>
          <button
            onClick={() => void handleCheckMissing()}
            className="px-3 py-2 rounded-xl text-xs bg-slate-800 hover:bg-slate-700 text-slate-200 border border-white/10"
          >
            Check Missing Paths
          </button>
          <label className="px-4 py-2 rounded-xl text-xs font-semibold bg-gradient-to-r from-cyan-500 to-blue-600 text-white cursor-pointer flex items-center gap-1.5 hover:brightness-110">
            <Upload className="w-3.5 h-3.5" /> {busy ? 'Uploading...' : 'Upload File'}
            <input type="file" className="hidden" disabled={busy} onChange={(e) => void handleUpload(e)} />
          </label>
        </div>
      </div>

      {summary && (
        <div className="grid grid-cols-2 lg:grid-cols-5 gap-3">
          <GlassCard className="p-3.5">
            <div className="text-[11px] text-slate-400 uppercase">Total Footprint</div>
            <div className="text-lg font-bold text-white mt-0.5">{formatBytes(summary.total_bytes)}</div>
          </GlassCard>
          <GlassCard className="p-3.5">
            <div className="text-[11px] text-slate-400 uppercase">Projects</div>
            <div className="text-lg font-bold text-cyan-300 mt-0.5">{formatBytes(summary.projects_total_bytes)}</div>
          </GlassCard>
          <GlassCard className="p-3.5">
            <div className="text-[11px] text-slate-400 uppercase">Managed Storage</div>
            <div className="text-lg font-bold text-blue-300 mt-0.5">{formatBytes(summary.managed_storage_bytes)}</div>
          </GlassCard>
          <GlassCard className="p-3.5">
            <div className="text-[11px] text-slate-400 uppercase">Backups</div>
            <div className="text-lg font-bold text-purple-300 mt-0.5">{formatBytes(summary.backups_bytes)}</div>
          </GlassCard>
          <GlassCard className="p-3.5">
            <div className="text-[11px] text-slate-400 uppercase">Databases</div>
            <div className="text-lg font-bold text-emerald-300 mt-0.5">{formatBytes(summary.databases_bytes)}</div>
          </GlassCard>
        </div>
      )}

      <GlassCard className="space-y-4">
        <div className="flex flex-wrap items-center gap-3">
          <select
            value={selectedProjectId}
            onChange={(e) => setSelectedProjectId(e.target.value)}
            className="rounded-xl bg-slate-950/70 border border-slate-700 px-3 py-2 text-sm text-white min-w-[220px]"
          >
            <option value="">WEBMASTER Managed Storage Root</option>
            {projects.map((p) => (
              <option key={p.id} value={p.id}>
                Project: {p.name}
              </option>
            ))}
          </select>

          <button
            onClick={navigateUp}
            disabled={!relPath}
            className="px-3 py-2 rounded-xl bg-slate-800 hover:bg-slate-700 disabled:opacity-40 text-xs text-slate-200 flex items-center gap-1"
          >
            <ArrowUp className="w-3.5 h-3.5" /> Up
          </button>

          <div className="text-xs font-mono text-cyan-300 bg-slate-950/70 border border-slate-800 px-3 py-2 rounded-xl flex-1 truncate">
            {browseData ? `${browseData.root}${browseData.current_path ? `/${browseData.current_path}` : ''}` : '...'}
          </div>

          <form onSubmit={handleSearch} className="flex gap-1.5">
            <input
              value={searchQuery}
              onChange={(e) => setSearchQuery(e.target.value)}
              placeholder="Search filename..."
              className="rounded-xl bg-slate-950/70 border border-slate-700 px-3 py-1.5 text-xs text-white"
            />
            <button type="submit" className="px-3 py-1.5 rounded-xl bg-slate-800 hover:bg-slate-700 text-xs text-white">
              <Search className="w-3.5 h-3.5" />
            </button>
          </form>
        </div>

        {searchResults ? (
          <div className="space-y-2">
            <div className="flex justify-between text-xs text-slate-400">
              <span>Search results ({searchResults.length})</span>
              <button onClick={() => setSearchResults(null)} className="text-cyan-400 hover:underline">
                Clear search
              </button>
            </div>
            {searchResults.map((m) => (
              <div key={m.relative_path} className="flex items-center justify-between px-3 py-2 rounded-xl bg-slate-950/60 border border-slate-800 text-xs">
                <span className="font-mono text-slate-200">{m.relative_path}</span>
                <span className="text-slate-400">{formatBytes(m.size_bytes)}</span>
              </div>
            ))}
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead className="text-slate-400 border-b border-white/10">
                <tr>
                  <th className="py-2 pr-4">Name</th>
                  <th className="py-2 pr-4">Size</th>
                  <th className="py-2 pr-4">Modified</th>
                  <th className="py-2 text-right">Actions</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-white/5">
                {(browseData?.entries || []).length === 0 ? (
                  <tr>
                    <td colSpan={4} className="py-8 text-center text-slate-500">
                      Directory is empty.
                    </td>
                  </tr>
                ) : (
                  browseData!.entries.map((entry) => (
                    <tr key={entry.relative_path} className="hover:bg-white/[0.02]">
                      <td className="py-2.5 pr-4">
                        <button
                          onClick={() => entry.is_dir && navigateTo(entry.relative_path)}
                          className={`flex items-center gap-2 ${
                            entry.is_dir ? 'text-cyan-300 hover:underline font-medium' : 'text-slate-200'
                          }`}
                        >
                          {entry.is_dir ? <Folder className="w-4 h-4 text-cyan-400" /> : <File className="w-4 h-4 text-slate-400" />}
                          {entry.name}
                        </button>
                      </td>
                      <td className="py-2.5 pr-4 text-slate-400 font-mono">{formatBytes(entry.size_bytes)}</td>
                      <td className="py-2.5 pr-4 text-slate-500">{new Date(entry.modified_at).toLocaleString()}</td>
                      <td className="py-2.5 text-right">
                        <div className="inline-flex items-center gap-1.5">
                          <button
                            title="Properties"
                            onClick={async () => {
                              const qs = new URLSearchParams({ relPath: entry.relative_path });
                              if (selectedProjectId) qs.set('projectId', selectedProjectId);
                              setPropsModal(await apiRequest(`/storage/properties?${qs.toString()}`));
                            }}
                            className="p-1.5 rounded-lg hover:bg-slate-800 text-slate-400 hover:text-white"
                          >
                            <Info className="w-3.5 h-3.5" />
                          </button>
                          {!entry.is_dir && (
                            <button
                              title="Download"
                              onClick={() => handleDownload(entry.relative_path)}
                              className="p-1.5 rounded-lg hover:bg-slate-800 text-slate-400 hover:text-cyan-300"
                            >
                              <Download className="w-3.5 h-3.5" />
                            </button>
                          )}
                          <button
                            title="Rename"
                            onClick={() => void handleRename(entry.relative_path, entry.name)}
                            className="p-1.5 rounded-lg hover:bg-slate-800 text-slate-400 hover:text-white"
                          >
                            <Pencil className="w-3.5 h-3.5" />
                          </button>
                          <button
                            title="Copy"
                            onClick={() => void handleCopyOrMove('copy', entry.relative_path)}
                            className="p-1.5 rounded-lg hover:bg-slate-800 text-slate-400 hover:text-white"
                          >
                            <Copy className="w-3.5 h-3.5" />
                          </button>
                          <button
                            title="Move"
                            onClick={() => void handleCopyOrMove('move', entry.relative_path)}
                            className="p-1.5 rounded-lg hover:bg-slate-800 text-slate-400 hover:text-white"
                          >
                            <Move className="w-3.5 h-3.5" />
                          </button>
                          <button
                            title="Delete"
                            onClick={() => setDeleteTarget(entry.relative_path)}
                            className="p-1.5 rounded-lg hover:bg-rose-500/20 text-slate-400 hover:text-rose-300"
                          >
                            <Trash2 className="w-3.5 h-3.5" />
                          </button>
                        </div>
                      </td>
                    </tr>
                  ))
                )}
              </tbody>
            </table>
          </div>
        )}
      </GlassCard>

      {duplicates && (
        <GlassCard className="space-y-2">
          <div className="flex justify-between items-center">
            <h3 className="font-semibold text-white text-sm">Duplicate File Hash Report</h3>
            <button onClick={() => setDuplicates(null)} className="text-xs text-slate-400">Close</button>
          </div>
          {duplicates.length === 0 ? (
            <p className="text-xs text-emerald-400">No duplicate files found.</p>
          ) : (
            duplicates.map((d) => (
              <div key={d.sha256} className="text-xs p-2.5 rounded-xl bg-amber-500/10 border border-amber-500/25">
                <div className="font-mono text-amber-300">SHA-256: {d.sha256}</div>
                <div className="text-slate-300 mt-1">{d.files.join(', ')}</div>
              </div>
            ))
          )}
        </GlassCard>
      )}

      {missingPaths && (
        <GlassCard className="space-y-2">
          <div className="flex justify-between items-center">
            <h3 className="font-semibold text-white text-sm">Missing File Check</h3>
            <button onClick={() => setMissingPaths(null)} className="text-xs text-slate-400">Close</button>
          </div>
          {missingPaths.length === 0 ? (
            <p className="text-xs text-emerald-400">All project root directories and entry points are present.</p>
          ) : (
            missingPaths.map((m, idx) => (
              <div key={idx} className="text-xs p-2.5 rounded-xl bg-rose-500/10 border border-rose-500/25 text-rose-200">
                {m.project_name} ({m.kind}): missing {m.missing_path}
              </div>
            ))
          )}
        </GlassCard>
      )}

      {propsModal && (
        <div className="fixed inset-0 z-40 flex items-center justify-center bg-black/70 p-4">
          <div className="glass-card rounded-2xl max-w-md w-full p-6 border border-white/15 space-y-3">
            <h3 className="text-base font-semibold text-white">File Properties</h3>
            <pre className="text-xs font-mono bg-slate-950/80 p-3 rounded-xl text-cyan-200 overflow-auto">
              {JSON.stringify(propsModal, null, 2)}
            </pre>
            <div className="flex justify-end">
              <button onClick={() => setPropsModal(null)} className="px-4 py-1.5 rounded-xl text-xs bg-slate-800 text-white">
                Close
              </button>
            </div>
          </div>
        </div>
      )}

      <ConfirmModal
        open={Boolean(deleteTarget)}
        title="Delete File / Folder"
        description={`Permanently delete '${deleteTarget}'?`}
        confirmLabel="Delete"
        danger
        loading={busy}
        onCancel={() => setDeleteTarget(null)}
        onConfirm={() => void handleDelete()}
      />
    </div>
  );
}
