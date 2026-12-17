import React, { useEffect, useState } from 'react';
import {
  Activity,
  Database,
  FileCode2,
  Plus,
  ShieldCheck,
  Table as TableIcon,
  Trash2,
} from 'lucide-react';
import { apiRequest, formatBytes } from '../api/client';
import { ConfirmModal, GlassCard, StatusBadge } from '../components/UiPrimitives';
import type { ManagedDatabaseRecord, ProjectRecord } from '../types';

export function DatabasesPage({
  projects,
  onNotify,
}: {
  projects: ProjectRecord[];
  onNotify: (type: 'success' | 'error' | 'warning' | 'info', msg: string) => void;
}) {
  const [databases, setDatabases] = useState<ManagedDatabaseRecord[]>([]);
  const [showCreate, setShowCreate] = useState(false);
  const [mode, setMode] = useState<'create' | 'register'>('create');
  const [name, setName] = useState('');
  const [engine, setEngine] = useState<'sqlite' | 'mysql' | 'postgresql'>('sqlite');
  const [filePath, setFilePath] = useState('');
  const [projectId, setProjectId] = useState('');

  const [tablesView, setTablesView] = useState<{ database: string; tables: any[] } | null>(null);
  const [migrateTarget, setMigrateTarget] = useState<ManagedDatabaseRecord | null>(null);
  const [migName, setMigName] = useState('');
  const [migSql, setMigSql] = useState('');
  const [deleteTarget, setDeleteTarget] = useState<ManagedDatabaseRecord | null>(null);
  const [deleteDisk, setDeleteDisk] = useState(false);
  const [busy, setBusy] = useState(false);

  const load = async () => {
    try {
      const list = await apiRequest<ManagedDatabaseRecord[]>('/databases');
      setDatabases(list);
    } catch (err) {
      onNotify('error', err instanceof Error ? err.message : 'Failed to load databases');
    }
  };

  useEffect(() => {
    void load();
  }, []);

  const handleCreateOrRegister = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusy(true);
    try {
      await apiRequest('/databases', {
        method: 'POST',
        body: {
          mode,
          name: name.trim(),
          engine,
          filePath: mode === 'register' ? filePath.trim() : undefined,
          projectId: projectId || undefined,
        },
      });
      onNotify('success', `Database '${name}' ${mode === 'create' ? 'created' : 'registered'}.`);
      setShowCreate(false);
      setName('');
      setFilePath('');
      await load();
    } catch (err) {
      onNotify('error', err instanceof Error ? err.message : 'Database operation failed');
    } finally {
      setBusy(false);
    }
  };

  const handleTest = async (id: string) => {
    try {
      const res = await apiRequest(`/databases/${id}/test`, { method: 'POST', body: {} });
      onNotify(res.ok ? 'success' : 'error', res.ok ? `Connection OK (${res.table_count} tables)` : res.error);
      await load();
    } catch (err) {
      onNotify('error', err instanceof Error ? err.message : 'Connection test failed');
    }
  };

  const handleIntegrity = async (id: string) => {
    try {
      const res = await apiRequest(`/databases/${id}/integrity`);
      onNotify(res.ok ? 'success' : 'error', res.ok ? `Integrity check PASSED for ${res.database}` : res.messages.join('; '));
    } catch (err) {
      onNotify('error', err instanceof Error ? err.message : 'Integrity check failed');
    }
  };

  const handleInspectTables = async (id: string) => {
    try {
      const res = await apiRequest<{ database: string; tables: any[] }>(`/databases/${id}/tables`);
      setTablesView(res);
    } catch (err) {
      onNotify('error', err instanceof Error ? err.message : 'Table inspection failed');
    }
  };

  const handleMigrate = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!migrateTarget) return;
    setBusy(true);
    try {
      const res = await apiRequest(`/databases/${migrateTarget.id}/migrate`, {
        method: 'POST',
        body: { migrationName: migName.trim(), sqlScript: migSql },
      });
      onNotify(res.applied ? 'success' : 'warning', res.applied ? `Migration '${migName}' applied.` : res.reason);
      setMigrateTarget(null);
      setMigName('');
      setMigSql('');
      await load();
    } catch (err) {
      onNotify('error', err instanceof Error ? err.message : 'Migration failed');
    } finally {
      setBusy(false);
    }
  };

  const handleDelete = async () => {
    if (!deleteTarget) return;
    setBusy(true);
    try {
      await apiRequest(`/databases/${deleteTarget.id}`, {
        method: 'DELETE',
        body: { deleteFile: deleteDisk, confirmed: true },
      });
      onNotify('info', `Removed database '${deleteTarget.name}'.`);
      setDeleteTarget(null);
      setDeleteDisk(false);
      await load();
    } catch (err) {
      onNotify('error', err instanceof Error ? err.message : 'Delete failed');
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h2 className="text-2xl font-bold text-white">Local Database Manager</h2>
          <p className="text-sm text-slate-400">
            Isolated website SQLite databases (separate from WEBMASTER metadata) &amp; extensible adapters
          </p>
        </div>
        <button
          onClick={() => setShowCreate(true)}
          className="px-4 py-2 rounded-xl text-sm font-semibold bg-gradient-to-r from-purple-500 to-cyan-500 text-white hover:brightness-110 flex items-center gap-2"
        >
          <Plus className="w-4 h-4" /> Create / Register DB
        </button>
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
        {databases.length === 0 ? (
          <GlassCard className="lg:col-span-2 text-center py-10 text-slate-400">
            No managed databases registered yet.
          </GlassCard>
        ) : (
          databases.map((db) => (
            <GlassCard key={db.id} hover className="space-y-3">
              <div className="flex items-start justify-between gap-3">
                <div>
                  <div className="flex items-center gap-2">
                    <Database className="w-4 h-4 text-purple-400" />
                    <h3 className="font-semibold text-white">{db.name}</h3>
                    <span className="text-xs px-2 py-0.5 rounded bg-slate-800 text-cyan-300 uppercase">
                      {db.engine}
                    </span>
                    <StatusBadge status={db.status} />
                  </div>
                  <p className="text-xs font-mono text-slate-400 mt-1 break-all">
                    {db.file_path || db.connection_uri || '-'}
                  </p>
                </div>
                <div className="text-right text-xs text-slate-400">
                  <div>{db.table_count} tables</div>
                  <div>{formatBytes(db.size_bytes)}</div>
                </div>
              </div>

              <div className="flex flex-wrap gap-2 pt-2 border-t border-white/10">
                <button
                  onClick={() => void handleTest(db.id)}
                  className="px-3 py-1.5 rounded-lg text-xs bg-slate-800 hover:bg-slate-700 text-slate-200 flex items-center gap-1.5"
                >
                  <Activity className="w-3.5 h-3.5 text-cyan-400" /> Test
                </button>
                <button
                  onClick={() => void handleInspectTables(db.id)}
                  className="px-3 py-1.5 rounded-lg text-xs bg-slate-800 hover:bg-slate-700 text-slate-200 flex items-center gap-1.5"
                >
                  <TableIcon className="w-3.5 h-3.5 text-blue-400" /> Tables
                </button>
                <button
                  onClick={() => void handleIntegrity(db.id)}
                  className="px-3 py-1.5 rounded-lg text-xs bg-slate-800 hover:bg-slate-700 text-slate-200 flex items-center gap-1.5"
                >
                  <ShieldCheck className="w-3.5 h-3.5 text-emerald-400" /> Integrity
                </button>
                <button
                  onClick={() => setMigrateTarget(db)}
                  className="px-3 py-1.5 rounded-lg text-xs bg-purple-500/15 hover:bg-purple-500/25 text-purple-300 border border-purple-500/25 flex items-center gap-1.5"
                >
                  <FileCode2 className="w-3.5 h-3.5" /> Migrate
                </button>
                <button
                  onClick={() => setDeleteTarget(db)}
                  className="ml-auto px-3 py-1.5 rounded-lg text-xs bg-rose-500/15 hover:bg-rose-500/25 text-rose-300 border border-rose-500/25 flex items-center gap-1.5"
                >
                  <Trash2 className="w-3.5 h-3.5" /> Delete
                </button>
              </div>
            </GlassCard>
          ))
        )}
      </div>

      {tablesView && (
        <GlassCard className="space-y-3">
          <div className="flex items-center justify-between">
            <h3 className="font-semibold text-white">Schema Inspector: {tablesView.database}</h3>
            <button onClick={() => setTablesView(null)} className="text-xs text-slate-400 hover:text-white">
              Close
            </button>
          </div>
          <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
            {tablesView.tables.map((t) => (
              <div key={t.table} className="p-3 rounded-xl bg-slate-950/60 border border-slate-800">
                <div className="flex justify-between text-sm font-semibold text-cyan-300">
                  <span>{t.table}</span>
                  <span className="text-xs text-slate-400">{t.row_count} rows</span>
                </div>
                <ul className="mt-2 space-y-1 text-xs font-mono text-slate-300">
                  {t.columns.map((c: any) => (
                    <li key={c.name}>
                      {c.name} <span className="text-slate-500">{c.type}</span>{' '}
                      {c.pk && <span className="text-amber-400">PK</span>}
                    </li>
                  ))}
                </ul>
              </div>
            ))}
          </div>
        </GlassCard>
      )}

      {showCreate && (
        <div className="fixed inset-0 z-40 flex items-center justify-center bg-black/70 backdrop-blur-sm p-4">
          <div className="glass-card rounded-2xl max-w-md w-full p-6 border border-white/15">
            <h3 className="text-lg font-semibold text-white mb-4">Create or Register Database</h3>
            <form onSubmit={handleCreateOrRegister} className="space-y-4">
              <div className="grid grid-cols-2 gap-2">
                <button
                  type="button"
                  onClick={() => {
                    setMode('create');
                    setEngine('sqlite');
                  }}
                  className={`py-2 rounded-xl text-xs font-semibold border ${
                    mode === 'create'
                      ? 'bg-cyan-500/20 border-cyan-500/40 text-cyan-200'
                      : 'bg-slate-900 border-slate-700 text-slate-400'
                  }`}
                >
                  Create New SQLite
                </button>
                <button
                  type="button"
                  onClick={() => setMode('register')}
                  className={`py-2 rounded-xl text-xs font-semibold border ${
                    mode === 'register'
                      ? 'bg-cyan-500/20 border-cyan-500/40 text-cyan-200'
                      : 'bg-slate-900 border-slate-700 text-slate-400'
                  }`}
                >
                  Register Existing
                </button>
              </div>

              <div>
                <label className="block text-xs text-slate-300 mb-1">Database Name</label>
                <input
                  required
                  value={name}
                  onChange={(e) => setName(e.target.value)}
                  placeholder="site_production_db"
                  className="w-full rounded-xl bg-slate-950/70 border border-slate-700 px-3 py-2 text-sm text-white"
                />
              </div>

              {mode === 'register' && (
                <>
                  <div>
                    <label className="block text-xs text-slate-300 mb-1">Engine</label>
                    <select
                      value={engine}
                      onChange={(e) => setEngine(e.target.value as any)}
                      className="w-full rounded-xl bg-slate-950/70 border border-slate-700 px-3 py-2 text-sm text-white"
                    >
                      <option value="sqlite">SQLite</option>
                      <option value="mysql">MySQL (Adapter)</option>
                      <option value="postgresql">PostgreSQL (Adapter)</option>
                    </select>
                  </div>
                  {engine === 'sqlite' && (
                    <div>
                      <label className="block text-xs text-slate-300 mb-1">SQLite File Path</label>
                      <input
                        required
                        value={filePath}
                        onChange={(e) => setFilePath(e.target.value)}
                        placeholder="C:\Projects\MySite\app.db"
                        className="w-full rounded-xl bg-slate-950/70 border border-slate-700 px-3 py-2 text-sm text-white font-mono"
                      />
                    </div>
                  )}
                </>
              )}

              <div>
                <label className="block text-xs text-slate-300 mb-1">Link to Project (optional)</label>
                <select
                  value={projectId}
                  onChange={(e) => setProjectId(e.target.value)}
                  className="w-full rounded-xl bg-slate-950/70 border border-slate-700 px-3 py-2 text-sm text-white"
                >
                  <option value="">Unlinked</option>
                  {projects.map((p) => (
                    <option key={p.id} value={p.id}>
                      {p.name}
                    </option>
                  ))}
                </select>
              </div>

              <div className="flex justify-end gap-2">
                <button type="button" onClick={() => setShowCreate(false)} className="px-4 py-2 rounded-xl text-sm bg-slate-800 text-slate-200">
                  Cancel
                </button>
                <button type="submit" disabled={busy} className="px-4 py-2 rounded-xl text-sm font-semibold bg-cyan-600 text-white">
                  {busy ? 'Saving...' : 'Save'}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}

      {migrateTarget && (
        <div className="fixed inset-0 z-40 flex items-center justify-center bg-black/70 backdrop-blur-sm p-4">
          <div className="glass-card rounded-2xl max-w-lg w-full p-6 border border-white/15">
            <h3 className="text-lg font-semibold text-white mb-4">Apply SQL Migration — {migrateTarget.name}</h3>
            <form onSubmit={handleMigrate} className="space-y-4">
              <div>
                <label className="block text-xs text-slate-300 mb-1">Migration Name</label>
                <input
                  required
                  value={migName}
                  onChange={(e) => setMigName(e.target.value)}
                  placeholder="001_create_users"
                  className="w-full rounded-xl bg-slate-950/70 border border-slate-700 px-3 py-2 text-sm text-white font-mono"
                />
              </div>
              <div>
                <label className="block text-xs text-slate-300 mb-1">SQL Statements</label>
                <textarea
                  required
                  rows={6}
                  value={migSql}
                  onChange={(e) => setMigSql(e.target.value)}
                  placeholder="CREATE TABLE IF NOT EXISTS users (id INTEGER PRIMARY KEY, email TEXT UNIQUE);"
                  className="w-full rounded-xl bg-slate-950/70 border border-slate-700 px-3 py-2 text-xs text-cyan-200 font-mono"
                />
              </div>
              <div className="flex justify-end gap-2">
                <button type="button" onClick={() => setMigrateTarget(null)} className="px-4 py-2 rounded-xl text-sm bg-slate-800 text-slate-200">
                  Cancel
                </button>
                <button type="submit" disabled={busy} className="px-4 py-2 rounded-xl text-sm font-semibold bg-purple-600 text-white">
                  {busy ? 'Applying...' : 'Run Migration'}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}

      <ConfirmModal
        open={Boolean(deleteTarget)}
        title="Delete Database"
        description={`Unregister database '${deleteTarget?.name}'? Existing data is never removed without explicit confirmation.`}
        confirmLabel="Confirm Delete"
        danger
        loading={busy}
        onCancel={() => {
          setDeleteTarget(null);
          setDeleteDisk(false);
        }}
        onConfirm={() => void handleDelete()}
      >
        <label className="flex items-center gap-2 text-xs text-rose-300 bg-rose-500/10 border border-rose-500/25 rounded-xl p-3 cursor-pointer">
          <input type="checkbox" checked={deleteDisk} onChange={(e) => setDeleteDisk(e.target.checked)} />
          Also permanently delete SQLite file on disk ({deleteTarget?.file_path})
        </label>
      </ConfirmModal>
    </div>
  );
}
