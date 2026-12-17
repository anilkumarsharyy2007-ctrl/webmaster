import { spawn } from 'node:child_process';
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

export async function callEngine<T = unknown>(
  action: string,
  params: Record<string, unknown> = {},
  options?: { eventTopic?: string }
): Promise<T> {
  if (process.env.VERCEL) {
    return callCloudEngine<T>(action, params);
  }
  const cfg = getBackendConfig();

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
