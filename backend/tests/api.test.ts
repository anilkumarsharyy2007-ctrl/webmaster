import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import request from 'supertest';
import { afterAll, beforeAll, describe, expect, it } from 'vitest';
import { createApp } from '../src/app';
import { disconnectPrisma } from '../src/db';

describe('WEBMASTER Backend API & Security Integration Tests', () => {
  let tmpRoot: string;
  let wmHome: string;
  let app: ReturnType<typeof createApp>;
  let agent: ReturnType<typeof request.agent>;
  let csrfToken = '';

  beforeAll(() => {
    tmpRoot = fs.mkdtempSync(path.join(os.tmpdir(), 'wm-api-test-'));
    wmHome = path.join(tmpRoot, 'wm_home');
    process.env.WEBMASTER_HOME = wmHome;
    process.env.WEBMASTER_REPO = path.resolve(__dirname, '..', '..');
    delete process.env.DATABASE_URL;
    app = createApp();
    agent = request.agent(app);
  });

  afterAll(async () => {
    await disconnectPrisma();
    try {
      fs.rmSync(tmpRoot, { recursive: true, force: true });
    } catch {
      // ignore transient Windows handle release
    }
  });

  it('returns health and enforces first-run setup + auth + CSRF', async () => {
    const health = await request(app).get('/api/health');
    expect(health.status).toBe(200);
    expect(health.body.ok).toBe(true);

    const statusBefore = await request(app).get('/api/auth/status');
    expect(statusBefore.body.initialized).toBe(false);
    expect(statusBefore.body.authenticated).toBe(false);

    // Protected route rejects unauthenticated requests
    const unauth = await request(app).get('/api/projects');
    expect(unauth.status).toBe(401);

    // Setup initial admin
    const setup = await agent
      .post('/api/auth/setup')
      .send({ username: 'admin', password: 'StrongPassword123!' });
    expect(setup.status).toBe(201);
    expect(setup.body.ok).toBe(true);
    csrfToken = setup.body.csrfToken;
    expect(csrfToken).toBeTruthy();

    // Second setup attempt must fail with 409
    const setupAgain = await request(app)
      .post('/api/auth/setup')
      .send({ username: 'admin2', password: 'StrongPassword123!' });
    expect(setupAgain.status).toBe(409);

    // Mutating request without CSRF token must return 403
    const noCsrf = await agent.post('/api/backups').send({ backupType: 'storage' });
    expect(noCsrf.status).toBe(403);

    // Bad login fails with 401
    const badLogin = await request(app)
      .post('/api/auth/login')
      .send({ username: 'admin', password: 'wrong' });
    expect(badLogin.status).toBe(401);
  });

  it('executes full project, DB, storage, backup, deploy, monitor, and doctor lifecycle', async () => {
    const siteDest = path.join(tmpRoot, 'api_demo_site');

    // Create template project
    const created = await agent
      .post('/api/projects/template')
      .set('x-csrf-token', csrfToken)
      .send({ name: 'api-site', template: 'static', destination: siteDest });
    expect(created.status).toBe(201);
    const projectId = created.body.data.id;

    // Update commands, re-detect, and .env configuration
    const patched = await agent
      .patch(`/api/projects/${projectId}`)
      .set('x-csrf-token', csrfToken)
      .send({ assigned_port: 8123 });
    expect(patched.status).toBe(200);
    expect(patched.body.data.assigned_port).toBe(8123);

    const redetected = await agent
      .post(`/api/projects/${projectId}/redetect`)
      .set('x-csrf-token', csrfToken)
      .send({});
    expect(redetected.status).toBe(200);

    const envSaved = await agent
      .put(`/api/projects/${projectId}/env`)
      .set('x-csrf-token', csrfToken)
      .send({ content: 'APP_ENV=test\n' });
    expect(envSaved.status).toBe(200);
    const envGet = await agent.get(`/api/projects/${projectId}/env`);
    expect(envGet.status).toBe(200);
    expect(envGet.body.data.exists).toBe(true);

    // Install plan & approval check
    const plan = await agent.get(`/api/projects/${projectId}/install-plan`);
    expect(plan.status).toBe(200);
    expect(plan.body.data.framework).toBe('Static HTML/CSS/JS');

    const unapproved = await agent
      .post(`/api/projects/${projectId}/install`)
      .set('x-csrf-token', csrfToken)
      .send({ approved: false });
    expect(unapproved.status).toBe(403);

    const installed = await agent
      .post(`/api/projects/${projectId}/install`)
      .set('x-csrf-token', csrfToken)
      .send({ approved: true });
    expect(installed.status).toBe(200);
    expect(installed.body.data.success).toBe(true);

    // Start & Stop real process
    const started = await agent
      .post(`/api/projects/${projectId}/start`)
      .set('x-csrf-token', csrfToken)
      .send({ mode: 'prod' });
    expect(started.status).toBe(200);
    expect(started.body.data.status).toBe('running');

    const stopped = await agent
      .post(`/api/projects/${projectId}/stop`)
      .set('x-csrf-token', csrfToken)
      .send({});
    expect(stopped.status).toBe(200);
    expect(stopped.body.data.status).toBe('stopped');

    // Database creation, test, migration, integrity
    const dbRes = await agent
      .post('/api/databases')
      .set('x-csrf-token', csrfToken)
      .send({ mode: 'create', name: 'api_db', projectId });
    expect(dbRes.status).toBe(201);
    const dbId = dbRes.body.data.id;

    const mig = await agent
      .post(`/api/databases/${dbId}/migrate`)
      .set('x-csrf-token', csrfToken)
      .send({
        migrationName: '001_init',
        sqlScript: 'CREATE TABLE items (id INTEGER PRIMARY KEY, label TEXT);',
      });
    expect(mig.status).toBe(200);
    expect(mig.body.data.applied).toBe(true);

    const tables = await agent.get(`/api/databases/${dbId}/tables`);
    expect(tables.status).toBe(200);
    expect(tables.body.data.tables.some((t: any) => t.table === 'items')).toBe(true);

    // Storage upload, download, and path traversal block
    const upload = await agent
      .post('/api/storage/upload')
      .set('x-csrf-token', csrfToken)
      .send({
        relPath: 'docs/hello.txt',
        contentBase64: Buffer.from('WEBMASTER_STORAGE_OK').toString('base64'),
        projectId,
      });
    expect(upload.status).toBe(201);

    const dl = await agent.get(
      `/api/storage/download?relPath=docs/hello.txt&projectId=${encodeURIComponent(projectId)}`
    );
    expect(dl.status).toBe(200);

    const traversal = await agent.get('/api/storage/browse?path=../../Windows');
    expect(traversal.status).toBe(400);

    // Backup, verify, preview, restore
    const bkp = await agent
      .post('/api/backups')
      .set('x-csrf-token', csrfToken)
      .send({ backupType: 'full', projectId });
    expect(bkp.status).toBe(201);
    const bkpId = bkp.body.data.id;

    const verify = await agent.get(`/api/backups/${bkpId}/verify`);
    expect(verify.status).toBe(200);
    expect(verify.body.data.ok).toBe(true);

    const restoreDir = path.join(tmpRoot, 'api_restored');
    const restored = await agent
      .post(`/api/backups/${bkpId}/restore`)
      .set('x-csrf-token', csrfToken)
      .send({ targetDir: restoreDir, confirmed: true });
    expect(restored.status).toBe(200);
    expect(fs.existsSync(path.join(restoreDir, 'index.html'))).toBe(true);

    // Deployment
    const dep = await agent
      .post('/api/deployments')
      .set('x-csrf-token', csrfToken)
      .send({ projectId, adapter: 'local', confirmed: true });
    expect(dep.status).toBe(201);
    expect(dep.body.data.status).toBe('succeeded');

    // Monitor, Doctor, Audit logs
    const mon = await agent.get('/api/monitor');
    expect(mon.status).toBe(200);
    expect(mon.body.data.overview.total_projects).toBe(1);

    const doc = await agent.get('/api/doctor');
    expect(doc.status).toBe(200);

    const aud = await agent.get('/api/audit-logs');
    expect(aud.status).toBe(200);
    expect(aud.body.data.length).toBeGreaterThan(0);

    // WEBMASTER DRIVE API lifecycle
    const drivePrimary = path.join(tmpRoot, 'WEBMASTER-DRIVE');
    const driveDesktop = path.join(tmpRoot, 'DesktopDrive');
    const driveCfg = await agent
      .put('/api/drive/config')
      .set('x-csrf-token', csrfToken)
      .send({ primary_path: drivePrimary, desktop_sync_path: driveDesktop, allocation_target_gb: 15 });
    expect(driveCfg.status).toBe(200);

    // Impossible 999999GB allocation must fail with 400
    const badAlloc = await agent
      .post('/api/drive/allocate')
      .set('x-csrf-token', csrfToken)
      .send({ targetPath: drivePrimary, targetGb: 999999 });
    expect(badAlloc.status).toBe(400);

    const driveMkdir = await agent
      .post('/api/drive/folder')
      .set('x-csrf-token', csrfToken)
      .send({ relPath: 'api_drive_folder' });
    expect(driveMkdir.status).toBe(201);

    const driveFile = await agent
      .post('/api/drive/file')
      .set('x-csrf-token', csrfToken)
      .send({ relPath: 'Desktop/hello.txt', content: 'drive ok' });
    expect(driveFile.status).toBe(201);

    const deskEnable = await agent
      .post('/api/drive/desktop/enable')
      .set('x-csrf-token', csrfToken)
      .send({});
    expect(deskEnable.status).toBe(200);
    expect(fs.existsSync(path.join(driveDesktop, 'hello.txt'))).toBe(true);

    const driveCheck = await agent.get('/api/drive/check');
    expect(driveCheck.status).toBe(200);

    const deskDisable = await agent
      .post('/api/drive/desktop/disable')
      .set('x-csrf-token', csrfToken)
      .send({});
    expect(deskDisable.status).toBe(200);

    const driveStatus = await agent.get('/api/drive/status');
    expect(driveStatus.status).toBe(200);
    expect(driveStatus.body.data.file_count).toBeGreaterThanOrEqual(1);
  }, 120000);
});
