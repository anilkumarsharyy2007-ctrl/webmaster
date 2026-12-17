import React, { useEffect, useState } from 'react';
import { Save, Settings as SettingsIcon } from 'lucide-react';
import { apiRequest } from '../api/client';
import { GlassCard } from '../components/UiPrimitives';

export function SettingsPage({
  onNotify,
}: {
  onNotify: (type: 'success' | 'error' | 'warning' | 'info', msg: string) => void;
}) {
  const [settings, setSettings] = useState<Record<string, any> | null>(null);
  const [storageDir, setStorageDir] = useState('');
  const [backupsDir, setBackupsDir] = useState('');
  const [dbsDir, setDbsDir] = useState('');
  const [retention, setRetention] = useState('10');
  const [restartPolicy, setRestartPolicy] = useState('on-failure');
  const [saving, setSaving] = useState(false);

  const load = async () => {
    try {
      const cfg = await apiRequest<Record<string, any>>('/settings');
      setSettings(cfg);
      setStorageDir(cfg.storage_dir || '');
      setBackupsDir(cfg.backups_dir || '');
      setDbsDir(cfg.managed_dbs_dir || '');
      setRetention(String(cfg.default_backup_retention ?? 10));
      setRestartPolicy(cfg.default_restart_policy || 'on-failure');
    } catch (err) {
      onNotify('error', err instanceof Error ? err.message : 'Failed to load settings');
    }
  };

  useEffect(() => {
    void load();
  }, []);

  const saveKey = async (key: string, value: string | number) => {
    setSaving(true);
    try {
      await apiRequest('/settings', { method: 'PUT', body: { key, value } });
      onNotify('success', `Saved setting '${key}'.`);
      await load();
    } catch (err) {
      onNotify('error', err instanceof Error ? err.message : `Failed to save ${key}`);
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="space-y-6">
      <div>
        <h2 className="text-2xl font-bold text-white">Platform Settings</h2>
        <p className="text-sm text-slate-400">
          Configure storage directories, backup retention policies, and process defaults
        </p>
      </div>

      <GlassCard className="space-y-5 max-w-3xl">
        <div className="flex items-center gap-2 text-cyan-300 text-sm font-semibold">
          <SettingsIcon className="w-4 h-4" /> Storage &amp; Directories
        </div>

        <div className="space-y-3">
          {[
            { label: 'Managed Storage Directory', key: 'storage_dir', val: storageDir, set: setStorageDir },
            { label: 'Backups Archive Directory', key: 'backups_dir', val: backupsDir, set: setBackupsDir },
            { label: 'Managed Databases Directory', key: 'managed_dbs_dir', val: dbsDir, set: setDbsDir },
          ].map((item) => (
            <div key={item.key} className="flex flex-wrap items-end gap-2">
              <div className="flex-1 min-w-[260px]">
                <label className="block text-xs text-slate-400 mb-1">{item.label}</label>
                <input
                  value={item.val}
                  onChange={(e) => item.set(e.target.value)}
                  className="w-full rounded-xl bg-slate-950/70 border border-slate-700 px-3 py-2 text-xs font-mono text-white"
                />
              </div>
              <button
                disabled={saving}
                onClick={() => void saveKey(item.key, item.val)}
                className="px-3.5 py-2 rounded-xl text-xs font-semibold bg-slate-800 hover:bg-slate-700 text-cyan-300 flex items-center gap-1.5"
              >
                <Save className="w-3.5 h-3.5" /> Save
              </button>
            </div>
          ))}
        </div>

        <div className="pt-4 border-t border-white/10 grid grid-cols-1 md:grid-cols-2 gap-4">
          <div className="flex items-end gap-2">
            <div className="flex-1">
              <label className="block text-xs text-slate-400 mb-1">Backup Retention Count</label>
              <input
                type="number"
                min={1}
                max={200}
                value={retention}
                onChange={(e) => setRetention(e.target.value)}
                className="w-full rounded-xl bg-slate-950/70 border border-slate-700 px-3 py-2 text-sm text-white"
              />
            </div>
            <button
              disabled={saving}
              onClick={() => void saveKey('default_backup_retention', Number(retention))}
              className="px-3.5 py-2 rounded-xl text-xs font-semibold bg-slate-800 hover:bg-slate-700 text-cyan-300"
            >
              Apply
            </button>
          </div>

          <div className="flex items-end gap-2">
            <div className="flex-1">
              <label className="block text-xs text-slate-400 mb-1">Default Restart Policy</label>
              <select
                value={restartPolicy}
                onChange={(e) => setRestartPolicy(e.target.value)}
                className="w-full rounded-xl bg-slate-950/70 border border-slate-700 px-3 py-2 text-sm text-white"
              >
                <option value="on-failure">on-failure</option>
                <option value="always">always</option>
                <option value="never">never</option>
              </select>
            </div>
            <button
              disabled={saving}
              onClick={() => void saveKey('default_restart_policy', restartPolicy)}
              className="px-3.5 py-2 rounded-xl text-xs font-semibold bg-slate-800 hover:bg-slate-700 text-cyan-300"
            >
              Apply
            </button>
          </div>
        </div>

        {settings && (
          <div className="pt-4 border-t border-white/10 text-xs text-slate-400 font-mono">
            Home: {settings.home_dir} · Metadata DB: {settings.metadata_db_path}
          </div>
        )}
      </GlassCard>
    </div>
  );
}
