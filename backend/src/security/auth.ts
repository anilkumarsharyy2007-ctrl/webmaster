import crypto from 'node:crypto';
import { getPrisma } from '../db';

export function hashPassword(password: string): string {
  const salt = crypto.randomBytes(16).toString('hex');
  const derived = crypto.scryptSync(password, salt, 64).toString('hex');
  return `scrypt$${salt}$${derived}`;
}

export function verifyPassword(password: string, storedHash: string): boolean {
  const parts = storedHash.split('$');
  if (parts.length !== 3 || parts[0] !== 'scrypt') {
    return false;
  }
  const [, salt, hexKey] = parts;
  const derived = crypto.scryptSync(password, salt, 64);
  const expected = Buffer.from(hexKey, 'hex');
  if (derived.length !== expected.length) {
    return false;
  }
  return crypto.timingSafeEqual(derived, expected);
}

export function sha256Hex(value: string): string {
  return crypto.createHash('sha256').update(value, 'utf8').digest('hex');
}

export function generateId(prefix: string): string {
  return `${prefix}_${crypto.randomBytes(6).toString('hex')}`;
}

export async function createUserSession(userId: string): Promise<{
  rawToken: string;
  csrfToken: string;
  expiresAt: string;
}> {
  const prisma = getPrisma();
  const rawToken = crypto.randomBytes(32).toString('hex');
  const csrfToken = crypto.randomBytes(24).toString('hex');
  const tokenHash = sha256Hex(rawToken);
  const now = new Date();
  const expires = new Date(now.getTime() + 24 * 60 * 60 * 1000).toISOString();

  await prisma.session.create({
    data: {
      id: generateId('ses'),
      userId,
      tokenHash,
      csrfToken,
      expiresAt: expires,
      createdAt: now.toISOString(),
    },
  });

  return { rawToken, csrfToken, expiresAt: expires };
}

export async function lookupSession(rawToken: string) {
  if (!rawToken) return null;
  const prisma = getPrisma();
  const tokenHash = sha256Hex(rawToken);
  const session = await prisma.session.findUnique({ where: { tokenHash } });
  if (!session) return null;
  if (new Date(session.expiresAt).getTime() <= Date.now()) {
    await prisma.session.delete({ where: { id: session.id } }).catch(() => {});
    return null;
  }
  const user = await prisma.user.findUnique({
    where: { id: session.userId },
    select: { id: true, username: true, role: true, createdAt: true, lastLoginAt: true },
  });
  if (!user) return null;
  return { session, user };
}

export async function revokeSession(rawToken: string): Promise<void> {
  if (!rawToken) return;
  const prisma = getPrisma();
  const tokenHash = sha256Hex(rawToken);
  await prisma.session.deleteMany({ where: { tokenHash } });
}

export async function recordBackendAudit(params: {
  actor: string;
  action: string;
  targetType: string;
  targetId?: string | null;
  status?: string;
  ipAddress?: string | null;
  details?: Record<string, unknown>;
}): Promise<void> {
  const prisma = getPrisma();
  await prisma.auditLog.create({
    data: {
      id: generateId('aud'),
      actor: params.actor,
      action: params.action,
      targetType: params.targetType,
      targetId: params.targetId ?? null,
      status: params.status || 'success',
      ipAddress: params.ipAddress ?? null,
      detailsJson: JSON.stringify(params.details || {}),
      createdAt: new Date().toISOString(),
    },
  });
}
