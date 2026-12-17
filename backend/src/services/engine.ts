import { type ChildProcessWithoutNullStreams, spawn } from 'node:child_process';
import { getBackendConfig } from '../config';
import { callCloudEngine } from './cloudEngine';
import { eventBus } from './events';

export class EngineError extends Error {
  status: number;
  constructor(message: string, status = 500) {
    super(message);
    this.status = status;
  }
}

const activeLocks = new Set<string>();

export function acquireLock(key: string): void {
  if (activeLocks.has(key)) {
    throw new EngineError(`Operation already in progress for ${key}. Please wait.`, 409);
  }
  activeLocks.add(key);
}

export function releaseLock(key: string): void {
  activeLocks.delete(key);
}

const STREAMING_ACTIONS = new Set([
  'projects.install',
  'projects.install_build',
  'deployments.deploy',
  'backups.create',
  'backups.restore',
  'drive.backup_create',
  'drive.backup_restore',
]);

interface PendingWorkerRequest {
  resolve: (value: unknown) => void;
  reject: (err: Error) => void;
  timer: ReturnType<typeof setTimeout>;
}

interface WorkerSlot {
  child: ChildProcessWithoutNullStreams;
  key: string;
  buffer: string;
  busy: boolean;
  pending: Map<string, PendingWorkerRequest>;
}

class PythonBridgePool {
  private readonly maxWorkers = 3;
  private slots: WorkerSlot[] = [];
  private seq = 0;
  private queue: Array<() => void> = [];

  private spawnSlot(pythonExe: string, repoRoot: string, webmasterHome: string): WorkerSlot {
    const key = `${pythonExe}::${repoRoot}::${webmasterHome}`;
    const child = spawn(pythonExe, ['-m', 'webmaster_core.bridge', '--server'], {
      cwd: repoRoot,
      shell: false,
      stdio: ['pipe', 'pipe', 'pipe'],
      env: {
        ...process.env,
        WEBMASTER_HOME: webmasterHome,
        PYTHONPATH: repoRoot,
        PYTHONUNBUFFERED: '1',
      },
    });
    child.unref();

    const slot: WorkerSlot = {
      child,
      key,
      buffer: '',
      busy: false,
      pending: new Map(),
    };

    child.stdout.on('data', (chunk: Buffer) => {
      slot.buffer += chunk.toString('utf8');
      let idx: number;
      while ((idx = slot.buffer.indexOf('\n')) !== -1) {
        const line = slot.buffer.slice(0, idx).trim();
        slot.buffer = slot.buffer.slice(idx + 1);
        if (!line) continue;
        try {
          const msg = JSON.parse(line) as {
            id?: string;
            type?: string;
            payload?: { ok: boolean; data?: unknown; error?: string; status?: number };
          };
          if (msg.id && msg.type === 'result') {
            const req = slot.pending.get(msg.id);
            if (req) {
              clearTimeout(req.timer);
              slot.pending.delete(msg.id);
              const payload = msg.payload;
              if (!payload || !payload.ok) {
                req.reject(new EngineError(payload?.error || 'Engine operation failed.', payload?.status || 400));
              } else {
                req.resolve(payload.data);
              }
            }
          }
        } catch {
          // ignore malformed line
        }
      }
    });

    const failSlot = (reason: string) => {
      for (const [id, req] of slot.pending.entries()) {
        clearTimeout(req.timer);
        req.reject(new EngineError(reason, 500));
        slot.pending.delete(id);
      }
      this.slots = this.slots.filter((s) => s !== slot);
      this.pump();
    };

    child.on('error', (err) => failSlot(`Failed to run Python worker: ${err.message}`));
    child.on('close', (code) => failSlot(`Python worker exited unexpectedly (code ${code}).`));
    this.slots.push(slot);
    return slot;
  }

  private acquireSlot(pythonExe: string, repoRoot: string, webmasterHome: string): WorkerSlot | null {
    const key = `${pythonExe}::${repoRoot}::${webmasterHome}`;
    // Evict stale workers pointing at another WEBMASTER_HOME (e.g., across tests)
    for (const s of [...this.slots]) {
      if (s.key !== key && !s.busy) {
        this.killSlot(s);
      }
    }
    const idle = this.slots.find((s) => !s.busy && s.key === key && !s.child.killed && s.child.exitCode === null);
    if (idle) return idle;
    if (this.slots.length < this.maxWorkers) {
      return this.spawnSlot(pythonExe, repoRoot, webmasterHome);
    }
    return null;
  }

  private killSlot(slot: WorkerSlot): void {
    this.slots = this.slots.filter((s) => s !== slot);
    if (!slot.child.killed) {
      try {
        slot.child.kill();
      } catch {
        // ignore
      }
    }
  }

  public request<T>(action: string, params: Record<string, unknown>, pythonExe: string, repoRoot: string, webmasterHome: string): Promise<T> {
    return new Promise<T>((resolve, reject) => {
      const tryRun = (): boolean => {
        const slot = this.acquireSlot(pythonExe, repoRoot, webmasterHome);
        if (!slot) return false;
        slot.busy = true;
        const id = `req_${++this.seq}`;

        const timer = setTimeout(() => {
          slot.pending.delete(id);
          this.killSlot(slot);
          this.pump();
          reject(new EngineError(`Operation '${action}' timed out after 25s.`, 504));
        }, 25000);

        slot.pending.set(id, {
          resolve: (val) => {
            slot.busy = false;
            this.pump();
            resolve(val as T);
          },
          reject: (err) => {
            slot.busy = false;
            this.pump();
            reject(err);
          },
          timer,
        });

        try {
          slot.child.stdin.write(JSON.stringify({ id, action, params }) + '\n');
        } catch (err) {
          clearTimeout(timer);
          slot.pending.delete(id);
          this.killSlot(slot);
          this.pump();
          reject(new EngineError(`Failed writing to Python worker: ${err instanceof Error ? err.message : String(err)}`, 500));
        }
        return true;
      };

      if (!tryRun()) {
        this.queue.push(() => {
          if (!tryRun()) {
            // If all slots became busy again before pump ran, re-queue at front
            this.queue.unshift(() => void tryRun());
          }
        });
      }
    });
  }

  private pump(): void {
    while (this.queue.length > 0) {
      const next = this.queue[0];
      if (this.slots.some((s) => !s.busy) || this.slots.length < this.maxWorkers) {
        this.queue.shift();
        next();
      } else {
        break;
      }
    }
  }

  public dispose(): void {
    for (const s of [...this.slots]) {
      this.killSlot(s);
    }
    this.slots = [];
  }
}

const workerPool = new PythonBridgePool();
process.once('exit', () => workerPool.dispose());

export async function callEngine<T = unknown>(
  action: string,
  params: Record<string, unknown> = {},
  options?: { eventTopic?: string }
): Promise<T> {
  if (process.env.VERCEL) {
    return callCloudEngine<T>(action, params);
  }

  const cfg = getBackendConfig();
  if (!STREAMING_ACTIONS.has(action)) {
    return workerPool.request<T>(action, params, cfg.pythonExe, cfg.repoRoot, cfg.webmasterHome);
  }

  return new Promise<T>((resolve, reject) => {
    const child = spawn(cfg.pythonExe, ['-m', 'webmaster_core.bridge', action], {
      cwd: cfg.repoRoot,
      shell: false,
      stdio: ['pipe', 'pipe', 'pipe'],
      env: {
        ...process.env,
        WEBMASTER_HOME: cfg.webmasterHome,
        PYTHONPATH: cfg.repoRoot,
        PYTHONUNBUFFERED: '1',
      },
    });

    let stdoutBuffer = '';
    let stderrBuffer = '';
    let finalResult: { ok: boolean; data?: T; error?: string; status?: number } | null = null;

    child.stdout.on('data', (chunk: Buffer) => {
      stdoutBuffer += chunk.toString('utf8');
      let newlineIdx: number;
      while ((newlineIdx = stdoutBuffer.indexOf('\n')) !== -1) {
        const line = stdoutBuffer.slice(0, newlineIdx).trim();
        stdoutBuffer = stdoutBuffer.slice(newlineIdx + 1);
        if (!line) continue;
        try {
          const parsed = JSON.parse(line) as { type: string; payload: any };
          if (parsed.type === 'progress') {
            eventBus.publish(options?.eventTopic || 'operation.progress', {
              action,
              ...parsed.payload,
            });
          } else if (parsed.type === 'result') {
            finalResult = parsed.payload;
          }
        } catch {
          // Ignore non-JSON lines if any
        }
      }
    });

    child.stderr.on('data', (chunk: Buffer) => {
      stderrBuffer += chunk.toString('utf8');
    });

    child.on('error', (err) => {
      reject(new EngineError(`Failed to spawn Python engine: ${err.message}`, 500));
    });

    child.on('close', (code) => {
      if (stdoutBuffer.trim()) {
        try {
          const parsed = JSON.parse(stdoutBuffer.trim()) as { type: string; payload: any };
          if (parsed.type === 'result') {
            finalResult = parsed.payload;
          }
        } catch {
          // ignore
        }
      }

      if (!finalResult) {
        reject(
          new EngineError(
            stderrBuffer.trim() || `Engine process exited with code ${code} without a result.`,
            500
          )
        );
        return;
      }

      if (!finalResult.ok) {
        reject(
          new EngineError(
            finalResult.error || 'Engine operation failed.',
            finalResult.status || 400
          )
        );
        return;
      }

      resolve(finalResult.data as T);
    });

    child.stdin.write(JSON.stringify(params));
    child.stdin.end();
  });
}
