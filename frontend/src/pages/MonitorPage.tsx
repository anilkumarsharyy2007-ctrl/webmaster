import React, { useEffect, useState } from 'react';
import { Activity, AlertTriangle, CheckCircle2, Cpu, HardDrive, Loader2, MemoryStick, Stethoscope } from 'lucide-react';
import { Bar, BarChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts';
import { apiRequest, formatBytes } from '../api/client';
import { GlassCard, StatCard, StatusBadge } from '../components/UiPrimitives';
import type { DoctorReport, SystemMetrics } from '../types';

export function MonitorPage({
  metrics,
  onNotify,
}: {
  metrics: SystemMetrics | null;
  onNotify: (type: 'success' | 'error' | 'warning' | 'info', msg: string) => void;
}) {
  const [doctor, setDoctor] = useState<DoctorReport | null>(null);
  const [runningDoctor, setRunningDoctor] = useState(false);

  const runDoctor = async () => {
    setRunningDoctor(true);
    try {
      const report = await apiRequest<DoctorReport>('/doctor');
      setDoctor(report);
      onNotify(
        report.status === 'healthy' ? 'success' : 'warning',
        `Diagnostics finished: ${report.status.toUpperCase()} (${report.issue_count} issues)`
      );
    } catch (err) {
      onNotify('error', err instanceof Error ? err.message : 'Diagnostics failed');
    } finally {
      setRunningDoctor(false);
    }
  };

  useEffect(() => {
    void runDoctor();
  }, []);

  const chartData = metrics
    ? [
        { name: 'CPU %', value: Number(metrics.cpu_percent.toFixed(1)) },
        { name: 'RAM %', value: Number(metrics.memory.percent.toFixed(1)) },
        { name: 'Disk %', value: Number(metrics.disk.percent.toFixed(1)) },
      ]
    : [];

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h2 className="text-2xl font-bold text-white">System Monitor &amp; Diagnostics</h2>
          <p className="text-sm text-slate-400">
            Actual hardware telemetry, health checks, and automated root-cause diagnostics (`wm doctor`)
          </p>
        </div>
        <button
          onClick={() => void runDoctor()}
          disabled={runningDoctor}
          className="px-4 py-2 rounded-xl text-sm font-semibold bg-gradient-to-r from-cyan-500 to-purple-600 text-white hover:brightness-110 flex items-center gap-2 disabled:opacity-40"
        >
          {runningDoctor ? <Loader2 className="w-4 h-4 animate-spin" /> : <Stethoscope className="w-4 h-4" />}
          Run Diagnostics
        </button>
      </div>

      <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
        <StatCard
          label="CPU Load"
          value={metrics ? `${metrics.cpu_percent.toFixed(1)}%` : '-'}
          sub={metrics ? `${metrics.platform.cpu_count} logical processors` : ''}
          icon={Cpu}
          accent="cyan"
        />
        <StatCard
          label="Memory Usage"
          value={metrics ? `${metrics.memory.percent.toFixed(1)}%` : '-'}
          sub={metrics ? `${formatBytes(metrics.memory.used_bytes)} / ${formatBytes(metrics.memory.total_bytes)}` : ''}
          icon={MemoryStick}
          accent="purple"
        />
        <StatCard
          label="Disk Usage"
          value={metrics ? `${metrics.disk.percent.toFixed(1)}%` : '-'}
          sub={metrics ? `${formatBytes(metrics.disk.free_bytes)} free` : ''}
          icon={HardDrive}
          accent="blue"
        />
      </div>

      <GlassCard>
        <div className="flex items-center gap-2 mb-3">
          <Activity className="w-4 h-4 text-cyan-400" />
          <h3 className="font-semibold text-white">Resource Utilization Snapshot</h3>
        </div>
        <div className="h-52">
          <ResponsiveContainer width="100%" height="100%">
            <BarChart data={chartData}>
              <CartesianGrid strokeDasharray="3 3" stroke="rgba(148,163,184,0.1)" />
              <XAxis dataKey="name" stroke="#94a3b8" fontSize={12} />
              <YAxis domain={[0, 100]} stroke="#94a3b8" fontSize={12} unit="%" />
              <Tooltip
                contentStyle={{
                  backgroundColor: '#090f24',
                  border: '1px solid rgba(56,189,248,0.3)',
                  borderRadius: '12px',
                  color: '#f8fafc',
                }}
              />
              <Bar dataKey="value" fill="#06b6d4" radius={[8, 8, 0, 0]} />
            </BarChart>
          </ResponsiveContainer>
        </div>
      </GlassCard>

      <GlassCard className="space-y-4">
        <div className="flex items-center justify-between">
          <h3 className="font-semibold text-white">Diagnostic Report</h3>
          {doctor && <StatusBadge status={doctor.status} />}
        </div>

        {!doctor ? (
          <p className="text-sm text-slate-400">Running diagnostics...</p>
        ) : doctor.issues.length === 0 ? (
          <div className="flex items-center gap-2 text-emerald-300 text-sm bg-emerald-500/10 border border-emerald-500/25 rounded-xl p-4">
            <CheckCircle2 className="w-5 h-5" />
            All {doctor.checks_passed} diagnostic checks passed with zero issues!
          </div>
        ) : (
          <div className="space-y-3">
            {doctor.issues.map((issue, idx) => (
              <div
                key={idx}
                className={`p-4 rounded-xl border text-xs space-y-1.5 ${
                  issue.severity === 'critical'
                    ? 'bg-rose-950/25 border-rose-500/30'
                    : 'bg-amber-950/20 border-amber-500/30'
                }`}
              >
                <div className="flex items-center justify-between">
                  <span className="font-semibold text-sm text-white flex items-center gap-2">
                    <AlertTriangle className="w-4 h-4 text-amber-400" />
                    {issue.title}
                  </span>
                  <StatusBadge status={issue.severity} />
                </div>
                <p className="text-slate-200">{issue.description}</p>
                {issue.cause && <p className="text-slate-400">Cause: {issue.cause}</p>}
                <p className="text-cyan-300">Recommended Fix: {issue.recommended_fix}</p>
                {issue.retry_command && (
                  <code className="inline-block px-2 py-0.5 rounded bg-slate-950/80 text-emerald-300 font-mono">
                    Retry: {issue.retry_command}
                  </code>
                )}
              </div>
            ))}
          </div>
        )}
      </GlassCard>
    </div>
  );
}
