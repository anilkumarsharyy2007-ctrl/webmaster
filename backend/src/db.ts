import fs from 'node:fs';
import path from 'node:path';
import { PrismaClient } from '@prisma/client';
import { getBackendConfig } from './config';

let prismaInstance: PrismaClient | null = null;
let currentDbUrl: string | null = null;
let schemaReadyDbUrl: string | null = null;

const SCHEMA_STATEMENTS = [
  `CREATE TABLE IF NOT EXISTS "projects" (
    "id" TEXT NOT NULL PRIMARY KEY,
    "name" TEXT NOT NULL,
    "path" TEXT NOT NULL,
    "framework" TEXT NOT NULL,
    "version" TEXT NOT NULL DEFAULT '1.0.0',
    "package_manager" TEXT,
    "install_status" TEXT NOT NULL DEFAULT 'pending',
    "running_status" TEXT NOT NULL DEFAULT 'stopped',
    "assigned_port" INTEGER,
    "frontend_entry" TEXT,
    "backend_entry" TEXT,
    "build_command" TEXT,
    "dev_command" TEXT,
    "prod_command" TEXT,
    "install_command" TEXT,
    "env_file" TEXT,
    "database_id" TEXT,
    "storage_path" TEXT,
    "storage_bytes" INTEGER NOT NULL DEFAULT 0,
    "last_backup_at" TEXT,
    "last_deployment_at" TEXT,
    "restart_policy" TEXT NOT NULL DEFAULT 'on-failure',
    "metadata_json" TEXT NOT NULL DEFAULT '{}',
    "created_at" TEXT NOT NULL,
    "updated_at" TEXT NOT NULL
  )`,
  `CREATE UNIQUE INDEX IF NOT EXISTS "projects_name_key" ON "projects"("name")`,
  `CREATE UNIQUE INDEX IF NOT EXISTS "projects_path_key" ON "projects"("path")`,
  `CREATE TABLE IF NOT EXISTS "managed_databases" (
    "id" TEXT NOT NULL PRIMARY KEY,
    "name" TEXT NOT NULL,
    "engine" TEXT NOT NULL DEFAULT 'sqlite',
    "file_path" TEXT,
    "connection_uri" TEXT,
    "project_id" TEXT,
    "size_bytes" INTEGER NOT NULL DEFAULT 0,
    "table_count" INTEGER NOT NULL DEFAULT 0,
    "status" TEXT NOT NULL DEFAULT 'healthy',
    "last_checked_at" TEXT,
    "created_at" TEXT NOT NULL,
    "updated_at" TEXT NOT NULL
  )`,
  `CREATE UNIQUE INDEX IF NOT EXISTS "managed_databases_name_key" ON "managed_databases"("name")`,
  `CREATE TABLE IF NOT EXISTS "processes" (
    "id" TEXT NOT NULL PRIMARY KEY,
    "project_id" TEXT NOT NULL,
    "pid" INTEGER,
    "port" INTEGER,
    "command" TEXT NOT NULL,
    "cwd" TEXT NOT NULL,
    "status" TEXT NOT NULL DEFAULT 'stopped',
    "restart_policy" TEXT NOT NULL DEFAULT 'on-failure',
    "restart_count" INTEGER NOT NULL DEFAULT 0,
    "stdout_log" TEXT,
    "stderr_log" TEXT,
    "started_at" TEXT,
    "stopped_at" TEXT,
    "exit_code" INTEGER
  )`,
  `CREATE UNIQUE INDEX IF NOT EXISTS "processes_project_id_key" ON "processes"("project_id")`,
  `CREATE TABLE IF NOT EXISTS "backups" (
    "id" TEXT NOT NULL PRIMARY KEY,
    "project_id" TEXT,
    "database_id" TEXT,
    "backup_type" TEXT NOT NULL,
    "archive_path" TEXT NOT NULL,
    "manifest_sha256" TEXT NOT NULL,
    "size_bytes" INTEGER NOT NULL DEFAULT 0,
    "file_count" INTEGER NOT NULL DEFAULT 0,
    "verified" INTEGER NOT NULL DEFAULT 0,
    "notes" TEXT,
    "created_at" TEXT NOT NULL
  )`,
  `CREATE TABLE IF NOT EXISTS "deployments" (
    "id" TEXT NOT NULL PRIMARY KEY,
    "project_id" TEXT NOT NULL,
    "adapter" TEXT NOT NULL,
    "environment" TEXT NOT NULL DEFAULT 'production',
    "status" TEXT NOT NULL,
    "build_output_path" TEXT,
    "target_url" TEXT,
    "artifact_path" TEXT,
    "log_path" TEXT,
    "error_message" TEXT,
    "created_at" TEXT NOT NULL,
    "completed_at" TEXT
  )`,
  `CREATE TABLE IF NOT EXISTS "activity_logs" (
    "id" TEXT NOT NULL PRIMARY KEY,
    "level" TEXT NOT NULL DEFAULT 'info',
    "category" TEXT NOT NULL,
    "action" TEXT NOT NULL,
    "message" TEXT NOT NULL,
    "project_id" TEXT,
    "details_json" TEXT NOT NULL DEFAULT '{}',
    "created_at" TEXT NOT NULL
  )`,
  `CREATE TABLE IF NOT EXISTS "audit_logs" (
    "id" TEXT NOT NULL PRIMARY KEY,
    "actor" TEXT NOT NULL DEFAULT 'cli',
    "action" TEXT NOT NULL,
    "target_type" TEXT NOT NULL,
    "target_id" TEXT,
    "status" TEXT NOT NULL DEFAULT 'success',
    "ip_address" TEXT,
    "details_json" TEXT NOT NULL DEFAULT '{}',
    "created_at" TEXT NOT NULL
  )`,
  `CREATE TABLE IF NOT EXISTS "users" (
    "id" TEXT NOT NULL PRIMARY KEY,
    "username" TEXT NOT NULL,
    "password_hash" TEXT NOT NULL,
    "role" TEXT NOT NULL DEFAULT 'admin',
    "created_at" TEXT NOT NULL,
    "last_login_at" TEXT
  )`,
  `CREATE UNIQUE INDEX IF NOT EXISTS "users_username_key" ON "users"("username")`,
  `CREATE TABLE IF NOT EXISTS "sessions" (
    "id" TEXT NOT NULL PRIMARY KEY,
    "user_id" TEXT NOT NULL,
    "token_hash" TEXT NOT NULL,
    "csrf_token" TEXT NOT NULL,
    "expires_at" TEXT NOT NULL,
    "created_at" TEXT NOT NULL
  )`,
  `CREATE UNIQUE INDEX IF NOT EXISTS "sessions_token_hash_key" ON "sessions"("token_hash")`,
  `CREATE TABLE IF NOT EXISTS "settings" (
    "key" TEXT NOT NULL PRIMARY KEY,
    "value_json" TEXT NOT NULL,
    "updated_at" TEXT NOT NULL
  )`,
];

export function getPrisma(): PrismaClient {
  const cfg = getBackendConfig();
  if (!prismaInstance || currentDbUrl !== cfg.databaseUrl) {
    fs.mkdirSync(path.dirname(cfg.databasePath), { recursive: true });
    process.env.DATABASE_URL = cfg.databaseUrl;
    if (prismaInstance) {
      void prismaInstance.$disconnect();
    }
    prismaInstance = new PrismaClient({
      datasources: {
        db: {
          url: cfg.databaseUrl,
        },
      },
    });
    currentDbUrl = cfg.databaseUrl;
    schemaReadyDbUrl = null;
  }
  return prismaInstance;
}

export async function ensureCloudSchema(prisma = getPrisma()): Promise<void> {
  const cfg = getBackendConfig();
  if (schemaReadyDbUrl === cfg.databaseUrl) {
    return;
  }
  for (const sql of SCHEMA_STATEMENTS) {
    await prisma.$executeRawUnsafe(sql);
  }
  schemaReadyDbUrl = cfg.databaseUrl;
}

export async function disconnectPrisma(): Promise<void> {
  if (prismaInstance) {
    await prismaInstance.$disconnect();
    prismaInstance = null;
    currentDbUrl = null;
    schemaReadyDbUrl = null;
  }
}
