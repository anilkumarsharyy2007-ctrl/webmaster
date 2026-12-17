import os from 'node:os';
import path from 'node:path';

export interface BackendConfig {
  host: string;
  port: number;
  webmasterHome: string;
  databasePath: string;
  databaseUrl: string;
  repoRoot: string;
  pythonExe: string;
  frontendDistDir: string;
}

export function getBackendConfig(): BackendConfig {
  const defaultHome = process.env.VERCEL
    ? path.join(os.tmpdir(), '.webmaster')
    : path.join(os.homedir(), '.webmaster');
  const webmasterHome = path.resolve(
    process.env.WEBMASTER_HOME || defaultHome
  );
  const databasePath = path.join(webmasterHome, 'data', 'webmaster.db');
  const databaseUrl = process.env.DATABASE_URL || `file:${databasePath}`;
  const repoRoot = path.resolve(
    process.env.WEBMASTER_REPO || path.resolve(__dirname, '..', '..')
  );
  const pythonExe = process.env.WEBMASTER_PYTHON || 'python';
  const frontendDistDir = path.join(repoRoot, 'frontend', 'dist');

  return {
    host: process.env.HOST || '127.0.0.1',
    port: Number(process.env.PORT || 4310),
    webmasterHome,
    databasePath,
    databaseUrl,
    repoRoot,
    pythonExe,
    frontendDistDir,
  };
}
