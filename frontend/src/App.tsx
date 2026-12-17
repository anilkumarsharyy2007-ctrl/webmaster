import React, { useCallback, useEffect, useRef, useState } from 'react';
import { AnimatePresence, motion } from 'framer-motion';
import {
  Activity,
  Archive,
  Cpu,
  Database,
  FolderKanban,
  HardDrive,
  LayoutDashboard,
  Loader2,
  LogOut,
  Rocket,
  ScrollText,
  Settings,
  Shield,
  Terminal,
  Usb,
  Wrench,
} from 'lucide-react';
import { apiRequest, setCsrfToken } from './api/client';
import { AuthGate } from './components/AuthGate';
import { NoticeStack, type Notice } from './components/UiPrimitives';
import { BackupsPage } from './pages/BackupsPage';
import { DatabasesPage } from './pages/DatabasesPage';
import { DeploymentsPage } from './pages/DeploymentsPage';
import { DrivePage } from './pages/DrivePage';
import { InstallCenterPage } from './pages/InstallCenterPage';
import { LogsPage } from './pages/LogsPage';
import { MonitorPage } from './pages/MonitorPage';
import { OverviewPage } from './pages/OverviewPage';
import { ProcessesPage } from './pages/ProcessesPage';
import { ProjectsPage } from './pages/ProjectsPage';
import { SecurityPage } from './pages/SecurityPage';
import { SettingsPage } from './pages/SettingsPage';
import { StoragePage } from './pages/StoragePage';
import type { AuthUser, PageKey, ProjectRecord, SystemMetrics } from './types';

const NAV_ITEMS: Array<{ key: PageKey; label: string; icon: React.ComponentType<{ className?: string }> }> = [
  { key: 'overview', label: 'Overview', icon: LayoutDashboard },
  { key: 'projects', label: 'Projects', icon: FolderKanban },
  { key: 'install', label: 'Install Center', icon: Wrench },
  { key: 'databases', label: 'Databases', icon: Database },
  { key: 'storage', label: 'Storage', icon: HardDrive },
  { key: 'drive', label: 'WEBMASTER DRIVE', icon: Usb },
  { key: 'processes', label: 'Processes', icon: Cpu },
  { key: 'backups', label: 'Backups', icon: Archive },
  { key: 'deployments', label: 'Deployments', icon: Rocket },
  { key: 'monitor', label: 'System Monitor', icon: Activity },
  { key: 'logs', label: 'Logs Center', icon: ScrollText },
  { key: 'settings', label: 'Settings', icon: Settings },
  { key: 'security', label: 'Security Center', icon: Shield },
];

export function App() {
  const [authLoading, setAuthLoading] = useState(true);
  const [initialized, setInitialized] = useState(true);
  const [cloudMode, setCloudMode] = useState(false);
  const [user, setUser] = useState<AuthUser | null>(null);

  const [page, setPage] = useState<PageKey>('overview');
  const [projects, setProjects] = useState<ProjectRecord[]>([]);
  const [metrics, setMetrics] = useState<SystemMetrics | null>(null);
  const [history, setHistory] = useState<Array<{ time: string; cpu: number; mem: number }>>([]);
  const [selectedInstallProject, setSelectedInstallProject] = useState('');
  const [installLogs, setInstallLogs] = useState<string[]>([]);
  const [notices, setNotices] = useState<Notice[]>([]);
  const refreshInFlight = useRef(false);

  const notify = useCallback((type: Notice['type'], message: string) => {
    const id = `${Date.now()}-${Math.random().toString(36).slice(2, 7)}`;
    setNotices((prev) => [...prev.slice(-4), { id, type, message }]);
    setTimeout(() => {
      setNotices((prev) => prev.filter((n) => n.id !== id));
    }, 5500);
  }, []);

  const refreshData = useCallback(async () => {
    if (refreshInFlight.current) return;
    refreshInFlight.current = true;
    try {
      const [projList, mon] = await Promise.all([
        apiRequest<ProjectRecord[]>('/projects'),
        apiRequest<SystemMetrics>('/monitor'),
      ]);
      setProjects(projList);
      setMetrics(mon);
      setHistory((prev) => [
        ...prev.slice(-19),
        {
          time: new Date().toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', second: '2-digit' }),
          cpu: Number(mon.cpu_percent.toFixed(1)),
          mem: Number(mon.memory.percent.toFixed(1)),
        },
      ]);
    } catch {
      // ignore background poll failures if session expired
    } finally {
      refreshInFlight.current = false;
    }
  }, []);

  useEffect(() => {
    void (async () => {
      try {
        const res = await fetch('/api/auth/status', { credentials: 'include' });
        const data = await res.json();
        setInitialized(Boolean(data.initialized));
        setCloudMode(Boolean(data.cloudMode));
        if (data.authenticated && data.user) {
          setCsrfToken(data.csrfToken || '');
          setUser(data.user);
        }
      } finally {
        setAuthLoading(false);
      }
    })();
  }, []);

  useEffect(() => {
    if (!user) return;
    void refreshData();
    const pollMs = cloudMode ? 12000 : 8000;
    const timer = setInterval(() => {
      if (typeof document === 'undefined' || !document.hidden) {
        void refreshData();
      }
    }, pollMs);
    if (cloudMode) {
      return () => {
        clearInterval(timer);
      };
    }

    // Subscribe to real-time Server-Sent Events
    const es = new EventSource('/api/events');
    es.addEventListener('install.progress', (ev) => {
      try {
        const parsed = JSON.parse((ev as MessageEvent).data);
        if (parsed?.payload?.line) {
          setInstallLogs((prev) => [...prev.slice(-300), parsed.payload.line]);
        }
      } catch {
        // ignore
      }
    });
    es.addEventListener('process.updated', () => void refreshData());
    es.addEventListener('projects.updated', () => void refreshData());
    es.addEventListener('backup.created', () => void refreshData());
    es.addEventListener('deployment.finished', () => void refreshData());
    es.addEventListener('drive.updated', () => void refreshData());

    return () => {
      clearInterval(timer);
      es.close();
    };
  }, [user, cloudMode, refreshData]);

  const handleLogout = async () => {
    try {
      await apiRequest('/auth/logout', { method: 'POST', body: {} });
    } catch {
      // ignore
    }
    setCsrfToken('');
    setUser(null);
  };

  if (authLoading) {
    return (
      <div className="min-h-screen flex items-center justify-center text-cyan-300 gap-2">
        <Loader2 className="w-5 h-5 animate-spin" /> Connecting to WEBMASTER Control Plane...
      </div>
    );
  }

  if (!user) {
    return (
      <AuthGate
        initialized={initialized}
        cloudMode={cloudMode}
        onAuthenticated={(u) => {
          setInitialized(true);
          setUser(u);
        }}
      />
    );
  }

  return (
    <div className="min-h-screen flex bg-[#050814] text-slate-100">
      {/* Sidebar */}
      <aside className="w-64 shrink-0 border-r border-white/10 bg-[#070c1c]/90 backdrop-blur-xl flex flex-col">
        <div className="p-5 border-b border-white/10 flex items-center gap-3">
          <div className="p-2.5 rounded-xl bg-gradient-to-br from-cyan-500/25 via-blue-600/25 to-purple-600/25 border border-cyan-400/30">
            <Terminal className="w-5 h-5 text-cyan-300" />
          </div>
          <div>
            <div className="font-bold tracking-tight text-white text-sm">WEBMASTER CLI</div>
            <div className="text-[11px] text-cyan-400/80 font-mono">v1.0 · 127.0.0.1</div>
          </div>
        </div>

        <nav className="flex-1 p-3 space-y-1 overflow-y-auto">
          {NAV_ITEMS.map((item) => {
            const Icon = item.icon;
            const active = page === item.key;
            return (
              <button
                key={item.key}
                onClick={() => setPage(item.key)}
                className={`w-full flex items-center gap-3 px-3.5 py-2.5 rounded-xl text-sm font-medium transition ${
                  active
                    ? 'bg-gradient-to-r from-cyan-500/20 via-blue-500/15 to-purple-500/10 text-cyan-200 border border-cyan-500/30'
                    : 'text-slate-400 hover:text-slate-100 hover:bg-white/[0.04] border border-transparent'
                }`}
              >
                <Icon className={`w-4 h-4 ${active ? 'text-cyan-300' : 'text-slate-500'}`} />
                {item.label}
              </button>
            );
          })}
        </nav>

        <div className="p-4 border-t border-white/10 flex items-center justify-between text-xs">
          <div>
            <div className="font-semibold text-white">{user.username}</div>
            <div className="text-slate-500 uppercase text-[10px]">{user.role}</div>
          </div>
          <button
            onClick={() => void handleLogout()}
            title="Sign Out"
            className="p-2 rounded-lg hover:bg-rose-500/15 text-slate-400 hover:text-rose-300 transition"
          >
            <LogOut className="w-4 h-4" />
          </button>
        </div>
      </aside>

      {/* Main Content */}
      <main className="flex-1 min-w-0 p-6 lg:p-8 overflow-y-auto">
        <AnimatePresence mode="wait">
          <motion.div
            key={page}
            initial={{ opacity: 0, y: 6 }}
            animate={{ opacity: 1, y: 0 }}
            exit={{ opacity: 0, y: -4 }}
            transition={{ duration: 0.16 }}
            className="max-w-7xl mx-auto"
          >
            {page === 'overview' && (
              <OverviewPage metrics={metrics} projects={projects} history={history} onNavigate={setPage} />
            )}
            {page === 'projects' && (
              <ProjectsPage
                projects={projects}
                onRefresh={refreshData}
                onNotify={notify}
                onNavigate={setPage}
                onSelectInstallProject={setSelectedInstallProject}
              />
            )}
            {page === 'install' && (
              <InstallCenterPage
                projects={projects}
                selectedProjectId={selectedInstallProject}
                installLogs={installLogs}
                onClearLogs={() => setInstallLogs([])}
                onRefresh={refreshData}
                onNotify={notify}
              />
            )}
            {page === 'databases' && <DatabasesPage projects={projects} onNotify={notify} />}
            {page === 'storage' && <StoragePage projects={projects} onNotify={notify} />}
            {page === 'drive' && <DrivePage onNotify={notify} />}
            {page === 'processes' && <ProcessesPage onRefresh={refreshData} onNotify={notify} />}
            {page === 'backups' && <BackupsPage projects={projects} onNotify={notify} />}
            {page === 'deployments' && <DeploymentsPage projects={projects} onNotify={notify} />}
            {page === 'monitor' && <MonitorPage metrics={metrics} onNotify={notify} />}
            {page === 'logs' && <LogsPage projects={projects} onNotify={notify} />}
            {page === 'settings' && <SettingsPage onNotify={notify} />}
            {page === 'security' && <SecurityPage onNotify={notify} />}
          </motion.div>
        </AnimatePresence>
      </main>

      <NoticeStack
        notices={notices}
        onDismiss={(id) => setNotices((prev) => prev.filter((n) => n.id !== id))}
      />
    </div>
  );
}

export default App;
