import React from 'react';
import {
  Activity,
  AlertOctagon,
  Cpu,
  Database,
  FolderKanban,
  HardDrive,
  MemoryStick,
  Play,
  Square,
} from 'lucide-react';
import {
  Area,
  AreaChart,
  CartesianGrid,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts';
import { formatBytes } from '../api/client';
import { GlassCard, StatCard, StatusBadge } from '../components/UiPrimitives';
import type { PageKey, ProjectRecord, SystemMetrics } from '../types';

export function OverviewPage({
  metrics,
  projects,
  history,
  onNavigate,
}: {
  metrics: SystemMetrics | null;
  projects: ProjectRecord[];
  history: Array<{ time: string; cpu: number; mem: number }>;
  onNavigate: (page: PageKey) => void;
}) {
  const ov = metrics?.overview;
  const installingProjects = projects.filter((p) => p.install_status === 'installing');

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h2 className="text-2xl font-bold text-white tracking-tight">System Overview</h2>
          <p className="text-sm text-slate-400">
            Real-time telemetry across registered websites, databases, storage, and processes
          </p>
        </div>
        <div className="flex gap-2.5">
          <button
            onClick={() => onNavigate('projects')}
            className="px-4 py-2 rounded-xl text-sm font-medium bg-gradient-to-r from-cyan-500 to-blue-600 text-white hover:brightness-110 transition"
          >
            Manage Projects
          </button>
          <button
            onClick={() => onNavigate('monitor')}
            className="px-4 py-2 rounded-xl text-sm font-medium bg-slate-800/80 border border-white/10 text-slate-200 hover:bg-slate-700 transition"
          >
            Run Diagnostics
          </button>
        </div>
      </div>

      {/* Primary KPI Grid */}
      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
        <StatCard
          label="Registered Websites"
          value={ov?.total_projects ?? projects.length}
          sub={`${ov?.running_projects ?? 0} running · ${ov?.stopped_projects ?? 0} stopped`}
          icon={FolderKanban}
          accent="cyan"
        />
        <StatCard
          label="Running / Stopped"
          value={`${ov?.running_projects ?? 0} / ${ov?.stopped_projects ?? 0}`}
          sub={
            installingProjects.length > 0
              ? `${installingProjects.length} installing now`
              : 'All installations idle'
          }
          icon={ov && ov.running_projects > 0 ? Play : Square}
          accent="emerald"
        />
        <StatCard
          label="Managed Databases"
          value={ov?.database_count ?? 0}
          sub={formatBytes(ov?.database_total_bytes ?? 0)}
          icon={Database}
          accent="purple"
        />
        <StatCard
          label="Storage Consumption"
          value={formatBytes(ov?.storage_total_bytes ?? 0)}
          sub={`Disk free: ${metrics ? formatBytes(metrics.disk.free_bytes) : '-'}`}
          icon={HardDrive}
          accent="blue"
        />
      </div>

      {/* Resource Gauges + Live Chart */}
      <div className="grid grid-cols-1 lg:grid-cols-3 gap-5">
        <GlassCard className="lg:col-span-2">
          <div className="flex items-center justify-between mb-4">
            <div className="flex items-center gap-2">
              <Activity className="w-4 h-4 text-cyan-400" />
              <h3 className="font-semibold text-white">Live CPU &amp; Memory Utilization</h3>
            </div>
            <span className="text-xs text-slate-400 font-mono">
              {metrics ? `${metrics.platform.hostname} · ${metrics.platform.cpu_count} cores` : 'Loading...'}
            </span>
          </div>
          <div className="h-56">
            <ResponsiveContainer width="100%" height="100%">
              <AreaChart data={history}>
                <defs>
                  <linearGradient id="cpuGrad" x1="0" y1="0" x2="0" y2="1">
                    <stop offset="5%" stopColor="#06b6d4" stopOpacity={0.45} />
                    <stop offset="95%" stopColor="#06b6d4" stopOpacity={0} />
                  </linearGradient>
                  <linearGradient id="memGrad" x1="0" y1="0" x2="0" y2="1">
                    <stop offset="5%" stopColor="#8b5cf6" stopOpacity={0.45} />
                    <stop offset="95%" stopColor="#8b5cf6" stopOpacity={0} />
                  </linearGradient>
                </defs>
                <CartesianGrid strokeDasharray="3 3" stroke="rgba(148,163,184,0.1)" />
                <XAxis dataKey="time" stroke="#64748b" fontSize={11} />
                <YAxis domain={[0, 100]} stroke="#64748b" fontSize={11} unit="%" />
                <Tooltip
                  contentStyle={{
                    backgroundColor: '#090f24',
                    border: '1px solid rgba(56,189,248,0.3)',
                    borderRadius: '12px',
                    color: '#f8fafc',
                  }}
                />
                <Area type="monotone" dataKey="cpu" name="CPU %" stroke="#06b6d4" fill="url(#cpuGrad)" strokeWidth={2} />
                <Area type="monotone" dataKey="mem" name="RAM %" stroke="#8b5cf6" fill="url(#memGrad)" strokeWidth={2} />
              </AreaChart>
            </ResponsiveContainer>
          </div>
        </GlassCard>

        <GlassCard className="space-y-4">
          <h3 className="font-semibold text-white">Host Telemetry</h3>
          <div className="space-y-3">
            <div>
              <div className="flex justify-between text-xs mb-1">
                <span className="text-slate-300 flex items-center gap-1.5">
                  <Cpu className="w-3.5 h-3.5 text-cyan-400" /> CPU Usage
                </span>
                <span className="font-mono text-cyan-300">{metrics ? `${metrics.cpu_percent.toFixed(1)}%` : '-'}</span>
              </div>
              <div className="h-2 rounded-full bg-slate-800 overflow-hidden">
                <div
                  className="h-full bg-gradient-to-r from-cyan-400 to-blue-500 transition-all"
                  style={{ width: `${Math.min(100, metrics?.cpu_percent ?? 0)}%` }}
                />
              </div>
            </div>

            <div>
              <div className="flex justify-between text-xs mb-1">
                <span className="text-slate-300 flex items-center gap-1.5">
                  <MemoryStick className="w-3.5 h-3.5 text-purple-400" /> RAM Usage
                </span>
                <span className="font-mono text-purple-300">
                  {metrics
                    ? `${metrics.memory.percent.toFixed(1)}% (${formatBytes(metrics.memory.used_bytes)})`
                    : '-'}
                </span>
              </div>
              <div className="h-2 rounded-full bg-slate-800 overflow-hidden">
                <div
                  className="h-full bg-gradient-to-r from-purple-500 to-indigo-500 transition-all"
                  style={{ width: `${Math.min(100, metrics?.memory.percent ?? 0)}%` }}
                />
              </div>
            </div>

            <div>
              <div className="flex justify-between text-xs mb-1">
                <span className="text-slate-300 flex items-center gap-1.5">
                  <HardDrive className="w-3.5 h-3.5 text-blue-400" /> Disk Usage
                </span>
                <span className="font-mono text-blue-300">
                  {metrics ? `${metrics.disk.percent.toFixed(1)}%` : '-'}
                </span>
              </div>
              <div className="h-2 rounded-full bg-slate-800 overflow-hidden">
                <div
                  className="h-full bg-gradient-to-r from-blue-500 to-cyan-400 transition-all"
                  style={{ width: `${Math.min(100, metrics?.disk.percent ?? 0)}%` }}
                />
              </div>
            </div>
          </div>

          <div className="pt-2 border-t border-white/10">
            <p className="text-xs text-slate-400 mb-2">Installation Progress</p>
            {installingProjects.length === 0 ? (
              <p className="text-xs text-slate-500">No active installations running.</p>
            ) : (
              installingProjects.map((p) => (
                <div key={p.id} className="flex items-center justify-between text-xs py-1">
                  <span className="text-slate-200">{p.name}</span>
                  <StatusBadge status="installing" />
                </div>
              ))
            )}
          </div>
        </GlassCard>
      </div>

      {/* Recent Activities & Latest Errors */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-5">
        <GlassCard>
          <div className="flex items-center justify-between mb-3">
            <h3 className="font-semibold text-white">Recent Activities</h3>
            <button onClick={() => onNavigate('logs')} className="text-xs text-cyan-400 hover:underline">
              View all logs
            </button>
          </div>
          <div className="space-y-2.5 max-h-64 overflow-y-auto pr-1">
            {(metrics?.recent_activities || []).length === 0 ? (
              <p className="text-sm text-slate-500">No recorded activity yet.</p>
            ) : (
              metrics!.recent_activities.map((act) => (
                <div key={act.id} className="flex items-start justify-between gap-3 text-xs p-2.5 rounded-xl bg-slate-950/50 border border-white/5">
                  <div>
                    <div className="flex items-center gap-2">
                      <StatusBadge status={act.level} />
                      <span className="text-slate-400 font-mono">{act.category}/{act.action}</span>
                    </div>
                    <p className="mt-1 text-slate-200">{act.message}</p>
                  </div>
                  <span className="text-[11px] text-slate-500 whitespace-nowrap">
                    {new Date(act.created_at).toLocaleTimeString()}
                  </span>
                </div>
              ))
            )}
          </div>
        </GlassCard>

        <GlassCard>
          <div className="flex items-center justify-between mb-3">
            <div className="flex items-center gap-2">
              <AlertOctagon className="w-4 h-4 text-rose-400" />
              <h3 className="font-semibold text-white">Latest Errors</h3>
            </div>
            <button onClick={() => onNavigate('monitor')} className="text-xs text-cyan-400 hover:underline">
              Diagnose
            </button>
          </div>
          <div className="space-y-2.5 max-h-64 overflow-y-auto pr-1">
            {(metrics?.recent_errors || []).length === 0 ? (
              <p className="text-sm text-emerald-400/80">No recent errors detected.</p>
            ) : (
              metrics!.recent_errors.map((err) => (
                <div key={err.id} className="text-xs p-2.5 rounded-xl bg-rose-950/20 border border-rose-500/20">
                  <div className="flex justify-between text-rose-300 font-mono">
                    <span>{err.category}/{err.action}</span>
                    <span>{new Date(err.created_at).toLocaleTimeString()}</span>
                  </div>
                  <p className="mt-1 text-slate-200">{err.message}</p>
                </div>
              ))
            )}
          </div>
        </GlassCard>
      </div>
    </div>
  );
}
