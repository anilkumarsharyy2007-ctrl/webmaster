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

class PythonBridgePool {
  private child: ChildProcessWithoutNullStreams | null = null;
  private workerKey = '';
  private buffer = '';
  private seq = 0;
  private pending = new Map<string, PendingWorkerRequest>();
  private queue: Array<() => void> = [];
  private inFlight = false;

  private ensureWorker(pythonExe: string, repoRoot: string, webmasterHome: string): ChildProcessWithoutNullStreams {
    const key = `${pythonExe}::${repoRoot}::${webmasterHome}`;
    if (this.child && !this.child.killed && this.child.exitCode === null && this.workerKey === key) {
      return this.child;
    }
    this.dispose();
    this.workerKey = key;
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
    this.child = child;
    this.buffer = '';

    child.stdout.on('data', (chunk: Buffer) => {
      this.buffer += chunk.toString('utf8');
      let idx: number;
      while ((idx = this.buffer.indexOf('\n')) !== -1) {
        const line = this.buffer.slice(0, idx).trim();
        this.buffer = this.buffer.slice(idx + 1);
        if (!line) continue;
        try {
          const msg = JSON.parse(line) as {
            id?: string;
            type?: string;
            payload?: { ok: boolean; data?: unknown; error?: string; status?: number };
          };
          if (msg.id && msg.type === 'result') {
            const req = this.pending.get(msg.id);
            if (req) {
              clearTimeout(req.timer);
              this.pending.delete(msg.id);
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

    const failAll = (reason: string) => {
      for (const [id, req] of this.pending.entries()) {
        clearTimeout(req.timer);
        req.reject(new EngineError(reason, 500));
        this.pending.delete(id);
      }
      if (this.child === child) {
        this.child = null;
      }
    };

    child.on('error', (err) => failAll(`Failed to run Python worker: ${err.message}`));
    child.on('close', (code) => failAll(`Python worker exited unexpectedly (code ${code}).`));
    return child;
  }

  public request<T>(action: string, params: Record<string, unknown>, pythonExe: string, repoRoot: string, webmasterHome: string): Promise<T> {
    return new Promise<T>((resolve, reject) => {
      const run = () => {
        this.inFlight = true;
        const id = `req_${++this.seq}`;
        let worker: ChildProcessWithoutNullStreams;
        try {
          worker = this.ensureWorker(pythonExe, repoRoot, webmasterHome);
        } catch (err) {
          this.inFlight = false;
          this.pump();
          reject(err instanceof Error ? err : new EngineError(String(err), 500));
          return;
        }

        const timer = setTimeout(() => {
          this.pending.delete(id);
          this.dispose();
          this.inFlight = false;
          this.pump();
          reject(new EngineError(`Operation '${action}' timed out after 25s.`, 504));
        }, 25000);

        this.pending.set(id, {
          resolve: (val) => {
            this.inFlight = false;
            this.pump();
            resolve(val as T);
          },
          reject: (err) => {
            this.inFlight = false;
            this.pump();
            reject(err);
          },
          timer,
        });

        try {
          worker.stdin.write(JSON.stringify({ id, action, params }) + '\n');
        } catch (err) {
          clearTimeout(timer);
          this.pending.delete(id);
          this.dispose();
          this.inFlight = false;
          this.pump();
          reject(new EngineError(`Failed writing to Python worker: ${err instanceof Error ? err.message : String(err)}`, 500));
        }
      };

      if (this.inFlight) {
        this.queue.push(run);
      } else {
        run();
      }
    });
  }

  private pump(): void {
    const next = this.queue.shift();
    if (next && !this.inFlight) {
      next();
    }
  }

  public dispose(): void {
    if (this.child && !this.child.killed) {
      try {
        this.child.kill();
      } catch {
        // ignore
      }
    }
    this.child = null;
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
