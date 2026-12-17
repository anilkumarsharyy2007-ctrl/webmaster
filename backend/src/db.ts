import fs from 'node:fs';
import path from 'node:path';
import { PrismaClient } from '@prisma/client';
import { getBackendConfig } from './config';

let prismaInstance: PrismaClient | null = null;
let currentDbUrl: string | null = null;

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
  }
  return prismaInstance;
}

export async function disconnectPrisma(): Promise<void> {
  if (prismaInstance) {
    await prismaInstance.$disconnect();
    prismaInstance = null;
    currentDbUrl = null;
  }
}
