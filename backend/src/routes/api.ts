import { Router, type NextFunction, type Request, type Response } from 'express';
import { z } from 'zod';
import { getPrisma } from '../db';
import {
  createUserSession,
  generateId,
  hashPassword,
  lookupSession,
  recordBackendAudit,
  revokeSession,
  verifyPassword,
} from '../security/auth';
import {
  type AuthenticatedRequest,
  createRateLimiter,
  extractSessionToken,
  redactText,
  requireAuth,
  requireCsrf,
} from '../security/middleware';
import { acquireLock, callEngine, EngineError, releaseLock } from '../services/engine';
import { eventBus } from '../services/events';

const authLimiter = createRateLimiter({ windowMs: 15 * 60 * 1000, max: 30 });
const apiLimiter = createRateLimiter({ windowMs: 60 * 1000, max: 400 });

function asyncHandler(
  fn: (req: AuthenticatedRequest, res: Response, next: NextFunction) => Promise<void>
) {
  return (req: Request, res: Response, next: NextFunction) => {
    fn(req as AuthenticatedRequest, res, next).catch(next);
  };
}

function validate<T extends z.ZodTypeAny>(schema: T, payload: unknown): z.infer<T> {
  const parsed = schema.safeParse(payload);
  if (!parsed.success) {
    const details = parsed.error.issues.map((i) => `${i.path.join('.') || 'body'}: ${i.message}`).join('; ');
    throw new EngineError(`Validation error: ${details}`, 400);
  }
  return parsed.data;
}

export function createApiRouter(): Router {
  const router = Router();
  const isVercelCloud = Boolean(process.env.VERCEL);
  router.use(apiLimiter);

  // Ensure SQLite schema is initialized before auth/prisma queries
  let dbReadyPromise: Promise<unknown> | null = null;
  const ensureDbReady = () => {
    if (!dbReadyPromise) {
      dbReadyPromise = callEngine('init', {}).catch((err) => {
        dbReadyPromise = null;
        throw err;
      });
    }
    return dbReadyPromise;
  };

  // === HEALTH ===
  router.get(
    '/health',
    asyncHandler(async (_req, res) => {
      if (isVercelCloud) {
        res.json({
          ok: true,
          service: 'webmaster-backend',
          version: '1.0.0',
          mode: 'vercel-cloud',
          localEngineAvailable: false,
          message:
            'Hosted UI & health endpoint on Vercel. Local Windows drive, database, process, and CLI operations require running `wm dashboard` on Windows.',
          timestamp: new Date().toISOString(),
        });
        return;
      }
      await ensureDbReady();
      const prisma = getPrisma();
      await prisma.$queryRawUnsafe('SELECT 1');
      res.json({
        ok: true,
        service: 'webmaster-backend',
        version: '1.0.0',
        timestamp: new Date().toISOString(),
      });
    })
  );

  // === AUTHENTICATION ===
  router.get(
    '/auth/status',
    asyncHandler(async (req, res) => {
      if (isVercelCloud) {
        res.json({
          ok: true,
          initialized: true,
          authenticated: false,
          cloudMode: true,
          user: null,
          csrfToken: null,
          message:
            'Cloud deployment hosts the web interface preview only. Run `wm dashboard` locally on Windows for local management.',
        });
        return;
      }
      await ensureDbReady();
      const prisma = getPrisma();
      const userCount = await prisma.user.count();
      const rawToken = extractSessionToken(req);
      const found = rawToken ? await lookupSession(rawToken) : null;
      res.json({
        ok: true,
        initialized: userCount > 0,
        authenticated: Boolean(found),
        user: found?.user || null,
        csrfToken: found?.session.csrfToken || null,
      });
    })
  );

  // Guard local-only engine endpoints when running inside Vercel serverless
  router.use((_req, res, next) => {
    if (isVercelCloud) {
      res.status(503).json({
        ok: false,
        cloudMode: true,
        error:
          'Local Windows management engine is unavailable in Vercel serverless. Run `wm dashboard` on your Windows PC to manage projects, databases, and WEBMASTER DRIVE.',
      });
      return;
    }
    next();
  });

  router.post(
    '/auth/setup',
    authLimiter,
    asyncHandler(async (req, res) => {
      await ensureDbReady();
      const prisma = getPrisma();
      const existingCount = await prisma.user.count();
      if (existingCount > 0) {
        throw new EngineError('Admin account is already configured. Please log in.', 409);
      }

      const body = validate(
        z.object({
          username: z.string().trim().min(3).max(50).regex(/^[a-zA-Z0-9._-]+$/),
          password: z.string().min(8).max(128),
        }),
        req.body
      );

      const userId = generateId('usr');
      const now = new Date().toISOString();
      await prisma.user.create({
        data: {
          id: userId,
          username: body.username,
          passwordHash: hashPassword(body.password),
          role: 'admin',
          createdAt: now,
          lastLoginAt: now,
        },
      });

      const sess = await createUserSession(userId);
      await recordBackendAudit({
        actor: body.username,
        action: 'auth.setup',
        targetType: 'user',
        targetId: userId,
        ipAddress: req.ip,
      });

      res.cookie('wm_session', sess.rawToken, {
        httpOnly: true,
        sameSite: 'strict',
        path: '/',
        maxAge: 24 * 60 * 60 * 1000,
      });
      res.status(201).json({
        ok: true,
        user: { id: userId, username: body.username, role: 'admin' },
        csrfToken: sess.csrfToken,
        token: sess.rawToken,
      });
    })
  );

  router.post(
    '/auth/login',
    authLimiter,
    asyncHandler(async (req, res) => {
      await ensureDbReady();
      const body = validate(
        z.object({
          username: z.string().trim().min(1).max(64),
          password: z.string().min(1).max(128),
        }),
        req.body
      );

      const prisma = getPrisma();
      const user = await prisma.user.findUnique({ where: { username: body.username } });
      if (!user || !verifyPassword(body.password, user.passwordHash)) {
        await recordBackendAudit({
          actor: body.username,
          action: 'auth.login',
          targetType: 'user',
          status: 'failed',
          ipAddress: req.ip,
        });
        throw new EngineError('Invalid username or password.', 401);
      }

      await prisma.user.update({
        where: { id: user.id },
        data: { lastLoginAt: new Date().toISOString() },
      });

      const sess = await createUserSession(user.id);
      await recordBackendAudit({
        actor: user.username,
        action: 'auth.login',
        targetType: 'user',
        targetId: user.id,
        ipAddress: req.ip,
      });

      res.cookie('wm_session', sess.rawToken, {
        httpOnly: true,
        sameSite: 'strict',
        path: '/',
        maxAge: 24 * 60 * 60 * 1000,
      });
      res.json({
        ok: true,
        user: { id: user.id, username: user.username, role: user.role },
        csrfToken: sess.csrfToken,
        token: sess.rawToken,
      });
    })
  );

  // All routes below require authenticated session + CSRF on mutations
  router.use(requireAuth);
  router.use(requireCsrf);

  router.post(
    '/auth/logout',
    asyncHandler(async (req, res) => {
      const token = extractSessionToken(req);
      await revokeSession(token);
      await recordBackendAudit({
        actor: req.auth!.user.username,
        action: 'auth.logout',
        targetType: 'session',
        targetId: req.auth!.session.id,
        ipAddress: req.ip,
      });
      res.clearCookie('wm_session', { path: '/' });
      res.json({ ok: true });
    })
  );

  router.get('/auth/me', (req: AuthenticatedRequest, res: Response) => {
    res.json({
      ok: true,
      user: req.auth!.user,
      csrfToken: req.auth!.session.csrfToken,
    });
  });

  // === REAL-TIME SSE STREAM ===
  router.get('/events', (req: AuthenticatedRequest, res: Response) => {
    res.setHeader('Content-Type', 'text/event-stream');
    res.setHeader('Cache-Control', 'no-cache');
    res.setHeader('Connection', 'keep-alive');
    res.flushHeaders();
    res.write(`event: connected\ndata: ${JSON.stringify({ user: req.auth!.user.username })}\n\n`);
    eventBus.addSseClient(res);
  });

  // === SAFE FILESYSTEM DIRECTORY PICKER ===
  router.get(
    '/fs/browse',
    asyncHandler(async (req, res) => {
      const queryPath = typeof req.query.path === 'string' ? req.query.path : undefined;
      const data = await callEngine('fs.browse_local', { path: queryPath });
      res.json({ ok: true, data });
    })
  );

  // === PROJECTS ===
  router.get(
    '/projects',
    asyncHandler(async (_req, res) => {
      const data = await callEngine('projects.list');
      res.json({ ok: true, data });
    })
  );

  router.post(
    '/projects/detect',
    asyncHandler(async (req, res) => {
      const body = validate(z.object({ path: z.string().min(1).max(1024) }), req.body);
      const data = await callEngine('projects.detect', { path: body.path });
      res.json({ ok: true, data });
    })
  );

  router.post(
    '/projects',
    asyncHandler(async (req, res) => {
      const body = validate(
        z.object({
          path: z.string().min(1).max(1024),
          name: z.string().trim().min(1).max(120).optional(),
          port: z.number().int().min(1).max(65535).optional(),
        }),
        req.body
      );
      const data = await callEngine('projects.register', {
        ...body,
        actor: req.auth!.user.username,
      });
      eventBus.publish('projects.updated', { action: 'register', project: data });
      res.status(201).json({ ok: true, data });
    })
  );

  router.post(
    '/projects/template',
    asyncHandler(async (req, res) => {
      const body = validate(
        z.object({
          name: z.string().trim().min(1).max(120),
          template: z.enum(['static', 'express', 'flask', 'react-vite']),
          destination: z.string().min(1).max(1024),
          port: z.number().int().min(1).max(65535).optional(),
        }),
        req.body
      );
      const data = await callEngine('projects.create_template', {
        ...body,
        actor: req.auth!.user.username,
      });
      eventBus.publish('projects.updated', { action: 'create_template', project: data });
      res.status(201).json({ ok: true, data });
    })
  );

  router.get(
    '/projects/:id',
    asyncHandler(async (req, res) => {
      const data = await callEngine('projects.get', { id: req.params.id });
      res.json({ ok: true, data });
    })
  );

  router.get(
    '/projects/:id/inspect',
    asyncHandler(async (req, res) => {
      const data = await callEngine('projects.inspect', { id: req.params.id });
      res.json({ ok: true, data });
    })
  );

  router.post(
    '/projects/:id/redetect',
    asyncHandler(async (req, res) => {
      const data = await callEngine('projects.redetect', {
        id: req.params.id,
        actor: req.auth!.user.username,
      });
      eventBus.publish('projects.updated', { action: 'redetect', project: data });
      res.json({ ok: true, data });
    })
  );

  router.patch(
    '/projects/:id',
    asyncHandler(async (req, res) => {
      const body = validate(
        z.object({
          install_command: z.string().max(500).nullable().optional(),
          build_command: z.string().max(500).nullable().optional(),
          dev_command: z.string().max(500).nullable().optional(),
          prod_command: z.string().max(500).nullable().optional(),
          assigned_port: z.number().int().min(1).max(65535).nullable().optional(),
          restart_policy: z.enum(['always', 'on-failure', 'never']).optional(),
        }),
        req.body || {}
      );
      const data = await callEngine('projects.update_config', {
        id: req.params.id,
        ...body,
        actor: req.auth!.user.username,
      });
      eventBus.publish('projects.updated', { action: 'update', project: data });
      res.json({ ok: true, data });
    })
  );

  router.get(
    '/projects/:id/env',
    asyncHandler(async (req, res) => {
      const data = await callEngine('projects.env_get', { id: req.params.id });
      res.json({ ok: true, data });
    })
  );

  router.put(
    '/projects/:id/env',
    asyncHandler(async (req, res) => {
      const body = validate(z.object({ content: z.string().max(100_000) }), req.body);
      const data = await callEngine('projects.env_save', {
        id: req.params.id,
        content: body.content,
        actor: req.auth!.user.username,
      });
      res.json({ ok: true, data });
    })
  );

  router.delete(
    '/projects/:id',
    asyncHandler(async (req, res) => {
      const body = validate(
        z.object({
          deleteFiles: z.boolean().optional().default(false),
          confirmed: z.boolean().optional().default(false),
        }),
        req.body || {}
      );
      const data = await callEngine('projects.remove', {
        id: req.params.id,
        delete_files: body.deleteFiles,
        confirmed: body.confirmed,
        actor: req.auth!.user.username,
      });
      eventBus.publish('projects.updated', { action: 'remove', id: req.params.id });
      res.json({ ok: true, data });
    })
  );

  router.get(
    '/projects/:id/install-plan',
    asyncHandler(async (req, res) => {
      const includeBuild = req.query.includeBuild === 'true';
      const data = await callEngine('projects.install_plan', {
        id: req.params.id,
        include_build: includeBuild,
      });
      res.json({ ok: true, data });
    })
  );

  router.post(
    '/projects/:id/install',
    asyncHandler(async (req, res) => {
      const body = validate(
        z.object({
          approved: z.boolean(),
          includeBuild: z.boolean().optional().default(false),
        }),
        req.body || {}
      );
      const lockKey = `project:${req.params.id}`;
      acquireLock(lockKey);
      try {
        eventBus.publish('install.started', { projectId: req.params.id });
        const data = await callEngine(
          'projects.install',
          {
            id: req.params.id,
            approved: body.approved,
            include_build: body.includeBuild,
            actor: req.auth!.user.username,
          },
          { eventTopic: 'install.progress' }
        );
        eventBus.publish('install.finished', { projectId: req.params.id, result: data });
        res.json({ ok: true, data });
      } finally {
        releaseLock(lockKey);
      }
    })
  );

  router.post(
    '/projects/:id/start',
    asyncHandler(async (req, res) => {
      const body = validate(
        z.object({
          mode: z.enum(['prod', 'dev']).optional().default('prod'),
          port: z.number().int().min(1).max(65535).optional(),
        }),
        req.body || {}
      );
      const lockKey = `project:${req.params.id}`;
      acquireLock(lockKey);
      try {
        const data = await callEngine('projects.start', {
          id: req.params.id,
          mode: body.mode,
          port: body.port,
          actor: req.auth!.user.username,
        });
        eventBus.publish('process.updated', data);
        res.json({ ok: true, data });
      } finally {
        releaseLock(lockKey);
      }
    })
  );

  router.post(
    '/projects/:id/stop',
    asyncHandler(async (req, res) => {
      const lockKey = `project:${req.params.id}`;
      acquireLock(lockKey);
      try {
        const data = await callEngine('projects.stop', {
          id: req.params.id,
          actor: req.auth!.user.username,
        });
        eventBus.publish('process.updated', data);
        res.json({ ok: true, data });
      } finally {
        releaseLock(lockKey);
      }
    })
  );

  router.post(
    '/projects/:id/restart',
    asyncHandler(async (req, res) => {
      const body = validate(
        z.object({ mode: z.enum(['prod', 'dev']).optional().default('prod') }),
        req.body || {}
      );
      const lockKey = `project:${req.params.id}`;
      acquireLock(lockKey);
      try {
        const data = await callEngine('projects.restart', {
          id: req.params.id,
          mode: body.mode,
          actor: req.auth!.user.username,
        });
        eventBus.publish('process.updated', data);
        res.json({ ok: true, data });
      } finally {
        releaseLock(lockKey);
      }
    })
  );

  router.patch(
    '/projects/:id/restart-policy',
    asyncHandler(async (req, res) => {
      const body = validate(
        z.object({ policy: z.enum(['always', 'on-failure', 'never']) }),
        req.body
      );
      const data = await callEngine('projects.restart_policy', {
        id: req.params.id,
        policy: body.policy,
      });
      res.json({ ok: true, data });
    })
  );

  router.get(
    '/projects/:id/logs',
    asyncHandler(async (req, res) => {
      const lines = Math.min(1000, Math.max(10, Number(req.query.lines || 150)));
      const data = await callEngine('projects.logs', { id: req.params.id, lines });
      res.json({ ok: true, data });
    })
  );

  // === PROCESSES ===
  router.get(
    '/processes',
    asyncHandler(async (_req, res) => {
      const data = await callEngine('processes.list');
      res.json({ ok: true, data });
    })
  );

  // === DATABASES ===
  router.get(
    '/databases',
    asyncHandler(async (_req, res) => {
      const data = await callEngine('databases.list');
      res.json({ ok: true, data });
    })
  );

  router.post(
    '/databases',
    asyncHandler(async (req, res) => {
      const body = validate(
        z.object({
          mode: z.enum(['create', 'register']).default('create'),
          name: z.string().trim().min(1).max(120),
          engine: z.enum(['sqlite', 'mysql', 'postgresql']).optional().default('sqlite'),
          filePath: z.string().optional(),
          connectionUri: z.string().optional(),
          projectId: z.string().optional(),
        }),
        req.body
      );
      const action = body.mode === 'create' ? 'databases.create' : 'databases.register';
      const data = await callEngine(action, {
        name: body.name,
        engine: body.engine,
        file_path: body.filePath,
        connection_uri: body.connectionUri,
        project_id: body.projectId,
        actor: req.auth!.user.username,
      });
      res.status(201).json({ ok: true, data });
    })
  );

  router.post(
    '/databases/:id/test',
    asyncHandler(async (req, res) => {
      const data = await callEngine('databases.test', { id: req.params.id });
      res.json({ ok: true, data });
    })
  );

  router.get(
    '/databases/:id/tables',
    asyncHandler(async (req, res) => {
      const data = await callEngine('databases.tables', { id: req.params.id });
      res.json({ ok: true, data });
    })
  );

  router.get(
    '/databases/:id/integrity',
    asyncHandler(async (req, res) => {
      const data = await callEngine('databases.integrity', { id: req.params.id });
      res.json({ ok: true, data });
    })
  );

  router.post(
    '/databases/:id/migrate',
    asyncHandler(async (req, res) => {
      const body = validate(
        z.object({
          migrationName: z.string().trim().min(1).max(120),
          sqlScript: z.string().min(1).max(200_000),
        }),
        req.body
      );
      const data = await callEngine('databases.migrate', {
        id: req.params.id,
        migration_name: body.migrationName,
        sql_script: body.sqlScript,
        actor: req.auth!.user.username,
      });
      res.json({ ok: true, data });
    })
  );

  router.delete(
    '/databases/:id',
    asyncHandler(async (req, res) => {
      const body = validate(
        z.object({
          deleteFile: z.boolean().optional().default(false),
          confirmed: z.boolean().optional().default(false),
        }),
        req.body || {}
      );
      const data = await callEngine('databases.delete', {
        id: req.params.id,
        delete_file: body.deleteFile,
        confirmed: body.confirmed,
        actor: req.auth!.user.username,
      });
      res.json({ ok: true, data });
    })
  );

  // === STORAGE ===
  router.get(
    '/storage',
    asyncHandler(async (_req, res) => {
      const data = await callEngine('storage.summary');
      res.json({ ok: true, data });
    })
  );

  router.get(
    '/storage/browse',
    asyncHandler(async (req, res) => {
      const relPath = typeof req.query.path === 'string' ? req.query.path : '';
      const projectId = typeof req.query.projectId === 'string' && req.query.projectId ? req.query.projectId : undefined;
      const data = await callEngine('storage.browse', { rel_path: relPath, project_id: projectId });
      res.json({ ok: true, data });
    })
  );

  router.get(
    '/storage/properties',
    asyncHandler(async (req, res) => {
      const q = validate(
        z.object({ relPath: z.string().min(1), projectId: z.string().optional() }),
        req.query
      );
      const data = await callEngine('storage.properties', {
        rel_path: q.relPath,
        project_id: q.projectId,
      });
      res.json({ ok: true, data });
    })
  );

  router.post(
    '/storage/upload',
    asyncHandler(async (req, res) => {
      const body = validate(
        z.object({
          relPath: z.string().min(1).max(512),
          contentBase64: z.string().min(1),
          projectId: z.string().optional(),
          overwrite: z.boolean().optional().default(false),
        }),
        req.body
      );
      const data = await callEngine('storage.upload', {
        rel_path: body.relPath,
        content_base64: body.contentBase64,
        project_id: body.projectId,
        overwrite: body.overwrite,
        actor: req.auth!.user.username,
      });
      res.status(201).json({ ok: true, data });
    })
  );

  router.get(
    '/storage/download',
    asyncHandler(async (req, res) => {
      const q = validate(
        z.object({ relPath: z.string().min(1), projectId: z.string().optional() }),
        req.query
      );
      const data = await callEngine<{ name: string; content_base64: string }>('storage.download', {
        rel_path: q.relPath,
        project_id: q.projectId,
      });
      const buf = Buffer.from(data.content_base64, 'base64');
      res.setHeader('Content-Disposition', `attachment; filename="${data.name.replace(/"/g, '')}"`);
      res.setHeader('Content-Type', 'application/octet-stream');
      res.send(buf);
    })
  );

  router.post(
    '/storage/rename',
    asyncHandler(async (req, res) => {
      const body = validate(
        z.object({
          relPath: z.string().min(1),
          newName: z.string().min(1).max(128),
          projectId: z.string().optional(),
        }),
        req.body
      );
      const data = await callEngine('storage.rename', {
        rel_path: body.relPath,
        new_name: body.newName,
        project_id: body.projectId,
        actor: req.auth!.user.username,
      });
      res.json({ ok: true, data });
    })
  );

  router.post(
    '/storage/move',
    asyncHandler(async (req, res) => {
      const body = validate(
        z.object({
          srcRelPath: z.string().min(1),
          dstRelPath: z.string().min(1),
          projectId: z.string().optional(),
          overwrite: z.boolean().optional().default(false),
        }),
        req.body
      );
      const data = await callEngine('storage.move', {
        src_rel_path: body.srcRelPath,
        dst_rel_path: body.dstRelPath,
        project_id: body.projectId,
        overwrite: body.overwrite,
        actor: req.auth!.user.username,
      });
      res.json({ ok: true, data });
    })
  );

  router.post(
    '/storage/copy',
    asyncHandler(async (req, res) => {
      const body = validate(
        z.object({
          srcRelPath: z.string().min(1),
          dstRelPath: z.string().min(1),
          projectId: z.string().optional(),
          overwrite: z.boolean().optional().default(false),
        }),
        req.body
      );
      const data = await callEngine('storage.copy', {
        src_rel_path: body.srcRelPath,
        dst_rel_path: body.dstRelPath,
        project_id: body.projectId,
        overwrite: body.overwrite,
        actor: req.auth!.user.username,
      });
      res.json({ ok: true, data });
    })
  );

  router.delete(
    '/storage/entry',
    asyncHandler(async (req, res) => {
      const body = validate(
        z.object({
          relPath: z.string().min(1),
          projectId: z.string().optional(),
          confirmed: z.boolean().optional().default(false),
        }),
        req.body || {}
      );
      const data = await callEngine('storage.delete', {
        rel_path: body.relPath,
        project_id: body.projectId,
        confirmed: body.confirmed,
        actor: req.auth!.user.username,
      });
      res.json({ ok: true, data });
    })
  );

  router.get(
    '/storage/search',
    asyncHandler(async (req, res) => {
      const query = typeof req.query.q === 'string' ? req.query.q : '';
      const projectId = typeof req.query.projectId === 'string' && req.query.projectId ? req.query.projectId : undefined;
      const data = await callEngine('storage.search', { query, project_id: projectId });
      res.json({ ok: true, data });
    })
  );

  router.get(
    '/storage/duplicates',
    asyncHandler(async (req, res) => {
      const projectId = typeof req.query.projectId === 'string' && req.query.projectId ? req.query.projectId : undefined;
      const data = await callEngine('storage.duplicates', { project_id: projectId });
      res.json({ ok: true, data });
    })
  );

  router.get(
    '/storage/missing',
    asyncHandler(async (_req, res) => {
      const data = await callEngine('storage.missing');
      res.json({ ok: true, data });
    })
  );

  router.put(
    '/storage/config',
    asyncHandler(async (req, res) => {
      const body = validate(z.object({ storageDir: z.string().min(1).max(1024) }), req.body);
      const data = await callEngine('storage.configure_path', { storage_dir: body.storageDir });
      res.json({ ok: true, data });
    })
  );

  // === BACKUPS ===
  router.get(
    '/backups',
    asyncHandler(async (req, res) => {
      const projectId = typeof req.query.projectId === 'string' ? req.query.projectId : undefined;
      const data = await callEngine('backups.list', { project_id: projectId });
      res.json({ ok: true, data });
    })
  );

  router.post(
    '/backups',
    asyncHandler(async (req, res) => {
      const body = validate(
        z.object({
          backupType: z.enum(['full', 'database', 'storage']).default('full'),
          projectId: z.string().optional(),
          databaseId: z.string().optional(),
          notes: z.string().max(500).optional(),
        }),
        req.body || {}
      );
      const lockKey = `backup:${body.projectId || body.databaseId || 'global'}`;
      acquireLock(lockKey);
      try {
        const data = await callEngine('backups.create', {
          backup_type: body.backupType,
          project_id: body.projectId,
          database_id: body.databaseId,
          notes: body.notes,
          actor: req.auth!.user.username,
        });
        eventBus.publish('backup.created', data);
        res.status(201).json({ ok: true, data });
      } finally {
        releaseLock(lockKey);
      }
    })
  );

  router.get(
    '/backups/:id/verify',
    asyncHandler(async (req, res) => {
      const data = await callEngine('backups.verify', { id: req.params.id });
      res.json({ ok: true, data });
    })
  );

  router.get(
    '/backups/:id/preview',
    asyncHandler(async (req, res) => {
      const data = await callEngine('backups.preview', { id: req.params.id });
      res.json({ ok: true, data });
    })
  );

  router.post(
    '/backups/:id/restore',
    asyncHandler(async (req, res) => {
      const body = validate(
        z.object({
          targetDir: z.string().optional(),
          overwrite: z.boolean().optional().default(false),
          confirmed: z.boolean().optional().default(false),
        }),
        req.body || {}
      );
      const data = await callEngine('backups.restore', {
        id: req.params.id,
        target_dir: body.targetDir,
        overwrite: body.overwrite,
        confirmed: body.confirmed,
        actor: req.auth!.user.username,
      });
      eventBus.publish('backup.restored', data);
      res.json({ ok: true, data });
    })
  );

  // === DEPLOYMENTS ===
  router.get(
    '/deployments',
    asyncHandler(async (req, res) => {
      const projectId = typeof req.query.projectId === 'string' ? req.query.projectId : undefined;
      const data = await callEngine('deployments.list', { project_id: projectId });
      res.json({ ok: true, data });
    })
  );

  router.get(
    '/deployments/adapters',
    asyncHandler(async (_req, res) => {
      const data = await callEngine('deployments.adapters');
      res.json({ ok: true, data });
    })
  );

  router.post(
    '/deployments',
    asyncHandler(async (req, res) => {
      const body = validate(
        z.object({
          projectId: z.string().min(1),
          adapter: z.enum(['local', 'firebase', 'vercel', 'netlify', 'ftp', 'sftp']).default('local'),
          environment: z.enum(['production', 'staging', 'preview']).default('production'),
          config: z.record(z.unknown()).optional().default({}),
          confirmed: z.boolean().optional().default(false),
        }),
        req.body
      );
      const lockKey = `project:${body.projectId}`;
      acquireLock(lockKey);
      try {
        const data = await callEngine('deployments.deploy', {
          project_id: body.projectId,
          adapter: body.adapter,
          environment: body.environment,
          config: body.config,
          confirmed: body.confirmed,
          actor: req.auth!.user.username,
        });
        eventBus.publish('deployment.finished', data);
        res.status(201).json({ ok: true, data });
      } finally {
        releaseLock(lockKey);
      }
    })
  );

  router.post(
    '/deployments/:id/rollback',
    asyncHandler(async (req, res) => {
      const body = validate(
        z.object({ confirmed: z.boolean().optional().default(false) }),
        req.body || {}
      );
      const data = await callEngine('deployments.rollback', {
        id: req.params.id,
        confirmed: body.confirmed,
        actor: req.auth!.user.username,
      });
      res.json({ ok: true, data });
    })
  );

  // === MONITORING, DIAGNOSTICS, LOGS, SETTINGS, SECURITY ===
  router.get(
    '/monitor',
    asyncHandler(async (_req, res) => {
      const data = await callEngine('monitor.metrics');
      res.json({ ok: true, data });
    })
  );

  router.get(
    '/doctor',
    asyncHandler(async (_req, res) => {
      const data = await callEngine('doctor.run');
      res.json({ ok: true, data });
    })
  );

  router.get(
    '/logs',
    asyncHandler(async (req, res) => {
      const limit = Math.min(500, Math.max(10, Number(req.query.limit || 200)));
      const level = typeof req.query.level === 'string' && req.query.level ? req.query.level : undefined;
      const data = await callEngine('logs.system', { limit, level });
      res.json({ ok: true, data });
    })
  );

  router.get(
    '/activities',
    asyncHandler(async (req, res) => {
      const limit = Math.min(200, Math.max(10, Number(req.query.limit || 50)));
      const level = typeof req.query.level === 'string' && req.query.level ? req.query.level : undefined;
      const data = await callEngine('activities.list', { limit, level });
      res.json({ ok: true, data });
    })
  );

  router.get(
    '/audit-logs',
    asyncHandler(async (req, res) => {
      const limit = Math.min(200, Math.max(10, Number(req.query.limit || 100)));
      const data = await callEngine('audit.list', { limit });
      res.json({ ok: true, data });
    })
  );

  router.get(
    '/settings',
    asyncHandler(async (_req, res) => {
      const data = await callEngine('settings.get');
      res.json({ ok: true, data });
    })
  );

  router.put(
    '/settings',
    asyncHandler(async (req, res) => {
      const body = validate(
        z.object({
          key: z.enum([
            'storage_dir',
            'backups_dir',
            'managed_dbs_dir',
            'default_backup_retention',
            'default_restart_policy',
            'max_upload_bytes',
          ]),
          value: z.union([z.string(), z.number()]),
        }),
        req.body
      );
      const data = await callEngine('settings.update', body);
      await recordBackendAudit({
        actor: req.auth!.user.username,
        action: 'settings.update',
        targetType: 'setting',
        targetId: body.key,
        ipAddress: req.ip,
      });
      res.json({ ok: true, data });
    })
  );

  // === WEBMASTER DRIVE ===
  router.get(
    '/drive/status',
    asyncHandler(async (_req, res) => {
      const data = await callEngine('drive.status');
      res.json({ ok: true, data });
    })
  );

  router.get(
    '/drive/config',
    asyncHandler(async (_req, res) => {
      const data = await callEngine('drive.config_get');
      res.json({ ok: true, data });
    })
  );

  router.put(
    '/drive/config',
    asyncHandler(async (req, res) => {
      const body = validate(
        z.object({
          primary_path: z.string().min(1).max(1024).optional(),
          secondary_path: z.string().max(1024).nullable().optional(),
          external_path: z.string().max(1024).nullable().optional(),
          desktop_sync_path: z.string().min(1).max(1024).optional(),
          desktop_integration_enabled: z.boolean().optional(),
          allocation_target_gb: z.number().min(15).max(100000).optional(),
          virtual_drive_enabled: z.boolean().optional(),
          virtual_drive_letter: z.string().min(1).max(3).optional(),
          allow_subst_fallback: z.boolean().optional(),
          startup_enabled: z.boolean().optional(),
          sync_enabled: z.boolean().optional(),
          sync_paused: z.boolean().optional(),
          sync_interval_seconds: z.number().min(1).max(3600).optional(),
          auto_backup: z.boolean().optional(),
          warning_threshold_percent: z.number().min(10).max(99).optional(),
          cloud_adapter: z.string().nullable().optional(),
        }),
        req.body
      );
      const data = await callEngine('drive.config_update', { updates: body });
      await recordBackendAudit({
        actor: req.auth!.user.username,
        action: 'drive.config_update',
        targetType: 'drive',
        ipAddress: req.ip,
      });
      eventBus.publish('drive.updated', { action: 'config' });
      res.json({ ok: true, data });
    })
  );

  router.post(
    '/drive/allocate',
    asyncHandler(async (req, res) => {
      const body = validate(
        z.object({
          targetPath: z.string().min(1).max(1024).optional(),
          targetGb: z.number().min(15).max(100000).optional().default(15),
        }),
        req.body || {}
      );
      const data = await callEngine<{ ok: boolean; error?: string }>('drive.allocate', {
        target_path: body.targetPath,
        target_gb: body.targetGb,
      });
      if (!data.ok) {
        res.status(400).json({ ok: false, error: data.error || 'Allocation failed', data });
        return;
      }
      await recordBackendAudit({
        actor: req.auth!.user.username,
        action: 'drive.allocate',
        targetType: 'drive',
        details: body,
        ipAddress: req.ip,
      });
      eventBus.publish('drive.updated', { action: 'allocate' });
      res.json({ ok: true, data });
    })
  );

  router.get(
    '/drive/drives',
    asyncHandler(async (_req, res) => {
      const data = await callEngine('drive.drives');
      res.json({ ok: true, data });
    })
  );

  router.post(
    '/drive/index',
    asyncHandler(async (_req, res) => {
      const data = await callEngine('drive.index');
      res.json({ ok: true, data });
    })
  );

  router.get(
    '/drive/verify',
    asyncHandler(async (_req, res) => {
      const data = await callEngine('drive.verify');
      res.json({ ok: true, data });
    })
  );

  router.get(
    '/drive/files',
    asyncHandler(async (req, res) => {
      const data = await callEngine('drive.files', {
        rel_path: typeof req.query.path === 'string' ? req.query.path : '',
        search: typeof req.query.search === 'string' ? req.query.search : '',
        category: typeof req.query.category === 'string' ? req.query.category : 'all',
        sort_by: typeof req.query.sortBy === 'string' ? req.query.sortBy : 'name',
        sort_dir: typeof req.query.sortDir === 'string' ? req.query.sortDir : 'asc',
      });
      res.json({ ok: true, data });
    })
  );

  router.get(
    '/drive/properties',
    asyncHandler(async (req, res) => {
      const q = validate(z.object({ relPath: z.string().min(1) }), req.query);
      const data = await callEngine('drive.properties', { rel_path: q.relPath });
      res.json({ ok: true, data });
    })
  );

  router.get(
    '/drive/preview',
    asyncHandler(async (req, res) => {
      const q = validate(z.object({ relPath: z.string().min(1) }), req.query);
      const data = await callEngine('drive.preview', { rel_path: q.relPath });
      res.json({ ok: true, data });
    })
  );

  router.get(
    '/drive/download',
    asyncHandler(async (req, res) => {
      const q = validate(z.object({ relPath: z.string().min(1) }), req.query);
      const data = await callEngine<{ name: string; content_base64: string }>('drive.download', {
        rel_path: q.relPath,
      });
      const buf = Buffer.from(data.content_base64, 'base64');
      res.setHeader('Content-Disposition', `attachment; filename="${data.name.replace(/"/g, '')}"`);
      res.setHeader('Content-Type', 'application/octet-stream');
      res.send(buf);
    })
  );

  router.post(
    '/drive/folder',
    asyncHandler(async (req, res) => {
      const body = validate(z.object({ relPath: z.string().min(1).max(512) }), req.body);
      const data = await callEngine('drive.mkdir', { rel_path: body.relPath });
      eventBus.publish('drive.updated', { action: 'mkdir' });
      res.status(201).json({ ok: true, data });
    })
  );

  router.post(
    '/drive/file',
    asyncHandler(async (req, res) => {
      const body = validate(
        z.object({
          relPath: z.string().min(1).max(512),
          content: z.string().max(1_000_000).optional().default(''),
          overwrite: z.boolean().optional().default(false),
        }),
        req.body
      );
      const data = await callEngine('drive.create_file', {
        rel_path: body.relPath,
        content: body.content,
        overwrite: body.overwrite,
      });
      eventBus.publish('drive.updated', { action: 'create_file' });
      res.status(201).json({ ok: true, data });
    })
  );

  router.post(
    '/drive/upload',
    asyncHandler(async (req, res) => {
      const body = validate(
        z.object({
          relPath: z.string().min(1).max(512),
          contentBase64: z.string().min(1),
          overwrite: z.boolean().optional().default(false),
        }),
        req.body
      );
      const data = await callEngine('drive.upload', {
        rel_path: body.relPath,
        content_base64: body.contentBase64,
        overwrite: body.overwrite,
      });
      eventBus.publish('drive.updated', { action: 'upload' });
      res.status(201).json({ ok: true, data });
    })
  );

  router.post(
    '/drive/rename',
    asyncHandler(async (req, res) => {
      const body = validate(
        z.object({ relPath: z.string().min(1), newName: z.string().min(1).max(128) }),
        req.body
      );
      const data = await callEngine('drive.rename', {
        rel_path: body.relPath,
        new_name: body.newName,
      });
      eventBus.publish('drive.updated', { action: 'rename' });
      res.json({ ok: true, data });
    })
  );

  router.post(
    '/drive/copy',
    asyncHandler(async (req, res) => {
      const body = validate(
        z.object({
          items: z.array(z.string().min(1)).min(1),
          destDirRel: z.string().optional().default(''),
          overwrite: z.boolean().optional().default(false),
        }),
        req.body
      );
      const data = await callEngine('drive.copy', {
        items: body.items,
        dest_dir_rel: body.destDirRel,
        overwrite: body.overwrite,
      });
      eventBus.publish('drive.updated', { action: 'copy' });
      res.json({ ok: true, data });
    })
  );

  router.post(
    '/drive/move',
    asyncHandler(async (req, res) => {
      const body = validate(
        z.object({
          items: z.array(z.string().min(1)).min(1),
          destDirRel: z.string().optional().default(''),
          overwrite: z.boolean().optional().default(false),
        }),
        req.body
      );
      const data = await callEngine('drive.move', {
        items: body.items,
        dest_dir_rel: body.destDirRel,
        overwrite: body.overwrite,
      });
      eventBus.publish('drive.updated', { action: 'move' });
      res.json({ ok: true, data });
    })
  );

  router.delete(
    '/drive/files',
    asyncHandler(async (req, res) => {
      const body = validate(
        z.object({
          items: z.array(z.string().min(1)).min(1),
          confirmed: z.boolean().optional().default(false),
          permanent: z.boolean().optional().default(false),
        }),
        req.body || {}
      );
      const data = await callEngine('drive.delete', body);
      await recordBackendAudit({
        actor: req.auth!.user.username,
        action: 'drive.delete',
        targetType: 'drive',
        details: body,
        ipAddress: req.ip,
      });
      eventBus.publish('drive.updated', { action: 'delete' });
      res.json({ ok: true, data });
    })
  );

  router.post(
    '/drive/desktop/enable',
    asyncHandler(async (_req, res) => {
      const data = await callEngine('drive.desktop_enable');
      eventBus.publish('drive.updated', { action: 'desktop.enable' });
      res.json({ ok: true, data });
    })
  );

  router.post(
    '/drive/desktop/disable',
    asyncHandler(async (_req, res) => {
      const data = await callEngine('drive.desktop_disable');
      eventBus.publish('drive.updated', { action: 'desktop.disable' });
      res.json({ ok: true, data });
    })
  );

  router.get(
    '/drive/desktop/status',
    asyncHandler(async (_req, res) => {
      const data = await callEngine('drive.desktop_status');
      res.json({ ok: true, data });
    })
  );

  router.get(
    '/drive/check',
    asyncHandler(async (_req, res) => {
      const data = await callEngine('drive.check');
      res.json({ ok: true, data });
    })
  );

  router.post(
    '/drive/recover',
    asyncHandler(async (_req, res) => {
      const data = await callEngine('drive.recover');
      eventBus.publish('drive.updated', { action: 'recover' });
      res.json({ ok: true, data });
    })
  );

  router.post(
    '/drive/startup',
    asyncHandler(async (req, res) => {
      const body = validate(
        z.object({ enable: z.boolean(), confirmed: z.boolean().optional().default(false) }),
        req.body
      );
      const data = await callEngine('drive.startup', body);
      res.json({ ok: true, data });
    })
  );

  router.get(
    '/drive/operations',
    asyncHandler(async (_req, res) => {
      const data = await callEngine('drive.operations', { limit: 100 });
      res.json({ ok: true, data });
    })
  );

  router.post(
    '/drive/virtual/mount',
    asyncHandler(async (req, res) => {
      const body = validate(
        z.object({
          letter: z.string().min(1).max(3).optional(),
          allowSubstFallback: z.boolean().optional(),
        }),
        req.body || {}
      );
      const data = await callEngine('drive.virtual_mount', {
        letter: body.letter,
        allow_subst_fallback: body.allowSubstFallback,
      });
      eventBus.publish('drive.updated', { action: 'virtual.mount' });
      res.json({ ok: true, data });
    })
  );

  router.post(
    '/drive/virtual/unmount',
    asyncHandler(async (req, res) => {
      const body = validate(z.object({ letter: z.string().min(1).max(3).optional() }), req.body || {});
      const data = await callEngine('drive.virtual_unmount', body);
      eventBus.publish('drive.updated', { action: 'virtual.unmount' });
      res.json({ ok: true, data });
    })
  );

  router.get(
    '/drive/backups',
    asyncHandler(async (_req, res) => {
      const data = await callEngine('drive.backups_list');
      res.json({ ok: true, data });
    })
  );

  router.post(
    '/drive/backups',
    asyncHandler(async (req, res) => {
      const body = validate(z.object({ notes: z.string().max(500).optional() }), req.body || {});
      const data = await callEngine('drive.backup_create', body);
      eventBus.publish('drive.updated', { action: 'backup' });
      res.status(201).json({ ok: true, data });
    })
  );

  router.post(
    '/drive/backups/:id/restore',
    asyncHandler(async (req, res) => {
      const body = validate(
        z.object({
          targetPath: z.string().max(1024).optional(),
          overwrite: z.boolean().optional().default(false),
          confirmed: z.boolean().optional().default(false),
        }),
        req.body || {}
      );
      const data = await callEngine('drive.backup_restore', {
        id: req.params.id,
        target_path: body.targetPath,
        overwrite: body.overwrite,
        confirmed: body.confirmed,
      });
      eventBus.publish('drive.updated', { action: 'restore' });
      res.json({ ok: true, data });
    })
  );

  // Error handler for API router
  router.use((err: unknown, _req: Request, res: Response, _next: NextFunction) => {
    if (err instanceof EngineError) {
      res.status(err.status).json({ ok: false, error: redactText(err.message) });
      return;
    }
    const message = err instanceof Error ? err.message : 'Internal server error';
    res.status(500).json({ ok: false, error: redactText(message) });
  });

  return router;
}
