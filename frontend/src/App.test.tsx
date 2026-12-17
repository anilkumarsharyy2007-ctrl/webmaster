import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import App from './App';

describe('WEBMASTER Dashboard UI', () => {
  beforeEach(() => {
    vi.restoreAllMocks();
    // Mock ResizeObserver for Recharts
    (globalThis as any).ResizeObserver = class {
      observe() {}
      unobserve() {}
      disconnect() {}
    };
    // Mock EventSource for SSE
    (globalThis as any).EventSource = class {
      addEventListener() {}
      close() {}
    };
  });

  it('renders first-run admin setup when uninitialized and navigates dashboard after setup', async () => {
    const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url.endsWith('/api/auth/status')) {
        return new Response(
          JSON.stringify({ ok: true, initialized: false, authenticated: false }),
          { status: 200 }
        );
      }
      if (url.endsWith('/api/auth/setup')) {
        return new Response(
          JSON.stringify({
            ok: true,
            user: { id: 'usr_1', username: 'admin', role: 'admin' },
            csrfToken: 'csrf_test',
          }),
          { status: 201 }
        );
      }
      if (url.endsWith('/api/projects')) {
        return new Response(JSON.stringify({ ok: true, data: [] }), { status: 200 });
      }
      if (url.endsWith('/api/monitor')) {
        return new Response(
          JSON.stringify({
            ok: true,
            data: {
              timestamp: new Date().toISOString(),
              platform: { os: 'Windows', release: '11', hostname: 'WIN-DEV', cpu_count: 8 },
              cpu_percent: 12.5,
              memory: { total_bytes: 16e9, used_bytes: 6e9, available_bytes: 10e9, percent: 37.5 },
              disk: { total_bytes: 500e9, used_bytes: 200e9, free_bytes: 300e9, percent: 40.0 },
              overview: {
                total_projects: 0,
                running_projects: 0,
                stopped_projects: 0,
                installing_projects: 0,
                database_count: 0,
                database_total_bytes: 0,
                storage_total_bytes: 0,
              },
              processes: [],
              recent_errors: [],
              recent_activities: [],
            },
          }),
          { status: 200 }
        );
      }
      return new Response(JSON.stringify({ ok: true, data: [] }), { status: 200 });
    });
    vi.stubGlobal('fetch', fetchMock);

    render(<App />);

    expect(await screen.findByText(/First-run administrator setup/i)).toBeInTheDocument();

    const inputs = document.querySelectorAll('input[type="password"]');
    fireEvent.change(inputs[0], { target: { value: 'StrongPass123!' } });
    fireEvent.change(inputs[1], { target: { value: 'StrongPass123!' } });
    fireEvent.click(screen.getByRole('button', { name: /Create Admin & Enter/i }));

    await waitFor(() => {
      expect(screen.getByText(/System Overview/i)).toBeInTheDocument();
    });

    // Verify all 12 navigation tabs exist
    expect(screen.getByText('Projects')).toBeInTheDocument();
    expect(screen.getByText('Install Center')).toBeInTheDocument();
    expect(screen.getByText('Databases')).toBeInTheDocument();
    expect(screen.getByText('Storage')).toBeInTheDocument();
    expect(screen.getByText('WEBMASTER DRIVE')).toBeInTheDocument();
    expect(screen.getByText('Processes')).toBeInTheDocument();
    expect(screen.getByText('Backups')).toBeInTheDocument();
    expect(screen.getByText('Deployments')).toBeInTheDocument();
    expect(screen.getByText('System Monitor')).toBeInTheDocument();
    expect(screen.getByText('Logs Center')).toBeInTheDocument();
    expect(screen.getByText('Settings')).toBeInTheDocument();
    expect(screen.getByText('Security Center')).toBeInTheDocument();
  }, 20000);
});
