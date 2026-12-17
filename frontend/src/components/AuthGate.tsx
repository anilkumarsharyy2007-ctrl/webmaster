import React, { useState } from 'react';
import { motion } from 'framer-motion';
import { Lock, ShieldCheck, Terminal, Loader2 } from 'lucide-react';
import { apiRequest, setCsrfToken } from '../api/client';
import type { AuthUser } from '../types';

export function AuthGate({
  initialized,
  cloudMode = false,
  onAuthenticated,
}: {
  initialized: boolean;
  cloudMode?: boolean;
  onAuthenticated: (user: AuthUser) => void;
}) {
  const [username, setUsername] = useState('admin');
  const [password, setPassword] = useState('');
  const [confirmPassword, setConfirmPassword] = useState('');
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    if (!initialized && password !== confirmPassword) {
      setError('Passwords do not match.');
      return;
    }
    setLoading(true);
    try {
      const endpoint = initialized ? '/auth/login' : '/auth/setup';
      const res = await apiRequest<{ user: AuthUser; csrfToken: string }>(endpoint, {
        method: 'POST',
        body: { username, password },
      });
      setCsrfToken(res.csrfToken);
      onAuthenticated(res.user);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Authentication failed.');
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="min-h-screen flex items-center justify-center p-4">
      <motion.div
        initial={{ opacity: 0, y: 14 }}
        animate={{ opacity: 1, y: 0 }}
        className="glass-card rounded-3xl max-w-md w-full p-8 border border-cyan-500/20"
      >
        <div className="flex items-center gap-3 mb-6">
          <div className="p-3 rounded-2xl bg-gradient-to-br from-cyan-500/25 via-blue-500/20 to-purple-500/25 border border-cyan-400/30">
            <Terminal className="w-6 h-6 text-cyan-300" />
          </div>
          <div>
            <h1 className="text-xl font-bold tracking-tight text-white">WEBMASTER CLI</h1>
            <p className="text-xs text-slate-400">
              {initialized ? 'Sign in to local control plane' : 'First-run administrator setup'}
            </p>
          </div>
        </div>

        <div className="mb-5 flex items-center gap-2 text-xs text-cyan-300 bg-cyan-500/10 border border-cyan-500/20 rounded-xl px-3 py-2">
          <ShieldCheck className="w-4 h-4 shrink-0" />
          <span>Bound to 127.0.0.1 with scrypt hashing &amp; CSRF protection</span>
        </div>

        {cloudMode && (
          <div className="mb-4 text-xs text-amber-200 bg-amber-500/10 border border-amber-500/30 rounded-xl px-3 py-2.5 leading-relaxed">
            <strong>Vercel Cloud Workspace Active:</strong> Sign up or log in to access the full 13-page WEBMASTER web platform (backed by ephemeral <code>/tmp</code> Linux storage). Windows <code>W:\</code> WinFsp &amp; Desktop Junctions require running <code>wm dashboard</code> locally.
          </div>
        )}

        {error && (
          <div className="mb-4 text-xs text-rose-300 bg-rose-500/10 border border-rose-500/30 rounded-xl px-3 py-2.5">
            {error}
          </div>
        )}

        <form onSubmit={handleSubmit} className="space-y-4">
          <div>
            <label className="block text-xs font-medium text-slate-300 mb-1.5">Username</label>
            <input
              type="text"
              required
              value={username}
              onChange={(e) => setUsername(e.target.value)}
              className="w-full rounded-xl bg-slate-950/70 border border-slate-700/80 px-3.5 py-2.5 text-sm text-white focus:outline-none focus:border-cyan-400"
              placeholder="admin"
            />
          </div>
          <div>
            <label className="block text-xs font-medium text-slate-300 mb-1.5">
              Password {!initialized && <span className="text-slate-500">(min 8 chars)</span>}
            </label>
            <input
              type="password"
              required
              minLength={initialized ? 1 : 8}
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              className="w-full rounded-xl bg-slate-950/70 border border-slate-700/80 px-3.5 py-2.5 text-sm text-white focus:outline-none focus:border-cyan-400"
              placeholder="••••••••••••"
            />
          </div>
          {!initialized && (
            <div>
              <label className="block text-xs font-medium text-slate-300 mb-1.5">Confirm Password</label>
              <input
                type="password"
                required
                minLength={8}
                value={confirmPassword}
                onChange={(e) => setConfirmPassword(e.target.value)}
                className="w-full rounded-xl bg-slate-950/70 border border-slate-700/80 px-3.5 py-2.5 text-sm text-white focus:outline-none focus:border-cyan-400"
                placeholder="••••••••••••"
              />
            </div>
          )}

          <button
            type="submit"
            disabled={loading}
            className="w-full py-2.5 rounded-xl font-semibold text-sm text-white bg-gradient-to-r from-cyan-500 via-blue-600 to-purple-600 hover:brightness-110 transition flex items-center justify-center gap-2 disabled:opacity-50"
          >
            {loading ? <Loader2 className="w-4 h-4 animate-spin" /> : <Lock className="w-4 h-4" />}
            {initialized ? 'Unlock Dashboard' : 'Create Admin & Enter'}
          </button>
        </form>
      </motion.div>
    </div>
  );
}
