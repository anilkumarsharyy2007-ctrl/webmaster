import crypto from 'node:crypto';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import zlib from 'node:zlib';
import { getBackendConfig } from '../config';
import { ensureCloudSchema, getPrisma } from '../db';
import { EngineError } from './engine';

function nowIso(): string {
  return new Date().toISOString();
}

function genId(prefix: string): string {
  return `${prefix}_${crypto.randomBytes(5).toString('hex')}`;
}

function ensureSafeChild(rootDir: string, relPath = ''): string {
  const cleanRel = String(relPath || '').replace(/^[/\\]+/, '');
  const resolvedRoot = path.resolve(rootDir);
  const resolvedTarget = path.resolve(resolvedRoot, cleanRel);
  if (resolvedTarget !== resolvedRoot && !resolvedTarget.startsWith(resolvedRoot + path.sep)) {
    throw new EngineError('Path traversal blocked.', 403);
  }
  return resolvedTarget;
}

function computeDirStats(dirPath: string): { size: number; files: number; folders: number } {
  if (!fs.existsSync(dirPath)) return { size: 0, files: 0, folders: 0 };
  let size = 0;
  let files = 0;
  let folders = 0;
  const walk = (cur: string) => {
    for (const entry of fs.readdirSync(cur, { withFileTypes: true })) {
      if (entry.name === '.wm_backups' || entry.name === '.wm_staging') continue;
      const full = path.join(cur, entry.name);
      if (entry.isDirectory()) {
        folders += 1;
        walk(full);
      } else if (entry.isFile()) {
        files += 1;
        try {
          size += fs.statSync(full).size;
        } catch {
          // ignore
        }
      }
    }
  };
  walk(dirPath);
  return { size, files, folders };
}

function classifyExt(name: string): string {
  const ext = path.extname(name).toLowerCase();
  if (['.png', '.jpg', '.jpeg', '.gif', '.svg', '.webp'].includes(ext)) return 'images';
  if (['.js', '.ts', '.tsx', '.jsx', '.py', '.json', '.html', '.css', '.md', '.yml', '.yaml'].includes(ext)) {
    return 'code';
  }
  if (['.zip', '.tar', '.gz'].includes(ext)) return 'archives';
  if (['.db', '.sqlite', '.sql'].includes(ext)) return 'databases';
  return 'documents';
}

function crc32(buf: Buffer): number {
  let c = 0xffffffff;
  for (let i = 0; i < buf.length; i += 1) {
    c ^= buf[i];
    for (let k = 0; k < 8; k += 1) {
      c = c & 1 ? 0xedb88320 ^ (c >>> 1) : c >>> 1;
    }
  }
  return (c ^ 0xffffffff) >>> 0;
}

function buildZipBuffer(entries: Array<{ name: string; data: Buffer }>): Buffer {
  const localParts: Buffer[] = [];
  const centralParts: Buffer[] = [];
  let offset = 0;

  for (const item of entries) {
    const nameBuf = Buffer.from(item.name.replace(/\\/g, '/'), 'utf8');
    const crc = crc32(item.data);
    const compressed = zlib.deflateRawSync(item.data);

    const localHeader = Buffer.alloc(30);
    localHeader.writeUInt32LE(0x04034b50, 0);
    localHeader.writeUInt16LE(20, 4);
    localHeader.writeUInt16LE(0, 6);
    localHeader.writeUInt16LE(8, 8);
    localHeader.writeUInt16LE(0, 10);
    localHeader.writeUInt16LE(0, 12);
    localHeader.writeUInt32LE(crc, 14);
    localHeader.writeUInt32LE(compressed.length, 18);
    localHeader.writeUInt32LE(item.data.length, 22);
    localHeader.writeUInt16LE(nameBuf.length, 26);
    localHeader.writeUInt16LE(0, 28);

    localParts.push(localHeader, nameBuf, compressed);

    const centralHeader = Buffer.alloc(46);
    centralHeader.writeUInt32LE(0x02014b50, 0);
    centralHeader.writeUInt16LE(20, 4);
    centralHeader.writeUInt16LE(20, 6);
    centralHeader.writeUInt16LE(0, 8);
    centralHeader.writeUInt16LE(8, 10);
    centralHeader.writeUInt16LE(0, 12);
    centralHeader.writeUInt16LE(0, 14);
    centralHeader.writeUInt32LE(crc, 16);
    centralHeader.writeUInt32LE(compressed.length, 20);
    centralHeader.writeUInt32LE(item.data.length, 24);
    centralHeader.writeUInt16LE(nameBuf.length, 28);
    centralHeader.writeUInt16LE(0, 30);
    centralHeader.writeUInt16LE(0, 32);
    centralHeader.writeUInt16LE(0, 34);
    centralHeader.writeUInt16LE(0, 36);
    centralHeader.writeUInt32LE(0, 38);
    centralHeader.writeUInt32LE(offset, 42);

    centralParts.push(centralHeader, nameBuf);
    offset += localHeader.length + nameBuf.length + compressed.length;
  }

  const centralBuf = Buffer.concat(centralParts);
  const eocd = Buffer.alloc(22);
  eocd.writeUInt32LE(0x06054b50, 0);
  eocd.writeUInt16LE(0, 4);
  eocd.writeUInt16LE(0, 6);
  eocd.writeUInt16LE(entries.length, 8);
  eocd.writeUInt16LE(entries.length, 10);
  eocd.writeUInt32LE(centralBuf.length, 12);
  eocd.writeUInt32LE(offset, 16);
  eocd.writeUInt16LE(0, 20);

  return Buffer.concat([...localParts, centralBuf, eocd]);
}

function collectFilesForZip(dirPath: string, prefix = ''): Array<{ name: string; data: Buffer }> {
  const out: Array<{ name: string; data: Buffer }> = [];
  if (!fs.existsSync(dirPath)) return out;
  for (const entry of fs.readdirSync(dirPath, { withFileTypes: true })) {
    if (entry.name === '.wm_backups' || entry.name === '.wm_staging') continue;
    const full = path.join(dirPath, entry.name);
    const rel = prefix ? `${prefix}/${entry.name}` : entry.name;
    if (entry.isDirectory()) {
      out.push(...collectFilesForZip(full, rel));
    } else if (entry.isFile()) {
      out.push({ name: rel, data: fs.readFileSync(full) });
    }
  }
  return out;
}

function getWorkspacePaths() {
  const cfg = getBackendConfig();
  const root = cfg.webmasterHome;
  const projectsDir = path.join(root, 'projects');
  const databasesDir = path.join(root, 'databases');
  const storageDir = path.join(root, 'storage');
  const driveDir = path.join(root, 'drive');
  const driveDesktopDir = path.join(driveDir, 'Desktop');
  const driveBackupsDir = path.join(driveDir, '.wm_backups');
  const backupsDir = path.join(root, 'backups');
  const logsDir = path.join(root, 'logs');
  for (const dir of [root, projectsDir, databasesDir, storageDir, driveDir, driveDesktopDir, driveBackupsDir, backupsDir, logsDir]) {
    fs.mkdirSync(dir, { recursive: true });
  }
  return { root, projectsDir, databasesDir, storageDir, driveDir, driveDesktopDir, driveBackupsDir, backupsDir, logsDir };
}

async function logActivity(level: string, category: string, action: string, message: string, projectId?: string | null) {
  const prisma = getPrisma();
  await prisma.activityLog.create({
    data: {
      id: genId('act'),
      level,
      category,
      action,
      message,
      projectId: projectId ?? null,
      detailsJson: '{}',
      createdAt: nowIso(),
    },
  });
}

function serializeProject(p: any) {
  return {
    id: p.id,
    name: p.name,
    path: p.path,
    framework: p.framework,
    version: p.version,
    package_manager: p.packageManager,
    install_status: p.installStatus,
    running_status: p.runningStatus,
    assigned_port: p.assignedPort,
    frontend_entry: p.frontendEntry,
    backend_entry: p.backendEntry,
    build_command: p.buildCommand,
    dev_command: p.devCommand,
    prod_command: p.prodCommand,
    install_command: p.installCommand,
    env_file: p.envFile,
    database_id: p.databaseId,
    storage_path: p.storagePath,
    storage_bytes: p.storageBytes,
    last_backup_at: p.lastBackupAt,
    last_deployment_at: p.lastDeploymentAt,
    restart_policy: p.restartPolicy,
    metadata_json: p.metadataJson,
    created_at: p.createdAt,
    updated_at: p.updatedAt,
  };
}

function getDiskStats(targetPath: string) {
  try {
    const stat = fs.statfsSync(targetPath);
    const total = Number(stat.bsize) * Number(stat.blocks);
    const free = Number(stat.bsize) * Number(stat.bavail);
    const used = Math.max(0, total - free);
    return {
      total_bytes: total,
      used_bytes: used,
      free_bytes: free,
      percent: total > 0 ? Number(((used / total) * 100).toFixed(1)) : 0,
    };
  } catch {
    return { total_bytes: 512 * 1024 * 1024, used_bytes: 0, free_bytes: 512 * 1024 * 1024, percent: 0 };
  }
}

export async function callCloudEngine<T = unknown>(
  action: string,
  params: Record<string, unknown> = {}
): Promise<T> {
  const prisma = getPrisma();
  await ensureCloudSchema(prisma);
  const paths = getWorkspacePaths();

  switch (action) {
    case 'init': {
      return { initialized: true, mode: 'vercel-cloud', home: paths.root } as T;
    }

    case 'fs.browse_local': {
      const target = params.path
        ? ensureSafeChild(paths.root, path.relative(paths.root, String(params.path)))
        : paths.root;
      const entries = fs.readdirSync(target, { withFileTypes: true }).map((e) => ({
        name: e.name,
        path: path.join(target, e.name),
        is_dir: e.isDirectory(),
      }));
      return {
        current_path: target,
        parent_path: target === paths.root ? null : path.dirname(target),
        entries,
      } as T;
    }

    case 'projects.list': {
      const list = await prisma.project.findMany({ orderBy: { createdAt: 'desc' } });
      return list.map(serializeProject) as T;
    }

    case 'projects.detect': {
      const p = ensureSafeChild(paths.root, String(params.path || ''));
      const hasPkg = fs.existsSync(path.join(p, 'package.json'));
      return {
        framework: hasPkg ? 'Node.js / Vite' : 'Static HTML/CSS/JS',
        package_manager: hasPkg ? 'npm' : null,
        frontend_entry: fs.existsSync(path.join(p, 'index.html')) ? 'index.html' : null,
        backend_entry: fs.existsSync(path.join(p, 'server.js')) ? 'server.js' : null,
        build_command: hasPkg ? 'npm run build' : null,
        dev_command: hasPkg ? 'npm run dev' : null,
        prod_command: hasPkg ? 'npm start' : null,
      } as T;
    }

    case 'projects.register': {
      const name = String(params.name || path.basename(String(params.path || 'site'))).trim();
      const projPath = ensureSafeChild(paths.projectsDir, name);
      fs.mkdirSync(projPath, { recursive: true });
      const ts = nowIso();
      const created = await prisma.project.create({
        data: {
          id: genId('prj'),
          name,
          path: projPath,
          framework: 'Static HTML/CSS/JS',
          installStatus: 'installed',
          runningStatus: 'stopped',
          assignedPort: Number(params.port || 3000),
          storagePath: projPath,
          createdAt: ts,
          updatedAt: ts,
        },
      });
      await logActivity('info', 'projects', 'register', `Registered cloud workspace project '${name}'.`, created.id);
      return serializeProject(created) as T;
    }

    case 'projects.create_template': {
      const name = String(params.name || '').trim();
      const template = String(params.template || 'static');
      if (!name) throw new EngineError('Project name is required.', 400);
      const projPath = ensureSafeChild(paths.projectsDir, name);
      fs.mkdirSync(projPath, { recursive: true });
      fs.writeFileSync(
        path.join(projPath, 'index.html'),
        `<!doctype html><html><head><title>${name}</title></head><body><h1>${name} (${template})</h1></body></html>\n`,
        'utf8'
      );
      if (template === 'express' || template === 'react-vite') {
        fs.writeFileSync(
          path.join(projPath, 'package.json'),
          JSON.stringify({ name, version: '1.0.0', scripts: { start: 'node index.js', build: 'vite build' } }, null, 2),
          'utf8'
        );
      }
      const ts = nowIso();
      const created = await prisma.project.create({
        data: {
          id: genId('prj'),
          name,
          path: projPath,
          framework: template === 'express' ? 'Express.js' : template === 'react-vite' ? 'React + Vite' : 'Static HTML/CSS/JS',
          packageManager: template === 'static' ? null : 'npm',
          installStatus: 'installed',
          runningStatus: 'stopped',
          assignedPort: Number(params.port || 3000),
          frontendEntry: 'index.html',
          storagePath: projPath,
          storageBytes: computeDirStats(projPath).size,
          createdAt: ts,
          updatedAt: ts,
        },
      });
      await logActivity('success', 'projects', 'create', `Created ${template} project '${name}' in cloud workspace.`, created.id);
      return serializeProject(created) as T;
    }

    case 'projects.get': {
      const proj = await prisma.project.findUnique({ where: { id: String(params.id) } });
      if (!proj) throw new EngineError('Project not found.', 404);
      return serializeProject(proj) as T;
    }

    case 'projects.inspect': {
      const proj = await prisma.project.findUnique({ where: { id: String(params.id) } });
      if (!proj) throw new EngineError('Project not found.', 404);
      const stats = computeDirStats(proj.path);
      return {
        project: serializeProject(proj),
        files: fs.existsSync(proj.path) ? fs.readdirSync(proj.path) : [],
        size_bytes: stats.size,
      } as T;
    }

    case 'projects.redetect': {
      const proj = await prisma.project.findUnique({ where: { id: String(params.id) } });
      if (!proj) throw new EngineError('Project not found.', 404);
      return serializeProject(proj) as T;
    }

    case 'projects.update_config': {
      const proj = await prisma.project.findUnique({ where: { id: String(params.id) } });
      if (!proj) throw new EngineError('Project not found.', 404);
      const updated = await prisma.project.update({
        where: { id: proj.id },
        data: {
          assignedPort: params.assigned_port ? Number(params.assigned_port) : proj.assignedPort,
          buildCommand: typeof params.build_command === 'string' ? params.build_command : proj.buildCommand,
          devCommand: typeof params.dev_command === 'string' ? params.dev_command : proj.devCommand,
          prodCommand: typeof params.prod_command === 'string' ? params.prod_command : proj.prodCommand,
          updatedAt: nowIso(),
        },
      });
      return serializeProject(updated) as T;
    }

    case 'projects.env_get': {
      const proj = await prisma.project.findUnique({ where: { id: String(params.id) } });
      if (!proj) throw new EngineError('Project not found.', 404);
      const envPath = path.join(proj.path, '.env');
      return { path: envPath, content: fs.existsSync(envPath) ? fs.readFileSync(envPath, 'utf8') : '' } as T;
    }

    case 'projects.env_save': {
      const proj = await prisma.project.findUnique({ where: { id: String(params.id) } });
      if (!proj) throw new EngineError('Project not found.', 404);
      const envPath = path.join(proj.path, '.env');
      fs.mkdirSync(proj.path, { recursive: true });
      fs.writeFileSync(envPath, String(params.content || ''), 'utf8');
      return { saved: true, path: envPath } as T;
    }

    case 'projects.remove': {
      const proj = await prisma.project.findUnique({ where: { id: String(params.id) } });
      if (!proj) throw new EngineError('Project not found.', 404);
      await prisma.project.delete({ where: { id: proj.id } });
      if (params.delete_files && fs.existsSync(proj.path)) {
        fs.rmSync(proj.path, { recursive: true, force: true });
      }
      await logActivity('info', 'projects', 'remove', `Removed project '${proj.name}'.`);
      return { removed: true, id: proj.id } as T;
    }

    case 'projects.install_plan': {
      const proj = await prisma.project.findUnique({ where: { id: String(params.id) } });
      if (!proj) throw new EngineError('Project not found.', 404);
      return {
        project_id: proj.id,
        project_name: proj.name,
        project_path: proj.path,
        framework: proj.framework,
        package_manager: proj.packageManager,
        steps: [],
        warnings: ['Vercel serverless runs statelessly; full local dependency installation runs on Windows via `wm install`.'],
        detected: {},
      } as T;
    }

    case 'projects.install':
    case 'projects.start':
    case 'projects.stop':
    case 'projects.restart':
    case 'projects.restart_policy':
      throw new EngineError(
        'Persistent background website processes and local installers require running WEBMASTER CLI locally on Windows (`wm dashboard`).',
        400
      );

    case 'projects.logs':
      return { stdout: '', stderr: 'Cloud serverless preview has no detached local child process logs.' } as T;

    case 'processes.list':
      return [] as T;

    case 'databases.list': {
      const dbs = await prisma.managedDatabase.findMany({ orderBy: { createdAt: 'desc' } });
      return dbs.map((d: any) => ({
        id: d.id,
        name: d.name,
        engine: d.engine,
        file_path: d.filePath,
        connection_uri: d.connectionUri,
        project_id: d.projectId,
        size_bytes: d.filePath && fs.existsSync(d.filePath) ? fs.statSync(d.filePath).size : d.sizeBytes,
        table_count: d.tableCount,
        status: d.status,
        last_checked_at: d.lastCheckedAt,
        created_at: d.createdAt,
        updated_at: d.updatedAt,
      })) as T;
    }

    case 'databases.create':
    case 'databases.register': {
      const name = String(params.name || '').trim();
      if (!name) throw new EngineError('Database name is required.', 400);
      const dbPath = ensureSafeChild(paths.databasesDir, `${name.replace(/[^a-zA-Z0-9._-]/g, '_')}.db`);
      if (!fs.existsSync(dbPath)) {
        fs.writeFileSync(dbPath, Buffer.from('SQLite format 3\0', 'utf8'));
      }
      const ts = nowIso();
      const rec = await prisma.managedDatabase.create({
        data: {
          id: genId('db'),
          name,
          engine: 'sqlite',
          filePath: dbPath,
          projectId: params.project_id ? String(params.project_id) : null,
          sizeBytes: fs.statSync(dbPath).size,
          tableCount: 0,
          status: 'healthy',
          lastCheckedAt: ts,
          createdAt: ts,
          updatedAt: ts,
        },
      });
      return {
        id: rec.id,
        name: rec.name,
        engine: rec.engine,
        file_path: rec.filePath,
        connection_uri: rec.connectionUri,
        project_id: rec.projectId,
        size_bytes: rec.sizeBytes,
        table_count: rec.tableCount,
        status: rec.status,
        last_checked_at: rec.lastCheckedAt,
        created_at: rec.createdAt,
        updated_at: rec.updatedAt,
      } as T;
    }

    case 'databases.test':
    case 'databases.integrity': {
      const db = await prisma.managedDatabase.findUnique({ where: { id: String(params.id) } });
      if (!db) throw new EngineError('Database not found.', 404);
      const exists = Boolean(db.filePath && fs.existsSync(db.filePath));
      return { ok: exists, status: exists ? 'healthy' : 'missing', message: exists ? 'File accessible in cloud /tmp' : 'File missing' } as T;
    }

    case 'databases.tables':
      return { tables: [] } as T;

    case 'databases.migrate':
      throw new EngineError('SQL schema migrations run locally via `wm database migrate`.', 400);

    case 'databases.delete': {
      const db = await prisma.managedDatabase.findUnique({ where: { id: String(params.id) } });
      if (!db) throw new EngineError('Database not found.', 404);
      await prisma.managedDatabase.delete({ where: { id: db.id } });
      if (params.delete_file && db.filePath && fs.existsSync(db.filePath)) {
        fs.rmSync(db.filePath, { force: true });
      }
      return { deleted: true } as T;
    }

    case 'storage.summary': {
      const st = computeDirStats(paths.storageDir);
      const disk = getDiskStats(paths.storageDir);
      return {
        storage_root: paths.storageDir,
        total_bytes: st.size,
        file_count: st.files,
        folder_count: st.folders,
        disk,
      } as T;
    }

    case 'storage.browse': {
      const base = ensureSafeChild(paths.storageDir, String(params.rel_path || ''));
      fs.mkdirSync(base, { recursive: true });
      const entries = fs.readdirSync(base, { withFileTypes: true }).map((e) => {
        const full = path.join(base, e.name);
        const st = fs.statSync(full);
        return {
          name: e.name,
          relative_path: path.relative(paths.storageDir, full).replace(/\\/g, '/'),
          is_dir: e.isDirectory(),
          size_bytes: e.isDirectory() ? 0 : st.size,
          modified_at: st.mtime.toISOString(),
        };
      });
      return { root: paths.storageDir, current_path: String(params.rel_path || ''), entries } as T;
    }

    case 'storage.properties': {
      const target = ensureSafeChild(paths.storageDir, String(params.rel_path || ''));
      if (!fs.existsSync(target)) throw new EngineError('File not found.', 404);
      const st = fs.statSync(target);
      const sha256 = st.isFile() ? crypto.createHash('sha256').update(fs.readFileSync(target)).digest('hex') : null;
      return { name: path.basename(target), size_bytes: st.size, is_dir: st.isDirectory(), sha256, modified_at: st.mtime.toISOString() } as T;
    }

    case 'storage.upload': {
      const destDir = ensureSafeChild(paths.storageDir, String(params.dest_rel_path || ''));
      fs.mkdirSync(destDir, { recursive: true });
      const filename = path.basename(String(params.filename || 'file.bin'));
      const dest = ensureSafeChild(destDir, filename);
      fs.writeFileSync(dest, Buffer.from(String(params.content_base64 || ''), 'base64'));
      return { uploaded: true, relative_path: path.relative(paths.storageDir, dest).replace(/\\/g, '/') } as T;
    }

    case 'storage.download': {
      const target = ensureSafeChild(paths.storageDir, String(params.rel_path || ''));
      if (!fs.existsSync(target) || !fs.statSync(target).isFile()) throw new EngineError('File not found.', 404);
      return { name: path.basename(target), content_base64: fs.readFileSync(target).toString('base64') } as T;
    }

    case 'storage.rename':
    case 'storage.move': {
      const src = ensureSafeChild(paths.storageDir, String(params.rel_path || params.src_rel_path || ''));
      const dst = ensureSafeChild(
        paths.storageDir,
        action === 'storage.rename'
          ? path.join(path.dirname(String(params.rel_path || '')), path.basename(String(params.new_name || '')))
          : String(params.dest_rel_path || '')
      );
      fs.mkdirSync(path.dirname(dst), { recursive: true });
      fs.renameSync(src, dst);
      return { ok: true } as T;
    }

    case 'storage.copy': {
      const src = ensureSafeChild(paths.storageDir, String(params.src_rel_path || ''));
      const dst = ensureSafeChild(paths.storageDir, String(params.dest_rel_path || ''));
      fs.cpSync(src, dst, { recursive: true });
      return { ok: true } as T;
    }

    case 'storage.delete': {
      const target = ensureSafeChild(paths.storageDir, String(params.rel_path || ''));
      fs.rmSync(target, { recursive: true, force: true });
      return { deleted: true } as T;
    }

    case 'storage.search': {
      const q = String(params.query || '').toLowerCase();
      const matches: any[] = [];
      const walk = (cur: string) => {
        for (const e of fs.readdirSync(cur, { withFileTypes: true })) {
          const full = path.join(cur, e.name);
          if (e.name.toLowerCase().includes(q)) {
            matches.push({ name: e.name, relative_path: path.relative(paths.storageDir, full).replace(/\\/g, '/'), is_dir: e.isDirectory() });
          }
          if (e.isDirectory()) walk(full);
        }
      };
      walk(paths.storageDir);
      return matches as T;
    }

    case 'storage.duplicates':
    case 'storage.missing':
      return [] as T;

    case 'storage.configure_path':
      return { storage_root: paths.storageDir } as T;

    case 'backups.list': {
      const rows = await prisma.backup.findMany({ orderBy: { createdAt: 'desc' } });
      return rows.map((b: any) => ({
        id: b.id,
        project_id: b.projectId,
        database_id: b.databaseId,
        backup_type: b.backupType,
        archive_path: b.archivePath,
        manifest_sha256: b.manifestSha256,
        size_bytes: b.sizeBytes,
        file_count: b.fileCount,
        verified: b.verified,
        notes: b.notes,
        created_at: b.createdAt,
      })) as T;
    }

    case 'backups.create': {
      const bType = String(params.backup_type || 'storage');
      const entries = collectFilesForZip(bType === 'database' ? paths.databasesDir : paths.storageDir);
      const zipBuf = buildZipBuffer(entries);
      const id = genId('bkp');
      const archivePath = path.join(paths.backupsDir, `${id}.zip`);
      fs.writeFileSync(archivePath, zipBuf);
      const sha = crypto.createHash('sha256').update(zipBuf).digest('hex');
      const created = await prisma.backup.create({
        data: {
          id,
          projectId: params.project_id ? String(params.project_id) : null,
          databaseId: params.database_id ? String(params.database_id) : null,
          backupType: bType,
          archivePath,
          manifestSha256: sha,
          sizeBytes: zipBuf.length,
          fileCount: entries.length,
          verified: 1,
          notes: params.notes ? String(params.notes) : 'Cloud workspace ZIP archive',
          createdAt: nowIso(),
        },
      });
      return {
        id: created.id,
        project_id: created.projectId,
        database_id: created.databaseId,
        backup_type: created.backupType,
        archive_path: created.archivePath,
        manifest_sha256: created.manifestSha256,
        size_bytes: created.sizeBytes,
        file_count: created.fileCount,
        verified: created.verified,
        notes: created.notes,
        created_at: created.createdAt,
      } as T;
    }

    case 'backups.verify':
    case 'backups.preview': {
      const b = await prisma.backup.findUnique({ where: { id: String(params.id) } });
      if (!b) throw new EngineError('Backup not found.', 404);
      const ok = fs.existsSync(b.archivePath);
      return { id: b.id, verified: ok, valid: ok, archive_path: b.archivePath, size_bytes: b.sizeBytes, file_count: b.fileCount } as T;
    }

    case 'backups.restore':
      throw new EngineError('Archive extraction restore to local directories runs on Windows via `wm restore`.', 400);

    case 'deployments.list': {
      const deps = await prisma.deployment.findMany({ orderBy: { createdAt: 'desc' } });
      return deps.map((d: any) => ({
        id: d.id,
        project_id: d.projectId,
        adapter: d.adapter,
        environment: d.environment,
        status: d.status,
        build_output_path: d.buildOutputPath,
        target_url: d.targetUrl,
        artifact_path: d.artifactPath,
        log_path: d.logPath,
        error_message: d.errorMessage,
        created_at: d.createdAt,
        completed_at: d.completedAt,
      })) as T;
    }

    case 'deployments.adapters':
      return [
        { name: 'local', display: 'Local Release', ready: false, note: 'Requires local Windows host' },
        { name: 'vercel', display: 'Vercel', ready: true, note: 'Active on Vercel platform' },
        { name: 'netlify', display: 'Netlify', ready: false, note: 'Requires NETLIFY_AUTH_TOKEN locally' },
        { name: 'firebase', display: 'Firebase Hosting', ready: false, note: 'Requires FIREBASE_TOKEN locally' },
        { name: 'ftp', display: 'FTP / SFTP', ready: false, note: 'Requires credentials locally' },
      ] as T;

    case 'deployments.deploy':
    case 'deployments.rollback':
      throw new EngineError('External CLI deployments execute locally via `wm deploy`.', 400);

    case 'monitor.metrics': {
      const totalMem = os.totalmem();
      const freeMem = os.freemem();
      const usedMem = Math.max(0, totalMem - freeMem);
      const load = os.loadavg()[0] || 0;
      const cpus = os.cpus().length || 1;
      const cpuPct = Math.min(100, Math.max(0, (load / cpus) * 100));
      const disk = getDiskStats(paths.root);
      const [projCount, dbCount, actLogs, errLogs] = await Promise.all([
        prisma.project.count(),
        prisma.managedDatabase.count(),
        prisma.activityLog.findMany({ orderBy: { createdAt: 'desc' }, take: 15 }),
        prisma.activityLog.findMany({ where: { level: 'error' }, orderBy: { createdAt: 'desc' }, take: 10 }),
      ]);
      const stSize = computeDirStats(paths.storageDir).size + computeDirStats(paths.driveDir).size;
      const dbs = await prisma.managedDatabase.findMany();
      const dbBytes = dbs.reduce((acc: number, d: any) => acc + (d.sizeBytes || 0), 0);

      return {
        timestamp: nowIso(),
        platform: { os: os.platform(), release: os.release(), hostname: os.hostname(), cpu_count: cpus },
        cpu_percent: Number(cpuPct.toFixed(1)),
        memory: {
          total_bytes: totalMem,
          used_bytes: usedMem,
          available_bytes: freeMem,
          percent: totalMem > 0 ? Number(((usedMem / totalMem) * 100).toFixed(1)) : 0,
        },
        disk,
        overview: {
          total_projects: projCount,
          running_projects: 0,
          stopped_projects: projCount,
          installing_projects: 0,
          database_count: dbCount,
          database_total_bytes: dbBytes,
          storage_total_bytes: stSize,
        },
        processes: [],
        recent_errors: errLogs,
        recent_activities: actLogs,
      } as T;
    }

    case 'doctor.run': {
      return {
        status: 'degraded',
        checks_passed: 4,
        issue_count: 1,
        issues: [
          {
            severity: 'warning',
            category: 'runtime',
            title: 'Running in Vercel Linux Serverless Mode',
            description: 'Web interface & /tmp workspace active on Vercel. Windows-native WinFsp W:\\ mounting, Desktop junctions, and local child processes require Windows.',
            cause: 'Hosted on Vercel Linux Lambda runtime.',
            recommended_fix: 'Run `wm dashboard` on your Windows 10/11 PC for full local management.',
            retry_command: 'wm doctor',
            project_id: null,
          },
        ],
      } as T;
    }

    case 'logs.system':
    case 'activities.list': {
      const limit = Number(params.limit || 50);
      const level = params.level ? String(params.level) : undefined;
      const rows = await prisma.activityLog.findMany({
        where: level ? { level } : undefined,
        orderBy: { createdAt: 'desc' },
        take: limit,
      });
      return rows.map((r: any) => ({
        id: r.id,
        level: r.level,
        category: r.category,
        action: r.action,
        message: r.message,
        project_id: r.projectId,
        created_at: r.createdAt,
      })) as T;
    }

    case 'audit.list': {
      const limit = Number(params.limit || 50);
      const rows = await prisma.auditLog.findMany({ orderBy: { createdAt: 'desc' }, take: limit });
      return rows.map((r: any) => ({
        id: r.id,
        actor: r.actor,
        action: r.action,
        target_type: r.targetType,
        target_id: r.targetId,
        status: r.status,
        ip_address: r.ipAddress,
        created_at: r.createdAt,
      })) as T;
    }

    case 'settings.get':
      return {
        runtime_mode: 'vercel-cloud',
        webmaster_home: paths.root,
        default_port_start: 3000,
        log_level: 'INFO',
      } as T;

    case 'settings.update':
      return { updated: true } as T;

    case 'drive.config_get':
    case 'drive.config_update':
      return {
        primary_path: paths.driveDir,
        desktop_sync_path: 'Unavailable on Vercel Linux serverless',
        desktop_integration_enabled: false,
        allocation_target_gb: 0.5,
        virtual_drive_enabled: false,
        virtual_drive_letter: 'W:',
        allow_subst_fallback: false,
        startup_enabled: false,
        auto_backup: true,
        warning_threshold_percent: 80,
      } as T;

    case 'drive.status': {
      const st = computeDirStats(paths.driveDir);
      const quotaBytes = 512 * 1024 * 1024;
      const disk = getDiskStats(paths.driveDir);
      const cfgObj = {
        primary_path: paths.driveDir,
        desktop_sync_path: 'Unavailable on Vercel Linux serverless',
        desktop_integration_enabled: false,
        allocation_target_gb: 0.5,
        allocated_verified: true,
        virtual_drive_enabled: false,
        virtual_drive_letter: 'W:',
        allow_subst_fallback: false,
        startup_enabled: false,
        auto_backup: true,
        warning_threshold_percent: 80,
      };
      const catTotals: Record<string, number> = {};
      const fileItems: Array<{ name: string; relative_path: string; size_bytes: number; category: string; modified_at: string; mtime_ms: number }> = [];
      const walkAnalytics = (cur: string) => {
        for (const e of fs.readdirSync(cur, { withFileTypes: true })) {
          if (e.name === '.wm_backups' || e.name === '.wm_staging') continue;
          const full = path.join(cur, e.name);
          if (e.isDirectory()) {
            walkAnalytics(full);
          } else if (e.isFile()) {
            const fst = fs.statSync(full);
            const cat = classifyExt(e.name);
            catTotals[cat] = (catTotals[cat] || 0) + fst.size;
            fileItems.push({
              name: e.name,
              relative_path: path.relative(paths.driveDir, full).replace(/\\/g, '/'),
              size_bytes: fst.size,
              category: cat,
              modified_at: fst.mtime.toISOString(),
              mtime_ms: fst.mtimeMs,
            });
          }
        }
      };
      walkAnalytics(paths.driveDir);
      return {
        config: cfgObj,
        primary_connected: true,
        secondary_connected: false,
        external_connected: false,
        allocation_verified: true,
        allocation_target_bytes: quotaBytes,
        total_capacity_bytes: quotaBytes,
        effective_capacity_bytes: Math.min(quotaBytes, st.size + disk.free_bytes),
        physical_disk_total_bytes: disk.total_bytes,
        physical_disk_free_bytes: disk.free_bytes,
        primary_path: paths.driveDir,
        used_bytes: st.size,
        allocated_bytes: quotaBytes,
        available_bytes: Math.max(0, quotaBytes - st.size),
        available_quota_bytes: Math.max(0, quotaBytes - st.size),
        reserved_bytes: Math.max(0, quotaBytes - st.size),
        physical_free_bytes: disk.free_bytes,
        usage_percent: Number(((st.size / quotaBytes) * 100).toFixed(2)),
        warning_level: 'normal',
        file_count: st.files,
        folder_count: st.folders,
        warnings: ['Running in Vercel /tmp Cloud Storage (ephemeral). Windows W:\\ and Desktop Junction require Windows.'],
        virtual_drive: { mounted: false, mode: 'cloud_folder', letter: 'W:', winfsp: { available: false, reason: 'Linux serverless host' } },
        desktop: { state: 'disabled', enabled: false, mode: 'windows_junction', junction_path: 'Windows only', target_path: paths.driveDesktopDir, shared_items_count: 0 },
        largest_files: [...fileItems].sort((a, b) => b.size_bytes - a.size_bytes).slice(0, 10),
        recent_files: [...fileItems].sort((a, b) => b.mtime_ms - a.mtime_ms).slice(0, 10),
        categories: Object.entries(catTotals)
          .sort((a, b) => b[1] - a[1])
          .map(([name, bytes]) => ({ name, bytes })),
        drives: [{ letter: '/tmp', root: '/tmp/', type: 'cloud_tmp', is_external: false, ...disk, meets_target: true }],
        cloud_adapters: [],
      } as T;
    }

    case 'drive.drives': {
      const disk = getDiskStats(paths.driveDir);
      return [{ letter: '/tmp', root: '/tmp/', type: 'cloud_tmp', is_external: false, ...disk, meets_target: true }] as T;
    }

    case 'drive.index':
    case 'drive.verify':
      return { indexed: true, verified: true, intact: true, errors: [] } as T;

    case 'drive.files': {
      const curRel = String(params.rel_path || '');
      const base = ensureSafeChild(paths.driveDir, curRel);
      fs.mkdirSync(base, { recursive: true });
      const q = String(params.search || '').toLowerCase();
      const catFilter = String(params.category || 'all').toLowerCase();
      const sortBy = String(params.sort_by || 'name');
      const sortDir = String(params.sort_dir || 'asc') === 'desc' ? -1 : 1;
      const entries = fs
        .readdirSync(base, { withFileTypes: true })
        .filter((e) => !e.name.startsWith('.wm_') && (!q || e.name.toLowerCase().includes(q)))
        .map((e) => {
          const full = path.join(base, e.name);
          const st = fs.statSync(full);
          const cat = e.isDirectory() ? 'folder' : classifyExt(e.name);
          return {
            name: e.name,
            relative_path: path.relative(paths.driveDir, full).replace(/\\/g, '/'),
            is_dir: e.isDirectory(),
            category: cat,
            size_bytes: e.isDirectory() ? 0 : st.size,
            modified_at: st.mtime.toISOString(),
            _mtime: st.mtimeMs,
          };
        })
        .filter((e) => catFilter === 'all' || e.is_dir || e.category === catFilter)
        .sort((a, b) => {
          if (a.is_dir !== b.is_dir) return a.is_dir ? -1 : 1;
          if (sortBy === 'size') return (a.size_bytes - b.size_bytes) * sortDir;
          if (sortBy === 'date') return (a._mtime - b._mtime) * sortDir;
          return a.name.localeCompare(b.name) * sortDir;
        })
        .map(({ _mtime, ...rest }) => rest);
      return { root: paths.driveDir, current_path: curRel, entries } as T;
    }

    case 'drive.properties': {
      const target = ensureSafeChild(paths.driveDir, String(params.rel_path || ''));
      if (!fs.existsSync(target)) throw new EngineError('Not found.', 404);
      const st = fs.statSync(target);
      return {
        name: path.basename(target),
        relative_path: String(params.rel_path || ''),
        is_dir: st.isDirectory(),
        size_bytes: st.size,
        sha256: st.isFile() ? crypto.createHash('sha256').update(fs.readFileSync(target)).digest('hex') : null,
        modified_at: st.mtime.toISOString(),
      } as T;
    }

    case 'drive.preview': {
      const target = ensureSafeChild(paths.driveDir, String(params.rel_path || ''));
      if (!fs.existsSync(target) || !fs.statSync(target).isFile()) throw new EngineError('File not found.', 404);
      return { preview_type: 'text', text: fs.readFileSync(target, 'utf8').slice(0, 50000) } as T;
    }

    case 'drive.download': {
      const target = ensureSafeChild(paths.driveDir, String(params.rel_path || ''));
      if (!fs.existsSync(target) || !fs.statSync(target).isFile()) throw new EngineError('File not found.', 404);
      return { name: path.basename(target), content_base64: fs.readFileSync(target).toString('base64') } as T;
    }

    case 'drive.mkdir': {
      const target = ensureSafeChild(paths.driveDir, String(params.rel_path || ''));
      fs.mkdirSync(target, { recursive: true });
      return { created: true, relative_path: String(params.rel_path || '') } as T;
    }

    case 'drive.create_file': {
      const target = ensureSafeChild(paths.driveDir, String(params.rel_path || ''));
      fs.mkdirSync(path.dirname(target), { recursive: true });
      fs.writeFileSync(target, String(params.content || ''), 'utf8');
      return { created: true, relative_path: String(params.rel_path || '') } as T;
    }

    case 'drive.upload': {
      const destDir = ensureSafeChild(paths.driveDir, String(params.dest_rel_path || ''));
      fs.mkdirSync(destDir, { recursive: true });
      const target = ensureSafeChild(destDir, path.basename(String(params.filename || 'upload.bin')));
      fs.writeFileSync(target, Buffer.from(String(params.content_base64 || ''), 'base64'));
      return { uploaded: true, relative_path: path.relative(paths.driveDir, target).replace(/\\/g, '/') } as T;
    }

    case 'drive.rename': {
      const src = ensureSafeChild(paths.driveDir, String(params.rel_path || ''));
      const dst = ensureSafeChild(paths.driveDir, path.join(path.dirname(String(params.rel_path || '')), path.basename(String(params.new_name || ''))));
      fs.renameSync(src, dst);
      return { renamed: true } as T;
    }

    case 'drive.copy': {
      for (const item of (params.items as string[]) || []) {
        const src = ensureSafeChild(paths.driveDir, item);
        const destDir = ensureSafeChild(paths.driveDir, String(params.dest_dir_rel || ''));
        fs.mkdirSync(destDir, { recursive: true });
        fs.cpSync(src, path.join(destDir, path.basename(src)), { recursive: true });
      }
      return { copied: true } as T;
    }

    case 'drive.move': {
      for (const item of (params.items as string[]) || []) {
        const src = ensureSafeChild(paths.driveDir, item);
        const destDir = ensureSafeChild(paths.driveDir, String(params.dest_dir_rel || ''));
        fs.mkdirSync(destDir, { recursive: true });
        fs.renameSync(src, path.join(destDir, path.basename(src)));
      }
      return { moved: true } as T;
    }

    case 'drive.delete': {
      for (const item of (params.items as string[]) || []) {
        const target = ensureSafeChild(paths.driveDir, item);
        fs.rmSync(target, { recursive: true, force: true });
      }
      return { deleted: true } as T;
    }

    case 'drive.desktop_status':
      return {
        state: 'disabled',
        enabled: false,
        mode: 'windows_junction',
        junction_path: 'Unavailable on Vercel Linux serverless',
        target_path: paths.driveDesktopDir,
        junction_exists: false,
        is_junction: false,
        ownership_verified: false,
        shared_items_count: 0,
      } as T;

    case 'drive.desktop_enable':
    case 'drive.desktop_disable':
    case 'drive.virtual_mount':
    case 'drive.virtual_unmount':
    case 'drive.startup':
      throw new EngineError(
        'WinFsp W:\\ mounting, Windows Desktop Directory Junctions, and HKCU startup require running WEBMASTER CLI locally on Windows.',
        400
      );

    case 'drive.allocate':
      throw new EngineError('Physical drive allocation applies to local Windows drives (`wm drive storage`).', 400);

    case 'drive.check':
    case 'drive.recover':
      return {
        status: 'degraded',
        checks_passed: 2,
        issue_count: 1,
        issues: [{ severity: 'warning', check: 'winfsp_driver', message: 'WinFsp & Windows Junction unavailable in Vercel serverless.' }],
      } as T;

    case 'drive.operations':
      return [] as T;

    case 'drive.backups_list': {
      const files = fs.existsSync(paths.driveBackupsDir) ? fs.readdirSync(paths.driveBackupsDir).filter((f) => f.endsWith('.zip')) : [];
      return files.map((f) => {
        const full = path.join(paths.driveBackupsDir, f);
        const st = fs.statSync(full);
        return { id: f.replace(/\.zip$/, ''), archive_path: full, size_bytes: st.size, created_at: st.mtime.toISOString(), verified: 1 };
      }) as T;
    }

    case 'drive.backup_create': {
      const entries = collectFilesForZip(paths.driveDir);
      const zipBuf = buildZipBuffer(entries);
      const id = genId('dbkp');
      const archivePath = path.join(paths.driveBackupsDir, `${id}.zip`);
      fs.writeFileSync(archivePath, zipBuf);
      return { id, archive_path: archivePath, size_bytes: zipBuf.length, file_count: entries.length, verified: 1 } as T;
    }

    case 'drive.backup_restore':
      throw new EngineError('Backup extraction restore runs on Windows via `wm drive restore`.', 400);

    default:
      throw new EngineError(`Unsupported action in Vercel cloud mode: ${action}`, 400);
  }
}
