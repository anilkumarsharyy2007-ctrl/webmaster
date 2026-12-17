import { expect, test } from '@playwright/test';
import { spawn, type ChildProcess } from 'node:child_process';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';

let serverProc: ChildProcess | null = null;
let tmpDir = '';

test.beforeAll(async () => {
  tmpDir = fs.mkdtempSync(path.join(os.tmpdir(), 'wm-e2e-'));
  const wmHome = path.join(tmpDir, 'wm_home');
  const repoRoot = path.resolve(__dirname, '..', '..');

  serverProc = spawn('node', [path.join(repoRoot, 'backend', 'dist', 'index.js')], {
    cwd: repoRoot,
    env: {
      ...process.env,
      HOST: '127.0.0.1',
      PORT: '4399',
      WEBMASTER_HOME: wmHome,
      WEBMASTER_REPO: repoRoot,
    },
    stdio: 'pipe',
  });

  // Poll /api/health until ready
  for (let i = 0; i < 40; i += 1) {
    try {
      const res = await fetch('http://127.0.0.1:4399/api/health');
      if (res.ok) break;
    } catch {
      // wait
    }
    await new Promise((r) => setTimeout(r, 300));
  }
});

test.afterAll(async () => {
  if (serverProc && !serverProc.killed) {
    const exitPromise = new Promise<void>((resolve) => {
      serverProc!.once('exit', () => resolve());
      setTimeout(() => resolve(), 3000);
    });
    serverProc.kill('SIGTERM');
    await exitPromise;
  }
  if (tmpDir) {
    try {
      fs.rmSync(tmpDir, { recursive: true, force: true });
    } catch {
      // ignore transient Windows file lock on cleanup
    }
  }
});

test('completes first-run setup, registers project, installs, starts/stops, creates DB & backup in real browser', async ({
  page,
}) => {
  await page.goto('/');

  // First-run setup
  await expect(page.getByText('First-run administrator setup')).toBeVisible();
  const pwInputs = page.locator('input[type="password"]');
  await pwInputs.nth(0).fill('E2EPassword123!');
  await pwInputs.nth(1).fill('E2EPassword123!');
  await page.getByRole('button', { name: /Create Admin & Enter/i }).click();

  await expect(page.getByText('System Overview')).toBeVisible({ timeout: 15000 });

  // Navigate to Projects and create a real template project
  await page.getByRole('button', { name: 'Projects', exact: true }).click();
  await page.getByRole('button', { name: /New from Template/i }).click();

  const siteDest = path.join(tmpDir, 'e2e_site');
  await page.getByPlaceholder('my-web-app', { exact: true }).fill('e2e-site');
  await page.getByPlaceholder('C:\\Projects\\my-web-app').fill(siteDest);
  await page.getByRole('button', { name: /Create & Register/i }).click();

  await expect(page.getByRole('heading', { name: 'e2e-site' })).toBeVisible({ timeout: 15000 });

  // Start and stop the website from the UI
  await page.getByRole('button', { name: 'Start', exact: true }).first().click();
  await expect(page.getByRole('button', { name: 'Stop', exact: true }).first()).toBeVisible({ timeout: 15000 });

  await page.getByRole('button', { name: 'Stop', exact: true }).first().click();
  await expect(page.getByRole('button', { name: 'Start', exact: true }).first()).toBeVisible({ timeout: 15000 });

  // Navigate to Databases and create an isolated SQLite DB
  await page.getByRole('button', { name: 'Databases', exact: true }).click();
  await page.getByRole('button', { name: /Create \/ Register DB/i }).click();
  await page.getByPlaceholder('site_production_db').fill('e2e_db');
  await page.getByRole('button', { name: 'Save', exact: true }).click();
  await expect(page.getByText('e2e_db').first()).toBeVisible({ timeout: 15000 });

  // Navigate to Backups and create a real verified backup
  await page.getByRole('button', { name: 'Backups', exact: true }).click();
  await page.getByRole('button', { name: /Create Backup/i }).click();
  await expect(page.getByText('verified', { exact: true }).first()).toBeVisible({ timeout: 15000 });

  // Navigate to System Monitor & Security Center
  await page.getByRole('button', { name: 'System Monitor', exact: true }).click();
  await expect(page.getByText('Diagnostic Report')).toBeVisible();

  await page.getByRole('button', { name: 'Security Center', exact: true }).click();
  await expect(page.getByText('Security Audit Logs')).toBeVisible();

  // Navigate to WEBMASTER DRIVE
  await page.getByRole('button', { name: 'WEBMASTER DRIVE', exact: true }).click();
  await expect(page.getByRole('heading', { name: 'WEBMASTER DRIVE' })).toBeVisible();
});
