import React, { useCallback, useEffect, useState } from 'react';
import {
  AlertTriangle,
  Archive,
  ArrowUp,
  Copy,
  Download,
  Eye,
  File as FileIcon,
  FilePlus2,
  Folder,
  FolderPlus,
  HardDrive,
  Info,
  Loader2,
  Move,
  Pause,
  Pencil,
  Play,
  RefreshCw,
  RotateCcw,
  Save,
  Search,
  ShieldCheck,
  Trash2,
  Upload,
  Usb,
} from 'lucide-react';
import { Bar, BarChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts';
import { apiRequest, formatBytes } from '../api/client';
import { ConfirmModal, GlassCard, StatCard, StatusBadge } from '../components/UiPrimitives';

type DriveTab = 'files' | 'analytics' | 'backups' | 'settings' | 'history';

export function DrivePage({
  onNotify,
}: {
  onNotify: (type: 'success' | 'error' | 'warning' | 'info', msg: string) => void;
}) {
  const [tab, setTab] = useState<DriveTab>('files');
  const [status, setStatus] = useState<any>(null);
  const [filesData, setFilesData] = useState<{ root: string; current_path: string; entries: any[] } | null>(null);
  const [relPath, setRelPath] = useState('');
  const [search, setSearch] = useState('');
  const [category, setCategory] = useState('all');
  const [sortBy, setSortBy] = useState<'name' | 'size' | 'date'>('name');
  const [sortDir, setSortDir] = useState<'asc' | 'desc'>('asc');
  const [selected, setSelected] = useState<string[]>([]);
  const [dragActive, setDragActive] = useState(false);

  const [allocPath, setAllocPath] = useState('');
  const [allocGb, setAllocGb] = useState('15');
  const [virtualLetter, setVirtualLetter] = useState('W:');
  const [busy, setBusy] = useState(false);

  const [newFolderName, setNewFolderName] = useState('');
  const [showNewFolder, setShowNewFolder] = useState(false);
  const [showNewFile, setShowNewFile] = useState(false);
  const [newFileName, setNewFileName] = useState('');
  const [newFileContent, setNewFileContent] = useState('');

  const [previewModal, setPreviewModal] = useState<any>(null);
  const [propsModal, setPropsModal] = useState<any>(null);
  const [deleteConfirm, setDeleteConfirm] = useState<{ items: string[]; permanent: boolean } | null>(null);

  const [backups, setBackups] = useState<any[]>([]);
  const [operations, setOperations] = useState<any[]>([]);

  const [loadingStatus, setLoadingStatus] = useState(true);
  const [loadingFiles, setLoadingFiles] = useState(true);

  // Settings state
  const [cfgForm, setCfgForm] = useState<Record<string, any>>({});

  const loadStatus = useCallback(async () => {
    setLoadingStatus(true);
    try {
      const st = await apiRequest('/drive/status');
      setStatus(st);
      if (st?.config) {
        setAllocPath((prev) => prev || st.config.primary_path);
        setAllocGb((prev) => prev || String(st.config.allocation_target_gb ?? 15));
        setVirtualLetter(st.config.virtual_drive_letter || 'W:');
        setCfgForm(st.config);
      }
    } catch (err) {
      onNotify('error', err instanceof Error ? err.message : 'Failed to load WEBMASTER DRIVE status');
    } finally {
      setLoadingStatus(false);
    }
  }, [onNotify]);

  const loadFiles = useCallback(async () => {
    setLoadingFiles(true);
    try {
      const qs = new URLSearchParams({
        path: relPath,
        search,
        category,
        sortBy,
        sortDir,
      });
      const res = await apiRequest(`/drive/files?${qs.toString()}`);
      setFilesData(res);
      setSelected([]);
    } catch {
      // keep prior view non-blocking if transient refresh fails
    } finally {
      setLoadingFiles(false);
    }
  }, [relPath, search, category, sortBy, sortDir]);

  const loadSecondaryData = useCallback(async () => {
    try {
      const [bkps, ops] = await Promise.all([
        apiRequest<any[]>('/drive/backups'),
        apiRequest<any[]>('/drive/operations'),
      ]);
      setBackups(bkps);
      setOperations(ops);
    } catch {
      // ignore
    }
  }, []);

  useEffect(() => {
    void loadStatus();
    void loadSecondaryData();
  }, [loadStatus, loadSecondaryData]);

  useEffect(() => {
    void loadFiles();
  }, [loadFiles]);

  const handleAllocate = async (targetPathOverride?: string) => {
    setBusy(true);
    try {
      const res = await apiRequest('/drive/allocate', {
        method: 'POST',
        body: {
          targetPath: targetPathOverride || allocPath.trim(),
          targetGb: Number(allocGb) || 15,
        },
      });
      if (res?.target_path) {
        setAllocPath(res.target_path);
      }
      onNotify('success', `Allocated ${res.target_gb} GB at ${res.target_path}`);
      await Promise.all([loadStatus(), loadFiles()]);
    } catch (err) {
      onNotify('error', err instanceof Error ? err.message : 'Storage allocation failed');
      await loadStatus();
    } finally {
      setBusy(false);
    }
  };

  const uploadSingleFile = async (file: File) => {
    const buf = await file.arrayBuffer();
    const bytes = new Uint8Array(buf);
    let binary = '';
    for (let i = 0; i < bytes.byteLength; i += 1) {
      binary += String.fromCharCode(bytes[i]);
    }
    const dest = relPath ? `${relPath}/${file.name}` : file.name;
    await apiRequest('/drive/upload', {
      method: 'POST',
      body: { relPath: dest, contentBase64: btoa(binary), overwrite: true },
    });
  };

  const handleUploadInput = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const list = e.target.files;
    if (!list || list.length === 0) return;
    setBusy(true);
    try {
      for (const f of Array.from(list)) {
        await uploadSingleFile(f);
      }
      onNotify('success', `Uploaded ${list.length} file(s).`);
      await Promise.all([loadFiles(), loadStatus()]);
    } catch (err) {
      onNotify('error', err instanceof Error ? err.message : 'Upload failed');
    } finally {
      setBusy(false);
      e.target.value = '';
    }
  };

  const handleDrop = async (e: React.DragEvent) => {
    e.preventDefault();
    setDragActive(false);
    const files = Array.from(e.dataTransfer.files || []);
    if (files.length === 0) return;
    setBusy(true);
    try {
      for (const f of files) {
        await uploadSingleFile(f);
      }
      onNotify('success', `Dropped & uploaded ${files.length} file(s).`);
      await Promise.all([loadFiles(), loadStatus()]);
    } catch (err) {
      onNotify('error', err instanceof Error ? err.message : 'Drop upload failed');
    } finally {
      setBusy(false);
    }
  };

  const handleCreateFolder = async (e: React.FormEvent) => {
    e.preventDefault();
    const dest = relPath ? `${relPath}/${newFolderName.trim()}` : newFolderName.trim();
    try {
      await apiRequest('/drive/folder', { method: 'POST', body: { relPath: dest } });
      onNotify('success', `Created folder '${newFolderName.trim()}'.`);
      setShowNewFolder(false);
      setNewFolderName('');
      await Promise.all([loadFiles(), loadStatus()]);
    } catch (err) {
      onNotify('error', err instanceof Error ? err.message : 'Create folder failed');
    }
  };

  const handleCreateFile = async (e: React.FormEvent) => {
    e.preventDefault();
    const dest = relPath ? `${relPath}/${newFileName.trim()}` : newFileName.trim();
    try {
      await apiRequest('/drive/file', {
        method: 'POST',
        body: { relPath: dest, content: newFileContent, overwrite: false },
      });
      onNotify('success', `Created file '${newFileName.trim()}'.`);
      setShowNewFile(false);
      setNewFileName('');
      setNewFileContent('');
      await Promise.all([loadFiles(), loadStatus()]);
    } catch (err) {
      onNotify('error', err instanceof Error ? err.message : 'Create file failed');
    }
  };

  const handleBulkCopyOrMove = async (mode: 'copy' | 'move', items: string[]) => {
    const dest = window.prompt(`Destination folder inside WEBMASTER DRIVE (leave blank for root):`, relPath);
    if (dest === null) return;
    try {
      await apiRequest(`/drive/${mode}`, {
        method: 'POST',
        body: { items, destDirRel: dest.trim() },
      });
      onNotify('success', `${mode === 'copy' ? 'Copied' : 'Moved'} ${items.length} item(s).`);
      await Promise.all([loadFiles(), loadStatus()]);
    } catch (err) {
      onNotify('error', err instanceof Error ? err.message : `${mode} failed`);
    }
  };

  const handleDeleteConfirmed = async () => {
    if (!deleteConfirm) return;
    setBusy(true);
    try {
      await apiRequest('/drive/files', {
        method: 'DELETE',
        body: {
          items: deleteConfirm.items,
          confirmed: true,
          permanent: deleteConfirm.permanent,
        },
      });
      onNotify('info', `Deleted ${deleteConfirm.items.length} item(s).`);
      setDeleteConfirm(null);
      await Promise.all([loadFiles(), loadStatus(), loadSecondaryData()]);
    } catch (err) {
      onNotify('error', err instanceof Error ? err.message : 'Delete failed');
    } finally {
      setBusy(false);
    }
  };

  const handleDesktopIntegration = async (enable: boolean) => {
    setBusy(true);
    try {
      const res = await apiRequest(`/drive/desktop/${enable ? 'enable' : 'disable'}`, {
        method: 'POST',
        body: {},
      });
      onNotify(
        'success',
        enable
          ? `Desktop junction active: ${res.junction_path} -> ${res.target_path}`
          : 'Desktop integration disabled cleanly (files preserved).'
      );
      await Promise.all([loadStatus(), loadFiles()]);
    } catch (err) {
      onNotify('error', err instanceof Error ? err.message : 'Desktop integration update failed');
    } finally {
      setBusy(false);
    }
  };

  const handleRunHealthCheck = async () => {
    setBusy(true);
    try {
      const res = await apiRequest<{ status: string; checks_passed: number; issue_count: number }>('/drive/check');
      onNotify(
        res.status === 'healthy' ? 'success' : 'warning',
        `Drive Health: ${res.status.toUpperCase()} (${res.checks_passed} passed, ${res.issue_count} issues)`
      );
      await loadStatus();
    } catch (err) {
      onNotify('error', err instanceof Error ? err.message : 'Drive check failed');
    } finally {
      setBusy(false);
    }
  };

  const handleVirtualDrive = async (mount: boolean) => {
    setBusy(true);
    try {
      const res = await apiRequest(`/drive/virtual/${mount ? 'mount' : 'unmount'}`, {
        method: 'POST',
        body: { letter: virtualLetter },
      });
      if (mount && !res.mounted) {
        onNotify('warning', res.error || 'Virtual drive unavailable; using folder mode.');
      } else {
        onNotify('success', mount ? `Mounted ${res.letter}` : `Unmounted ${res.letter}`);
      }
      await loadStatus();
    } catch (err) {
      onNotify('error', err instanceof Error ? err.message : 'Virtual drive action failed');
    } finally {
      setBusy(false);
    }
  };

  const toggleSelect = (itemPath: string) => {
    setSelected((prev) => (prev.includes(itemPath) ? prev.filter((x) => x !== itemPath) : [...prev, itemPath]));
  };

  const desktop = status?.desktop || status?.sync;
  const vdrive = status?.virtual_drive;

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <div className="flex items-center gap-2.5">
            <h2 className="text-2xl font-bold text-white">WEBMASTER DRIVE</h2>
            {(loadingStatus || loadingFiles) && (
              <Loader2 className="w-4 h-4 animate-spin text-cyan-400" aria-label="Syncing drive view" />
            )}
          </div>
          <p className="text-sm text-slate-400">
            Virtual Drive (W:\), D:\WEBMASTER-DATA physical backend, 15GB logical quota, and Windows Desktop junction
          </p>
        </div>
        <div className="flex flex-wrap gap-2">
          <button
            disabled={busy}
            onClick={() => void handleRunHealthCheck()}
            className="px-3.5 py-2 rounded-xl text-xs font-semibold bg-emerald-500/15 border border-emerald-500/30 text-emerald-300 hover:bg-emerald-500/25 flex items-center gap-1.5"
          >
            <ShieldCheck className="w-3.5 h-3.5" /> Run Drive Check
          </button>
          {(['files', 'analytics', 'backups', 'settings', 'history'] as DriveTab[]).map((t) => (
            <button
              key={t}
              onClick={() => setTab(t)}
              className={`px-3.5 py-2 rounded-xl text-xs font-semibold capitalize transition ${
                tab === t
                  ? 'bg-gradient-to-r from-cyan-500 to-blue-600 text-white'
                  : 'bg-slate-800/80 text-slate-300 hover:bg-slate-700'
              }`}
            >
              {t}
            </button>
          ))}
        </div>
      </div>

      {/* Warnings */}
      {(status?.warnings || []).length > 0 && (
        <div className="p-3.5 rounded-2xl bg-amber-500/10 border border-amber-500/30 text-xs text-amber-200 space-y-1">
          {status.warnings.map((w: string, i: number) => (
            <div key={i} className="flex items-center gap-2">
              <AlertTriangle className="w-4 h-4 shrink-0 text-amber-400" /> {w}
            </div>
          ))}
        </div>
      )}

      {/* Top KPI Cards */}
      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
        <StatCard
          label="Total Capacity"
          value={status ? formatBytes(status.total_capacity_bytes) : '-'}
          sub={status?.allocation_verified ? '15GB+ Target Verified' : 'Click Allocate to Verify'}
          icon={HardDrive}
          accent="cyan"
        />
        <StatCard
          label="Used / Available"
          value={status ? `${formatBytes(status.used_bytes)} (${status.usage_percent}%)` : '-'}
          sub={status ? `Free: ${formatBytes(status.available_bytes)}` : ''}
          icon={Usb}
          accent="purple"
        />
        <StatCard
          label="Files & Folders"
          value={status ? `${status.file_count} / ${status.folder_count}` : '-'}
          sub={status?.external_connected ? 'External drive connected' : 'Local drive active'}
          icon={Folder}
          accent="blue"
        />
        <StatCard
          label="Desktop Junction"
          value={desktop ? desktop.state.replace('_', ' ').toUpperCase() : '-'}
          sub={desktop ? `${desktop.shared_items_count ?? 0} shared items` : ''}
          icon={RefreshCw}
          accent="emerald"
        />
      </div>

      {/* Allocation, Desktop Sync, & Virtual Drive Controls */}
      <div className="grid grid-cols-1 lg:grid-cols-3 gap-4">
        <GlassCard className="space-y-3">
          <div className="flex items-center justify-between">
            <h3 className="text-sm font-semibold text-white">Storage Allocation (15GB Min)</h3>
            <StatusBadge status={status?.allocation_verified ? 'verified' : 'pending'} />
          </div>
          <div className="flex gap-2">
            <input
              value={allocPath}
              onChange={(e) => setAllocPath(e.target.value)}
              placeholder="D:\WEBMASTER-DATA"
              className="flex-1 rounded-xl bg-slate-950/70 border border-slate-700 px-3 py-1.5 text-xs font-mono text-white"
            />
            <input
              type="number"
              min={15}
              value={allocGb}
              onChange={(e) => setAllocGb(e.target.value)}
              className="w-20 rounded-xl bg-slate-950/70 border border-slate-700 px-2 py-1.5 text-xs font-mono text-cyan-300"
            />
          </div>
          <div className="flex flex-wrap gap-1.5">
            {(status?.drives || []).map((d: any) => (
              <button
                key={d.root}
                onClick={() => setAllocPath(`${d.root}WEBMASTER-DATA`)}
                className={`px-2 py-1 rounded-lg text-[11px] border ${
                  d.meets_target
                    ? 'bg-emerald-500/10 border-emerald-500/30 text-emerald-300'
                    : 'bg-rose-500/10 border-rose-500/30 text-rose-300'
                }`}
              >
                {d.letter} ({formatBytes(d.free_bytes)} free)
              </button>
            ))}
          </div>
          <button
            disabled={busy}
            onClick={() => void handleAllocate()}
            className="w-full py-2 rounded-xl text-xs font-semibold bg-gradient-to-r from-cyan-500 to-blue-600 text-white hover:brightness-110 disabled:opacity-40 flex items-center justify-center gap-2"
          >
            {busy ? (
              <>
                <Loader2 className="w-3.5 h-3.5 animate-spin" /> Verifying &amp; Setting...
              </>
            ) : (
              'Verify Space & Set Quota'
            )}
          </button>
        </GlassCard>

        <GlassCard className="space-y-3">
          <div className="flex items-center justify-between">
            <h3 className="text-sm font-semibold text-white">Desktop Junction Integration</h3>
            <StatusBadge status={desktop?.state || 'disabled'} />
          </div>
          <p className="text-[11px] font-mono text-slate-400 break-all">
            {desktop?.junction_path || 'Desktop\\WEBMASTER DRIVE'} ↔ {desktop?.target_path || 'D:\\WEBMASTER-DATA\\Desktop'}
          </p>
          <div className="flex gap-2">
            <button
              disabled={busy || desktop?.enabled}
              onClick={() => void handleDesktopIntegration(true)}
              className="flex-1 py-2 rounded-xl text-xs font-semibold bg-emerald-600/80 hover:bg-emerald-500 text-white flex items-center justify-center gap-1.5 disabled:opacity-40"
            >
              <Play className="w-3.5 h-3.5" /> Enable Junction
            </button>
            <button
              disabled={busy || !desktop?.junction_exists}
              onClick={() => void handleDesktopIntegration(false)}
              className="flex-1 py-2 rounded-xl text-xs font-semibold bg-amber-600/80 hover:bg-amber-500 text-white flex items-center justify-center gap-1.5 disabled:opacity-40"
            >
              <Pause className="w-3.5 h-3.5" /> Disable
            </button>
          </div>
          <p className="text-[11px] text-slate-500">
            Shared directly via Windows NTFS junction (zero duplicate copies).
          </p>
        </GlassCard>

        <GlassCard className="space-y-3">
          <div className="flex items-center justify-between">
            <h3 className="text-sm font-semibold text-white">Virtual Drive (WinFsp / W:)</h3>
            <StatusBadge status={vdrive?.mounted ? vdrive.mode : 'unmounted'} />
          </div>
          <p className="text-xs text-slate-400">
            WinFsp Driver: <span className={vdrive?.winfsp?.available ? 'text-emerald-300' : 'text-amber-300'}>
              {vdrive?.winfsp?.available ? 'Available' : 'Not Installed (Fallback Ready)'}
            </span>
          </p>
          <div className="flex gap-2">
            <input
              value={virtualLetter}
              onChange={(e) => setVirtualLetter(e.target.value)}
              className="w-20 rounded-xl bg-slate-950/70 border border-slate-700 px-3 py-1.5 text-xs font-mono text-white"
            />
            <button
              disabled={busy}
              onClick={() => void handleVirtualDrive(true)}
              className="flex-1 py-2 rounded-xl text-xs font-semibold bg-purple-600/80 hover:bg-purple-500 text-white"
            >
              Mount {virtualLetter}
            </button>
            <button
              disabled={busy || !vdrive?.mounted}
              onClick={() => void handleVirtualDrive(false)}
              className="px-3 py-2 rounded-xl text-xs bg-slate-800 hover:bg-slate-700 text-slate-200 disabled:opacity-40"
            >
              Unmount
            </button>
          </div>
        </GlassCard>
      </div>

      {/* TAB: FILES */}
      {tab === 'files' && (
        <GlassCard className="space-y-4">
          <div
            onDragOver={(e) => {
              e.preventDefault();
              setDragActive(true);
            }}
            onDragLeave={() => setDragActive(false)}
            onDrop={(e) => void handleDrop(e)}
            className={`rounded-2xl border-2 border-dashed p-4 text-center text-xs transition ${
              dragActive ? 'border-cyan-400 bg-cyan-500/10 text-cyan-200' : 'border-white/10 text-slate-400'
            }`}
          >
            Drag &amp; drop files here to upload directly into WEBMASTER DRIVE
          </div>

          <div className="flex flex-wrap items-center gap-2.5">
            <button
              disabled={!relPath}
              onClick={() => {
                const parts = relPath.split('/').filter(Boolean);
                parts.pop();
                setRelPath(parts.join('/'));
              }}
              className="px-3 py-2 rounded-xl bg-slate-800 hover:bg-slate-700 disabled:opacity-40 text-xs text-white flex items-center gap-1"
            >
              <ArrowUp className="w-3.5 h-3.5" /> Up
            </button>
            <div className="flex-1 min-w-[200px] px-3 py-2 rounded-xl bg-slate-950/70 border border-slate-800 text-xs font-mono text-cyan-300 truncate">
              {filesData ? `${filesData.root}/${filesData.current_path}` : status?.config?.primary_path}
            </div>
            <button
              onClick={() => setShowNewFolder(true)}
              className="px-3 py-2 rounded-xl bg-slate-800 hover:bg-slate-700 text-xs text-white flex items-center gap-1.5"
            >
              <FolderPlus className="w-3.5 h-3.5 text-cyan-400" /> New Folder
            </button>
            <button
              onClick={() => setShowNewFile(true)}
              className="px-3 py-2 rounded-xl bg-slate-800 hover:bg-slate-700 text-xs text-white flex items-center gap-1.5"
            >
              <FilePlus2 className="w-3.5 h-3.5 text-purple-400" /> New File
            </button>
            <label className="px-3 py-2 rounded-xl bg-gradient-to-r from-cyan-500 to-blue-600 text-xs font-semibold text-white cursor-pointer flex items-center gap-1.5">
              <Upload className="w-3.5 h-3.5" /> Upload
              <input type="file" multiple className="hidden" onChange={(e) => void handleUploadInput(e)} />
            </label>
          </div>

          <div className="flex flex-wrap items-center gap-2.5">
            <div className="relative flex-1 min-w-[180px]">
              <Search className="w-3.5 h-3.5 text-slate-500 absolute left-3 top-2.5" />
              <input
                value={search}
                onChange={(e) => setSearch(e.target.value)}
                placeholder="Search files & folders..."
                className="w-full pl-8 pr-3 py-2 rounded-xl bg-slate-950/70 border border-slate-700 text-xs text-white"
              />
            </div>
            <select
              value={category}
              onChange={(e) => setCategory(e.target.value)}
              className="rounded-xl bg-slate-950/70 border border-slate-700 px-3 py-2 text-xs text-white"
            >
              <option value="all">All Categories</option>
              <option value="documents">Documents</option>
              <option value="images">Images</option>
              <option value="videos">Videos</option>
              <option value="audio">Audio</option>
              <option value="code">Code</option>
              <option value="archives">Archives</option>
              <option value="other">Other</option>
            </select>
            <select
              value={sortBy}
              onChange={(e) => setSortBy(e.target.value as any)}
              className="rounded-xl bg-slate-950/70 border border-slate-700 px-3 py-2 text-xs text-white"
            >
              <option value="name">Sort: Name</option>
              <option value="size">Sort: Size</option>
              <option value="date">Sort: Date</option>
            </select>
            <button
              onClick={() => setSortDir((d) => (d === 'asc' ? 'desc' : 'asc'))}
              className="px-3 py-2 rounded-xl bg-slate-800 text-xs text-slate-200 uppercase"
            >
              {sortDir}
            </button>
          </div>

          {selected.length > 0 && (
            <div className="flex flex-wrap items-center gap-2 p-2.5 rounded-xl bg-cyan-500/10 border border-cyan-500/30 text-xs">
              <span className="text-cyan-200 font-semibold">{selected.length} selected</span>
              <button
                onClick={() => void handleBulkCopyOrMove('copy', selected)}
                className="px-2.5 py-1 rounded-lg bg-slate-800 text-white"
              >
                Copy Selected
              </button>
              <button
                onClick={() => void handleBulkCopyOrMove('move', selected)}
                className="px-2.5 py-1 rounded-lg bg-slate-800 text-white"
              >
                Move Selected
              </button>
              <button
                onClick={() => setDeleteConfirm({ items: selected, permanent: false })}
                className="px-2.5 py-1 rounded-lg bg-rose-600/80 text-white"
              >
                Delete Selected
              </button>
            </div>
          )}

          <div className="overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead className="text-slate-400 border-b border-white/10">
                <tr>
                  <th className="py-2 w-8"></th>
                  <th className="py-2 pr-4">Name</th>
                  <th className="py-2 pr-4">Category</th>
                  <th className="py-2 pr-4">Size</th>
                  <th className="py-2 pr-4">Modified</th>
                  <th className="py-2 text-right">Actions</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-white/5">
                {(filesData?.entries || []).length === 0 ? (
                  <tr>
                    <td colSpan={6} className="py-8 text-center text-slate-500">
                      {status?.primary_connected ? 'Folder is empty.' : 'Primary drive is not initialized or disconnected.'}
                    </td>
                  </tr>
                ) : (
                  filesData!.entries.map((entry) => (
                    <tr key={entry.relative_path} className="hover:bg-white/[0.02]">
                      <td className="py-2">
                        <input
                          type="checkbox"
                          checked={selected.includes(entry.relative_path)}
                          onChange={() => toggleSelect(entry.relative_path)}
                        />
                      </td>
                      <td className="py-2.5 pr-4">
                        <button
                          onClick={() => entry.is_dir && setRelPath(entry.relative_path)}
                          className={`flex items-center gap-2 ${entry.is_dir ? 'text-cyan-300 font-medium hover:underline' : 'text-slate-200'}`}
                        >
                          {entry.is_dir ? <Folder className="w-4 h-4 text-cyan-400" /> : <FileIcon className="w-4 h-4 text-slate-400" />}
                          {entry.name}
                        </button>
                      </td>
                      <td className="py-2.5 pr-4 text-slate-400 capitalize">{entry.category}</td>
                      <td className="py-2.5 pr-4 font-mono text-slate-400">{formatBytes(entry.size_bytes)}</td>
                      <td className="py-2.5 pr-4 text-slate-500">{new Date(entry.modified_at).toLocaleString()}</td>
                      <td className="py-2.5 text-right">
                        <div className="inline-flex items-center gap-1">
                          {!entry.is_dir && (
                            <button
                              title="Preview"
                              onClick={async () => {
                                setPreviewModal(
                                  await apiRequest(`/drive/preview?relPath=${encodeURIComponent(entry.relative_path)}`)
                                );
                              }}
                              className="p-1.5 rounded-lg hover:bg-slate-800 text-slate-400 hover:text-cyan-300"
                            >
                              <Eye className="w-3.5 h-3.5" />
                            </button>
                          )}
                          {!entry.is_dir && (
                            <button
                              title="Download"
                              onClick={() =>
                                window.open(`/api/drive/download?relPath=${encodeURIComponent(entry.relative_path)}`, '_blank')
                              }
                              className="p-1.5 rounded-lg hover:bg-slate-800 text-slate-400 hover:text-white"
                            >
                              <Download className="w-3.5 h-3.5" />
                            </button>
                          )}
                          <button
                            title="Properties"
                            onClick={async () => {
                              setPropsModal(
                                await apiRequest(`/drive/properties?relPath=${encodeURIComponent(entry.relative_path)}`)
                              );
                            }}
                            className="p-1.5 rounded-lg hover:bg-slate-800 text-slate-400 hover:text-white"
                          >
                            <Info className="w-3.5 h-3.5" />
                          </button>
                          <button
                            title="Rename"
                            onClick={async () => {
                              const next = window.prompt('Rename to:', entry.name);
                              if (!next || next === entry.name) return;
                              try {
                                await apiRequest('/drive/rename', {
                                  method: 'POST',
                                  body: { relPath: entry.relative_path, newName: next },
                                });
                                await Promise.all([loadFiles(), loadStatus()]);
                              } catch (err) {
                                onNotify('error', err instanceof Error ? err.message : 'Rename failed');
                              }
                            }}
                            className="p-1.5 rounded-lg hover:bg-slate-800 text-slate-400 hover:text-white"
                          >
                            <Pencil className="w-3.5 h-3.5" />
                          </button>
                          <button
                            title="Copy"
                            onClick={() => void handleBulkCopyOrMove('copy', [entry.relative_path])}
                            className="p-1.5 rounded-lg hover:bg-slate-800 text-slate-400 hover:text-white"
                          >
                            <Copy className="w-3.5 h-3.5" />
                          </button>
                          <button
                            title="Move"
                            onClick={() => void handleBulkCopyOrMove('move', [entry.relative_path])}
                            className="p-1.5 rounded-lg hover:bg-slate-800 text-slate-400 hover:text-white"
                          >
                            <Move className="w-3.5 h-3.5" />
                          </button>
                          <button
                            title="Delete"
                            onClick={() => setDeleteConfirm({ items: [entry.relative_path], permanent: false })}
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
        </GlassCard>
      )}

      {/* TAB: ANALYTICS */}
      {tab === 'analytics' && status && (
        <div className="grid grid-cols-1 lg:grid-cols-2 gap-5">
          <GlassCard className="lg:col-span-2">
            <h3 className="font-semibold text-white mb-3">Storage Categories</h3>
            <div className="h-56">
              <ResponsiveContainer width="100%" height="100%">
                <BarChart data={status.categories}>
                  <CartesianGrid strokeDasharray="3 3" stroke="rgba(148,163,184,0.1)" />
                  <XAxis dataKey="name" stroke="#94a3b8" fontSize={12} />
                  <YAxis stroke="#94a3b8" fontSize={11} tickFormatter={(v) => formatBytes(Number(v))} />
                  <Tooltip
                    formatter={(v: any) => formatBytes(Number(v))}
                    contentStyle={{ backgroundColor: '#090f24', border: '1px solid rgba(56,189,248,0.3)', borderRadius: '12px' }}
                  />
                  <Bar dataKey="bytes" fill="#8b5cf6" radius={[8, 8, 0, 0]} />
                </BarChart>
              </ResponsiveContainer>
            </div>
          </GlassCard>

          <GlassCard>
            <h3 className="font-semibold text-white mb-3">Largest Files</h3>
            <div className="space-y-2 text-xs">
              {status.largest_files.length === 0 ? (
                <p className="text-slate-500">No files indexed yet.</p>
              ) : (
                status.largest_files.map((f: any) => (
                  <div key={f.relative_path} className="flex justify-between p-2 rounded-xl bg-slate-950/60">
                    <span className="font-mono text-slate-200 truncate">{f.relative_path}</span>
                    <span className="text-cyan-300 font-mono shrink-0">{formatBytes(f.size_bytes)}</span>
                  </div>
                ))
              )}
            </div>
          </GlassCard>

          <GlassCard>
            <h3 className="font-semibold text-white mb-3">Recent Files</h3>
            <div className="space-y-2 text-xs">
              {status.recent_files.length === 0 ? (
                <p className="text-slate-500">No recent files.</p>
              ) : (
                status.recent_files.map((f: any) => (
                  <div key={f.relative_path} className="flex justify-between p-2 rounded-xl bg-slate-950/60">
                    <span className="font-mono text-slate-200 truncate">{f.relative_path}</span>
                    <span className="text-slate-400 shrink-0">{new Date(f.modified_at).toLocaleString()}</span>
                  </div>
                ))
              )}
            </div>
          </GlassCard>
        </div>
      )}

      {/* TAB: BACKUPS & INTEGRITY */}
      {tab === 'backups' && (
        <GlassCard className="space-y-4">
          <div className="flex flex-wrap gap-2.5">
            <button
              disabled={busy}
              onClick={async () => {
                setBusy(true);
                try {
                  const res = await apiRequest('/drive/backups', { method: 'POST', body: {} });
                  onNotify('success', `Created Drive backup ${res.id} (${res.file_count} files)`);
                  await loadSecondaryData();
                } catch (err) {
                  onNotify('error', err instanceof Error ? err.message : 'Drive backup failed');
                } finally {
                  setBusy(false);
                }
              }}
              className="px-4 py-2 rounded-xl text-xs font-semibold bg-gradient-to-r from-cyan-500 to-purple-600 text-white flex items-center gap-1.5"
            >
              <Archive className="w-4 h-4" /> Create Drive Backup
            </button>
            <button
              disabled={busy}
              onClick={async () => {
                await apiRequest('/drive/index', { method: 'POST', body: {} });
                const ver = await apiRequest('/drive/verify');
                onNotify(ver.ok ? 'success' : 'error', ver.ok ? `Integrity OK (${ver.checked_files} files)` : 'Integrity mismatch found');
                await loadStatus();
              }}
              className="px-4 py-2 rounded-xl text-xs bg-slate-800 hover:bg-slate-700 text-emerald-300 flex items-center gap-1.5"
            >
              <ShieldCheck className="w-4 h-4" /> Index &amp; Verify SHA-256
            </button>
          </div>

          <div className="space-y-2 text-xs">
            {backups.length === 0 ? (
              <p className="text-slate-500">No Drive backups created yet.</p>
            ) : (
              backups.map((b) => (
                <div key={b.id} className="flex items-center justify-between p-3 rounded-xl bg-slate-950/60 border border-white/5">
                  <div>
                    <div className="font-mono text-cyan-300">{b.id}</div>
                    <div className="text-slate-400">{b.file_count} files · {formatBytes(b.size_bytes)} · {new Date(b.created_at).toLocaleString()}</div>
                  </div>
                  <button
                    onClick={async () => {
                      const ok = window.confirm(`Restore Drive backup ${b.id} (overwrite existing files)?`);
                      if (!ok) return;
                      await apiRequest(`/drive/backups/${b.id}/restore`, {
                        method: 'POST',
                        body: { overwrite: true, confirmed: true },
                      });
                      onNotify('success', `Restored Drive backup ${b.id}`);
                      await Promise.all([loadStatus(), loadFiles()]);
                    }}
                    className="px-3 py-1.5 rounded-lg bg-cyan-500/15 text-cyan-300 flex items-center gap-1"
                  >
                    <RotateCcw className="w-3.5 h-3.5" /> Restore
                  </button>
                </div>
              ))
            )}
          </div>
        </GlassCard>
      )}

      {/* TAB: SETTINGS */}
      {tab === 'settings' && (
        <GlassCard className="space-y-4 max-w-3xl text-xs">
          <h3 className="text-base font-semibold text-white">WEBMASTER DRIVE Settings</h3>
          <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
            {[
              { label: 'Primary Storage Location', key: 'primary_path' },
              { label: 'Secondary Storage Location', key: 'secondary_path' },
              { label: 'External HDD/SSD Location', key: 'external_path' },
              { label: 'Desktop Sync Folder', key: 'desktop_sync_path' },
            ].map((item) => (
              <div key={item.key}>
                <label className="block text-slate-400 mb-1">{item.label}</label>
                <input
                  value={cfgForm[item.key] || ''}
                  onChange={(e) => setCfgForm({ ...cfgForm, [item.key]: e.target.value || null })}
                  className="w-full rounded-xl bg-slate-950/70 border border-slate-700 px-3 py-2 text-white font-mono"
                />
              </div>
            ))}
            <div>
              <label className="block text-slate-400 mb-1">Allocation Target (GB, min 15)</label>
              <input
                type="number"
                min={15}
                value={cfgForm.allocation_target_gb ?? 15}
                onChange={(e) => setCfgForm({ ...cfgForm, allocation_target_gb: Number(e.target.value) })}
                className="w-full rounded-xl bg-slate-950/70 border border-slate-700 px-3 py-2 text-white"
              />
            </div>
            <div>
              <label className="block text-slate-400 mb-1">Warning Threshold (%)</label>
              <input
                type="number"
                min={10}
                max={99}
                value={cfgForm.warning_threshold_percent ?? 85}
                onChange={(e) => setCfgForm({ ...cfgForm, warning_threshold_percent: Number(e.target.value) })}
                className="w-full rounded-xl bg-slate-950/70 border border-slate-700 px-3 py-2 text-white"
              />
            </div>
          </div>
          <label className="flex items-center gap-2 text-slate-200 cursor-pointer">
            <input
              type="checkbox"
              checked={Boolean(cfgForm.auto_backup)}
              onChange={(e) => setCfgForm({ ...cfgForm, auto_backup: e.target.checked })}
            />
            Automatic backup protection enabled
          </label>
          <div className="flex flex-wrap gap-2.5">
            <button
              onClick={async () => {
                try {
                  await apiRequest('/drive/config', {
                    method: 'PUT',
                    body: {
                      primary_path: cfgForm.primary_path,
                      secondary_path: cfgForm.secondary_path || null,
                      external_path: cfgForm.external_path || null,
                      desktop_sync_path: cfgForm.desktop_sync_path,
                      allocation_target_gb: Number(cfgForm.allocation_target_gb),
                      warning_threshold_percent: Number(cfgForm.warning_threshold_percent),
                      auto_backup: Boolean(cfgForm.auto_backup),
                    },
                  });
                  onNotify('success', 'Saved WEBMASTER DRIVE settings.');
                  await loadStatus();
                } catch (err) {
                  onNotify('error', err instanceof Error ? err.message : 'Failed to save Drive settings');
                }
              }}
              className="px-4 py-2 rounded-xl font-semibold bg-gradient-to-r from-cyan-500 to-blue-600 text-white inline-flex items-center gap-1.5"
            >
              <Save className="w-4 h-4" /> Save Settings
            </button>
            <button
              onClick={async () => {
                const enable = !cfgForm.startup_enabled;
                const ok = window.confirm(
                  `${enable ? 'Enable' : 'Disable'} WEBMASTER DRIVE recovery on Windows startup?`
                );
                if (!ok) return;
                await apiRequest('/drive/startup', {
                  method: 'POST',
                  body: { enable, confirmed: true },
                });
                onNotify('success', `Windows startup recovery ${enable ? 'enabled' : 'disabled'}.`);
                await loadStatus();
              }}
              className="px-4 py-2 rounded-xl font-semibold bg-slate-800 hover:bg-slate-700 text-cyan-300"
            >
              {cfgForm.startup_enabled ? 'Disable Windows Startup' : 'Enable Windows Startup'}
            </button>
          </div>
        </GlassCard>
      )}

      {/* TAB: HISTORY */}
      {tab === 'history' && (
        <GlassCard className="space-y-2 text-xs max-h-96 overflow-y-auto">
          <h3 className="text-base font-semibold text-white mb-2">Operation History</h3>
          {operations.map((op) => (
            <div key={op.id} className="flex justify-between p-2.5 rounded-xl bg-slate-950/60 border border-white/5">
              <div>
                <span className="font-mono text-cyan-300">{op.action}</span>{' '}
                <span className="text-slate-300">{op.source_path || ''} {op.dest_path ? `-> ${op.dest_path}` : ''}</span>
              </div>
              <StatusBadge status={op.status} />
            </div>
          ))}
        </GlassCard>
      )}

      {/* Modals */}
      {showNewFolder && (
        <div className="fixed inset-0 z-40 flex items-center justify-center bg-black/70 p-4">
          <form onSubmit={handleCreateFolder} className="glass-card rounded-2xl max-w-sm w-full p-6 border border-white/15 space-y-4">
            <h3 className="text-base font-semibold text-white">Create Folder</h3>
            <input
              required
              value={newFolderName}
              onChange={(e) => setNewFolderName(e.target.value)}
              placeholder="assets"
              className="w-full rounded-xl bg-slate-950/70 border border-slate-700 px-3 py-2 text-sm text-white"
            />
            <div className="flex justify-end gap-2">
              <button type="button" onClick={() => setShowNewFolder(false)} className="px-3 py-1.5 rounded-xl text-xs bg-slate-800 text-slate-200">Cancel</button>
              <button type="submit" className="px-4 py-1.5 rounded-xl text-xs font-semibold bg-cyan-600 text-white">Create</button>
            </div>
          </form>
        </div>
      )}

      {showNewFile && (
        <div className="fixed inset-0 z-40 flex items-center justify-center bg-black/70 p-4">
          <form onSubmit={handleCreateFile} className="glass-card rounded-2xl max-w-md w-full p-6 border border-white/15 space-y-3">
            <h3 className="text-base font-semibold text-white">Create File</h3>
            <input
              required
              value={newFileName}
              onChange={(e) => setNewFileName(e.target.value)}
              placeholder="notes.txt"
              className="w-full rounded-xl bg-slate-950/70 border border-slate-700 px-3 py-2 text-sm text-white"
            />
            <textarea
              rows={5}
              value={newFileContent}
              onChange={(e) => setNewFileContent(e.target.value)}
              placeholder="File content..."
              className="w-full rounded-xl bg-slate-950/70 border border-slate-700 px-3 py-2 text-xs font-mono text-white"
            />
            <div className="flex justify-end gap-2">
              <button type="button" onClick={() => setShowNewFile(false)} className="px-3 py-1.5 rounded-xl text-xs bg-slate-800 text-slate-200">Cancel</button>
              <button type="submit" className="px-4 py-1.5 rounded-xl text-xs font-semibold bg-purple-600 text-white">Create</button>
            </div>
          </form>
        </div>
      )}

      {previewModal && (
        <div className="fixed inset-0 z-40 flex items-center justify-center bg-black/70 p-4">
          <div className="glass-card rounded-2xl max-w-2xl w-full p-6 border border-white/15 space-y-3">
            <h3 className="text-base font-semibold text-white">Preview: {previewModal.name}</h3>
            {previewModal.kind === 'image' ? (
              <img src={previewModal.data_url} alt={previewModal.name} className="max-h-96 rounded-xl mx-auto" />
            ) : previewModal.kind === 'text' ? (
              <pre className="max-h-96 overflow-auto rounded-xl bg-slate-950/80 p-3 text-xs font-mono text-cyan-200">{previewModal.text}</pre>
            ) : (
              <p className="text-xs text-slate-400">{previewModal.message}</p>
            )}
            <div className="flex justify-end">
              <button onClick={() => setPreviewModal(null)} className="px-4 py-1.5 rounded-xl text-xs bg-slate-800 text-white">Close</button>
            </div>
          </div>
        </div>
      )}

      {propsModal && (
        <div className="fixed inset-0 z-40 flex items-center justify-center bg-black/70 p-4">
          <div className="glass-card rounded-2xl max-w-md w-full p-6 border border-white/15 space-y-3">
            <h3 className="text-base font-semibold text-white">Properties</h3>
            <pre className="text-xs font-mono bg-slate-950/80 p-3 rounded-xl text-cyan-200 overflow-auto">{JSON.stringify(propsModal, null, 2)}</pre>
            <div className="flex justify-end">
              <button onClick={() => setPropsModal(null)} className="px-4 py-1.5 rounded-xl text-xs bg-slate-800 text-white">Close</button>
            </div>
          </div>
        </div>
      )}

      <ConfirmModal
        open={Boolean(deleteConfirm)}
        title="Delete from WEBMASTER DRIVE"
        description={`Delete ${deleteConfirm?.items.length || 0} item(s)? By default items move to .wm_recycle for recovery.`}
        confirmLabel="Confirm Delete"
        danger
        loading={busy}
        onCancel={() => setDeleteConfirm(null)}
        onConfirm={() => void handleDeleteConfirmed()}
      >
        {deleteConfirm && (
          <label className="flex items-center gap-2 text-xs text-rose-300 cursor-pointer">
            <input
              type="checkbox"
              checked={deleteConfirm.permanent}
              onChange={(e) => setDeleteConfirm({ ...deleteConfirm, permanent: e.target.checked })}
            />
            Permanently delete (skip .wm_recycle)
          </label>
        )}
      </ConfirmModal>
    </div>
  );
}
