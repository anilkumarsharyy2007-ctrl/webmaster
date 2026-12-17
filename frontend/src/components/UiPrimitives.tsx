import React from 'react';
import { motion } from 'framer-motion';
import { AlertTriangle, CheckCircle2, Info, Loader2, X, XCircle } from 'lucide-react';

export function GlassCard({
  children,
  className = '',
  hover = false,
}: {
  children: React.ReactNode;
  className?: string;
  hover?: boolean;
}) {
  return (
    <div className={`glass-card rounded-2xl p-5 ${hover ? 'glass-card-hover' : ''} ${className}`}>
      {children}
    </div>
  );
}

export function StatusBadge({ status }: { status: string }) {
  const s = (status || '').toLowerCase();
  let styles = 'bg-slate-800/80 text-slate-300 border-slate-700';
  if (['running', 'installed', 'healthy', 'succeeded', 'ok', 'success'].includes(s)) {
    styles = 'bg-emerald-500/15 text-emerald-300 border-emerald-500/30';
  } else if (['installing', 'building', 'deploying', 'pending', 'starting'].includes(s)) {
    styles = 'bg-cyan-500/15 text-cyan-300 border-cyan-500/30';
  } else if (['warning', 'degraded', 'rolled_back', 'unverified'].includes(s)) {
    styles = 'bg-amber-500/15 text-amber-300 border-amber-500/30';
  } else if (['failed', 'crashed', 'critical', 'error'].includes(s)) {
    styles = 'bg-rose-500/15 text-rose-300 border-rose-500/30';
  }
  return (
    <span className={`inline-flex items-center gap-1.5 px-2.5 py-0.5 rounded-full text-xs font-medium border ${styles}`}>
      <span className="w-1.5 h-1.5 rounded-full bg-current" />
      {status}
    </span>
  );
}

export function StatCard({
  label,
  value,
  sub,
  icon: Icon,
  accent = 'cyan',
}: {
  label: string;
  value: string | number;
  sub?: string;
  icon: React.ComponentType<{ className?: string }>;
  accent?: 'cyan' | 'purple' | 'blue' | 'emerald' | 'amber';
}) {
  const accentMap = {
    cyan: 'from-cyan-500/20 to-blue-500/5 text-cyan-300 border-cyan-500/20',
    purple: 'from-purple-500/20 to-indigo-500/5 text-purple-300 border-purple-500/20',
    blue: 'from-blue-500/20 to-cyan-500/5 text-blue-300 border-blue-500/20',
    emerald: 'from-emerald-500/20 to-teal-500/5 text-emerald-300 border-emerald-500/20',
    amber: 'from-amber-500/20 to-orange-500/5 text-amber-300 border-amber-500/20',
  };
  return (
    <motion.div
      initial={{ opacity: 0, y: 10 }}
      animate={{ opacity: 1, y: 0 }}
      className="glass-card glass-card-hover rounded-2xl p-4"
    >
      <div className="flex items-start justify-between gap-3">
        <div>
          <p className="text-xs uppercase tracking-wider text-slate-400 font-medium">{label}</p>
          <p className="mt-1.5 text-2xl font-bold text-white tracking-tight">{value}</p>
          {sub && <p className="mt-1 text-xs text-slate-400">{sub}</p>}
        </div>
        <div className={`p-2.5 rounded-xl bg-gradient-to-br border ${accentMap[accent]}`}>
          <Icon className="w-5 h-5" />
        </div>
      </div>
    </motion.div>
  );
}

export function ConfirmModal({
  open,
  title,
  description,
  confirmLabel = 'Confirm',
  danger = false,
  loading = false,
  children,
  onCancel,
  onConfirm,
}: {
  open: boolean;
  title: string;
  description: string;
  confirmLabel?: string;
  danger?: boolean;
  loading?: boolean;
  children?: React.ReactNode;
  onCancel: () => void;
  onConfirm: () => void;
}) {
  if (!open) return null;
  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 backdrop-blur-sm p-4">
      <motion.div
        initial={{ opacity: 0, scale: 0.96 }}
        animate={{ opacity: 1, scale: 1 }}
        className="glass-card rounded-2xl max-w-md w-full p-6 border border-white/15"
      >
        <div className="flex items-start justify-between gap-3">
          <div className="flex items-center gap-2.5">
            <AlertTriangle className={`w-5 h-5 ${danger ? 'text-rose-400' : 'text-amber-400'}`} />
            <h3 className="text-lg font-semibold text-white">{title}</h3>
          </div>
          <button onClick={onCancel} className="text-slate-400 hover:text-white" aria-label="Close">
            <X className="w-5 h-5" />
          </button>
        </div>
        <p className="mt-3 text-sm text-slate-300 leading-relaxed">{description}</p>
        {children && <div className="mt-4">{children}</div>}
        <div className="mt-6 flex justify-end gap-3">
          <button
            onClick={onCancel}
            disabled={loading}
            className="px-4 py-2 rounded-xl text-sm font-medium bg-slate-800 hover:bg-slate-700 text-slate-200 transition disabled:opacity-50"
          >
            Cancel
          </button>
          <button
            onClick={onConfirm}
            disabled={loading}
            className={`px-4 py-2 rounded-xl text-sm font-semibold text-white flex items-center gap-2 transition disabled:opacity-50 ${
              danger
                ? 'bg-rose-600 hover:bg-rose-500'
                : 'bg-gradient-to-r from-blue-600 to-cyan-500 hover:from-blue-500 hover:to-cyan-400'
            }`}
          >
            {loading && <Loader2 className="w-4 h-4 animate-spin" />}
            {confirmLabel}
          </button>
        </div>
      </motion.div>
    </div>
  );
}

export interface Notice {
  id: string;
  type: 'success' | 'error' | 'warning' | 'info';
  message: string;
}

export function NoticeStack({
  notices,
  onDismiss,
}: {
  notices: Notice[];
  onDismiss: (id: string) => void;
}) {
  if (!notices.length) return null;
  return (
    <div className="fixed bottom-5 right-5 z-50 flex flex-col gap-2 max-w-md">
      {notices.map((n) => {
        const icon =
          n.type === 'success' ? (
            <CheckCircle2 className="w-4 h-4 text-emerald-400 shrink-0" />
          ) : n.type === 'error' ? (
            <XCircle className="w-4 h-4 text-rose-400 shrink-0" />
          ) : n.type === 'warning' ? (
            <AlertTriangle className="w-4 h-4 text-amber-400 shrink-0" />
          ) : (
            <Info className="w-4 h-4 text-cyan-400 shrink-0" />
          );
        const border =
          n.type === 'success'
            ? 'border-emerald-500/40'
            : n.type === 'error'
              ? 'border-rose-500/40'
              : n.type === 'warning'
                ? 'border-amber-500/40'
                : 'border-cyan-500/40';
        return (
          <motion.div
            key={n.id}
            initial={{ opacity: 0, x: 20 }}
            animate={{ opacity: 1, x: 0 }}
            className={`glass-card rounded-xl px-4 py-3 border ${border} flex items-start gap-2.5 text-sm`}
          >
            {icon}
            <span className="text-slate-100 flex-1 break-words">{n.message}</span>
            <button onClick={() => onDismiss(n.id)} className="text-slate-400 hover:text-white">
              <X className="w-4 h-4" />
            </button>
          </motion.div>
        );
      })}
    </div>
  );
}
