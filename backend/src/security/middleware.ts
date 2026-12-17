import crypto from 'node:crypto';
import type { NextFunction, Request, Response } from 'express';
import { lookupSession } from './auth';

export interface AuthenticatedRequest extends Request {
  auth?: {
    user: {
      id: string;
      username: string;
      role: string;
    };
    session: {
      id: string;
      csrfToken: string;
      expiresAt: string;
    };
  };
}

export function securityHeaders(_req: Request, res: Response, next: NextFunction): void {
  res.setHeader('X-Content-Type-Options', 'nosniff');
  res.setHeader('X-Frame-Options', 'DENY');
  res.setHeader('Referrer-Policy', 'no-referrer');
  res.setHeader('X-XSS-Protection', '0');
  res.setHeader(
    'Content-Security-Policy',
    "default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; connect-src 'self' ws://127.0.0.1:* ws://localhost:*"
  );
  next();
}

export function createRateLimiter(options: { windowMs: number; max: number }) {
  const hits = new Map<string, number[]>();

  return (req: Request, res: Response, next: NextFunction): void => {
    const key = req.ip || '127.0.0.1';
    const now = Date.now();
    const cutoff = now - options.windowMs;
    const recent = (hits.get(key) || []).filter((ts) => ts > cutoff);
    recent.push(now);
    hits.set(key, recent);

    if (recent.length > options.max) {
      res.status(429).json({
        ok: false,
        error: 'Rate limit exceeded. Please wait before retrying.',
      });
      return;
    }
    next();
  };
}

export function extractSessionToken(req: Request): string {
  const cookieToken = req.cookies?.wm_session;
  if (typeof cookieToken === 'string' && cookieToken.length > 0) {
    return cookieToken;
  }
  const authHeader = req.headers.authorization;
  if (typeof authHeader === 'string' && authHeader.startsWith('Bearer ')) {
    return authHeader.slice(7).trim();
  }
  return '';
}

export async function requireAuth(
  req: AuthenticatedRequest,
  res: Response,
  next: NextFunction
): Promise<void> {
  const rawToken = extractSessionToken(req);
  const found = await lookupSession(rawToken);
  if (!found) {
    res.status(401).json({ ok: false, error: 'Authentication required.' });
    return;
  }
  req.auth = {
    user: found.user,
    session: {
      id: found.session.id,
      csrfToken: found.session.csrfToken,
      expiresAt: found.session.expiresAt,
    },
  };
  next();
}

export function requireCsrf(
  req: AuthenticatedRequest,
  res: Response,
  next: NextFunction
): void {
  const method = req.method.toUpperCase();
  if (method === 'GET' || method === 'HEAD' || method === 'OPTIONS') {
    next();
    return;
  }
  const sessionCsrf = req.auth?.session.csrfToken;
  const headerCsrf = req.headers['x-csrf-token'];
  if (!sessionCsrf || typeof headerCsrf !== 'string') {
    res.status(403).json({ ok: false, error: 'Missing CSRF token.' });
    return;
  }
  const a = Buffer.from(sessionCsrf, 'utf8');
  const b = Buffer.from(headerCsrf, 'utf8');
  if (a.length !== b.length || !crypto.timingSafeEqual(a, b)) {
    res.status(403).json({ ok: false, error: 'Invalid CSRF token.' });
    return;
  }
  next();
}

export function redactText(text: string): string {
  return text.replace(
    /(password|passwd|secret|token|api[_-]?key|bearer)\s*([=:])\s*([^\s'"]+)/gi,
    '$1$2***REDACTED***'
  );
}
