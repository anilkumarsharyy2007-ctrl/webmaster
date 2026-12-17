import React, { useEffect, useState } from 'react';
import { ArrowUp, Folder, HardDrive, Loader2, Sparkles, X } from 'lucide-react';
import { apiRequest } from '../api/client';

interface BrowseEntry {
  name: string;
  path: string;
  is_project_hint?: boolean;
}

export function DirectoryPickerModal({
  open,
  onClose,
  onSelect,
}: {
  open: boolean;
  onClose: () => void;
  onSelect: (selectedPath: string) => void;
}) {
  const [currentPath, setCurrentPath] = useState('');
  const [parentPath, setParentPath] = useState<string | null>(null);
  const [roots, setRoots] = useState<Array<{ name: string; path: string }>>([]);
  const [entries, setEntries] = useState<BrowseEntry[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const loadDir = async (target?: string) => {
    setLoading(true);
    setError(null);
    try {
      const qs = target ? `?path=${encodeURIComponent(target)}` : '';
      const res = await apiRequest<{
        current_path: string;
        parent_path: string | null;
        roots?: Array<{ name: string; path: string }>;
        entries: BrowseEntry[];
      }>(`/fs/browse${qs}`);
      setCurrentPath(res.current_path);
      setParentPath(res.parent_path);
      if (res.roots) setRoots(res.roots);
      setEntries(res.entries || []);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to browse directory');
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    if (open) {
      void loadDir();
    }
  }, [open]);

  if (!open) return null;

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 backdrop-blur-sm p-4">
      <div className="glass-card rounded-2xl max-w-2xl w-full p-6 border border-white/15">
        <div className="flex items-center justify-between mb-4">
          <h3 className="text-lg font-semibold text-white">Select Project Folder</h3>
          <button onClick={onClose} className="text-slate-400 hover:text-white">
            <X className="w-5 h-5" />
          </button>
        </div>

        <div className="flex flex-wrap gap-2 mb-3">
          {roots.map((r) => (
            <button
              key={r.path}
              onClick={() => void loadDir(r.path)}
              className="px-2.5 py-1 rounded-lg text-xs bg-slate-800/80 hover:bg-slate-700 text-slate-200 flex items-center gap-1"
            >
              <HardDrive className="w-3.5 h-3.5 text-cyan-400" />
              {r.name}
            </button>
          ))}
        </div>

        <div className="flex items-center gap-2 mb-3">
          <button
            disabled={!parentPath || loading}
            onClick={() => parentPath && void loadDir(parentPath)}
            className="px-2.5 py-1.5 rounded-lg bg-slate-800 hover:bg-slate-700 disabled:opacity-40 text-xs text-slate-200 flex items-center gap-1"
          >
            <ArrowUp className="w-3.5 h-3.5" /> Up
          </button>
          <input
            value={currentPath}
            onChange={(e) => setCurrentPath(e.target.value)}
            onKeyDown={(e) => e.key === 'Enter' && void loadDir(currentPath)}
            className="flex-1 rounded-lg bg-slate-950/80 border border-slate-700 px-3 py-1.5 text-xs font-mono text-cyan-200"
          />
          <button
            onClick={() => void loadDir(currentPath)}
            className="px-3 py-1.5 rounded-lg bg-slate-800 hover:bg-slate-700 text-xs text-white"
          >
            Go
          </button>
        </div>

        {error && <p className="text-xs text-rose-400 mb-2">{error}</p>}

        <div className="h-72 overflow-y-auto rounded-xl bg-slate-950/60 border border-slate-800 divide-y divide-slate-800/60">
          {loading ? (
            <div className="flex items-center justify-center h-full text-slate-400 gap-2 text-sm">
              <Loader2 className="w-4 h-4 animate-spin" /> Loading folders...
            </div>
          ) : entries.length === 0 ? (
            <div className="flex items-center justify-center h-full text-slate-500 text-sm">No subfolders</div>
          ) : (
            entries.map((entry) => (
              <div
                key={entry.path}
                onDoubleClick={() => void loadDir(entry.path)}
                className="flex items-center justify-between px-3 py-2 hover:bg-slate-800/50 cursor-pointer text-sm"
              >
                <div className="flex items-center gap-2.5 min-w-0">
                  <Folder className="w-4 h-4 text-cyan-400 shrink-0" />
                  <span className="truncate text-slate-200">{entry.name}</span>
                  {entry.is_project_hint && (
                    <span className="inline-flex items-center gap-1 text-[10px] px-1.5 py-0.5 rounded bg-purple-500/20 text-purple-300 border border-purple-500/30">
                      <Sparkles className="w-2.5 h-2.5" /> Project
                    </span>
                  )}
                </div>
                <div className="flex gap-2">
                  <button
                    onClick={() => void loadDir(entry.path)}
                    className="text-xs text-slate-400 hover:text-white px-2 py-1"
                  >
                    Open
                  </button>
                  <button
                    onClick={() => {
                      onSelect(entry.path);
                      onClose();
                    }}
                    className="text-xs text-cyan-300 hover:text-cyan-200 px-2 py-1 rounded bg-cyan-500/10"
                  >
                    Select
                  </button>
                </div>
              </div>
            ))
          )}
        </div>

        <div className="mt-4 flex justify-between items-center">
          <span className="text-xs text-slate-400 font-mono truncate max-w-md">{currentPath}</span>
          <button
            onClick={() => {
              onSelect(currentPath);
              onClose();
            }}
            disabled={!currentPath}
            className="px-4 py-2 rounded-xl text-sm font-semibold text-white bg-gradient-to-r from-cyan-500 to-blue-600 hover:brightness-110 disabled:opacity-40"
          >
            Use Current Folder
          </button>
        </div>
      </div>
    </div>
  );
}
