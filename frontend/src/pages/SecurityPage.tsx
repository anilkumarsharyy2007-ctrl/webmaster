import React, { useEffect, useState } from 'react';
import { Lock, ShieldCheck } from 'lucide-react';
import { apiRequest } from '../api/client';
import { GlassCard, StatusBadge } from '../components/UiPrimitives';

export function SecurityPage({
  onNotify,
}: {
  onNotify: (type: 'success' | 'error' | 'warning' | 'info', msg: string) => void;
}) {
  const [audits, setAudits] = useState<any[]>([]);

  useEffect(() => {
    void (async () => {
      try {
        const list = await apiRequest<any[]>('/audit-logs?limit=100');
        setAudits(list);
      } catch (err) {
        onNotify('error', err instanceof Error ? err.message : 'Failed to load audit logs');
      }
    })();
  }, []);

  const controls = [
    { name: 'Localhost-Only Binding', detail: 'Dashboard & REST API bound strictly to 127.0.0.1' },
    { name: 'Password Hashing', detail: 'Per-user random 16-byte salt with crypto.scryptSync + timingSafeEqual' },
    { name: 'CSRF & Session Security', detail: 'HttpOnly SameSite=Strict session cookies + mandatory x-csrf-token' },
    { name: 'No Shell API Exposure', detail: 'Engine calls parameterized via JSON-over-stdin with shell: false' },
    { name: 'Path Traversal & ZipSlip Guards', detail: 'Canonical path containment and archive symlink/traversal rejection' },
    { name: 'Secret Redaction', detail: 'Credentials and tokens redacted in structured logs and error responses' },
  ];

  return (
    <div className="space-y-6">
      <div>
        <h2 className="text-2xl font-bold text-white">Security Center</h2>
        <p className="text-sm text-slate-400">
          Active security controls, session posture, and immutable audit trail
        </p>
      </div>

      <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-4">
        {controls.map((c) => (
          <GlassCard key={c.name} className="space-y-1.5">
            <div className="flex items-center justify-between">
              <span className="text-sm font-semibold text-white flex items-center gap-2">
                <ShieldCheck className="w-4 h-4 text-emerald-400" /> {c.name}
              </span>
              <StatusBadge status="active" />
            </div>
            <p className="text-xs text-slate-400">{c.detail}</p>
          </GlassCard>
        ))}
      </div>

      <GlassCard>
        <div className="flex items-center gap-2 mb-3">
          <Lock className="w-4 h-4 text-purple-400" />
          <h3 className="font-semibold text-white">Security Audit Logs</h3>
        </div>
        <div className="overflow-x-auto max-h-96 overflow-y-auto">
          <table className="w-full text-left text-xs">
            <thead className="text-slate-400 border-b border-white/10">
              <tr>
                <th className="py-2 pr-4">Timestamp</th>
                <th className="py-2 pr-4">Actor</th>
                <th className="py-2 pr-4">Action</th>
                <th className="py-2 pr-4">Target</th>
                <th className="py-2 pr-4">Status</th>
                <th className="py-2">IP</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-white/5">
              {audits.map((a) => (
                <tr key={a.id}>
                  <td className="py-2 pr-4 font-mono text-slate-400">{new Date(a.created_at).toLocaleString()}</td>
                  <td className="py-2 pr-4 text-white">{a.actor}</td>
                  <td className="py-2 pr-4 font-mono text-cyan-300">{a.action}</td>
                  <td className="py-2 pr-4 text-slate-300">
                    {a.target_type} {a.target_id ? `(${a.target_id})` : ''}
                  </td>
                  <td className="py-2 pr-4">
                    <StatusBadge status={a.status} />
                  </td>
                  <td className="py-2 font-mono text-slate-500">{a.ip_address || '-'}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </GlassCard>
    </div>
  );
}
