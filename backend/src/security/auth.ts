import crypto from 'node:crypto';
import { ensureCloudSchema, getPrisma } from '../db';

function getCloudSigningKey(): string {
  return (
    process.env.WEBMASTER_SESSION_SECRET ||
    crypto
      .createHash('sha256')
      .update(`webmaster-vercel-${process.env.VERCEL_PROJECT_ID || process.env.VERCEL_URL || 'local'}`)
      .digest('hex')
  );
}

function signCloudSessionPayload(payload: {
  id: string;
  userId: string;
  username: string;
  role: string;
  csrfToken: string;
  expiresAt: string;
}): string {
  const encoded = Buffer.from(JSON.stringify(payload), 'utf8').toString('base64url');
  const sig = crypto.createHmac('sha256', getCloudSigningKey()).update(encoded).digest('base64url');
  return `wm2.${encoded}.${sig}`;
}

function verifyCloudSessionToken(rawToken: string) {
  if (!rawToken.startsWith('wm2.')) return null;
  const parts = rawToken.split('.');
  if (parts.length !== 3) return null;
  const [, encoded, sig] = parts;
  const expected = crypto.createHmac('sha256', getCloudSigningKey()).update(encoded).digest('base64url');
  const sigBuf = Buffer.from(sig);
  const expBuf = Buffer.from(expected);
  if (sigBuf.length !== expBuf.length || !crypto.timingSafeEqual(sigBuf, expBuf)) {
    return null;
  }
  try {
    const data = JSON.parse(Buffer.from(encoded, 'base64url').toString('utf8')) as {
      id: string;
      userId: string;
      username: string;
      role: string;
      csrfToken: string;
      expiresAt: string;
    };
    if (!data.expiresAt || new Date(data.expiresAt).getTime() <= Date.now()) {
      return null;
    }
    return data;
  } catch {
    return null;
  }
}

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
  const sessionId = generateId('ses');
  const csrfToken = crypto.randomBytes(24).toString('hex');
  const now = new Date();
  const expires = new Date(now.getTime() + 24 * 60 * 60 * 1000).toISOString();

  let rawToken = crypto.randomBytes(32).toString('hex');
  if (process.env.VERCEL) {
    const user = await prisma.user.findUnique({
      where: { id: userId },
      select: { username: true, role: true },
    });
    if (user) {
      rawToken = signCloudSessionPayload({
        id: sessionId,
        userId,
        username: user.username,
        role: user.role,
        csrfToken,
        expiresAt: expires,
      });
    }
  }

  const tokenHash = sha256Hex(rawToken);
  await prisma.session.create({
    data: {
      id: sessionId,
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
  if (process.env.VERCEL) {
    await ensureCloudSchema(prisma);
  }
  const tokenHash = sha256Hex(rawToken);
  const session = await prisma.session.findUnique({ where: { tokenHash } });
  if (session) {
    if (new Date(session.expiresAt).getTime() <= Date.now()) {
      await prisma.session.delete({ where: { id: session.id } }).catch(() => {});
      return null;
    }
    const user = await prisma.user.findUnique({
      where: { id: session.userId },
      select: { id: true, username: true, role: true, createdAt: true, lastLoginAt: true },
    });
    if (user) {
      return { session, user };
    }
  }

  if (process.env.VERCEL) {
    const verified = verifyCloudSessionToken(rawToken);
    if (verified) {
      return {
        session: {
          id: verified.id,
          userId: verified.userId,
          tokenHash,
          csrfToken: verified.csrfToken,
          expiresAt: verified.expiresAt,
          createdAt: new Date().toISOString(),
        },
        user: {
          id: verified.userId,
          username: verified.username,
          role: verified.role,
          createdAt: new Date().toISOString(),
          lastLoginAt: new Date().toISOString(),
        },
      };
    }
  }

  return null;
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
  if (process.env.VERCEL) {
    await ensureCloudSchema(prisma);
  }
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
