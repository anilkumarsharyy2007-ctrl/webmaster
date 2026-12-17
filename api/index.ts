import type { IncomingMessage, ServerResponse } from 'node:http';
import app from '../backend/src/app';

export default function handler(req: IncomingMessage, res: ServerResponse) {
  const url = new URL(req.url || '/', 'http://localhost');
  const forwardedPath = url.searchParams.get('__wm_path');
  if (forwardedPath) {
    url.searchParams.delete('__wm_path');
    const qs = url.searchParams.toString();
    req.url = forwardedPath + (qs ? `?${qs}` : '');
  }
  return (app as unknown as (req: IncomingMessage, res: ServerResponse) => void)(req, res);
}
