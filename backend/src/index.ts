import http from 'node:http';
import { WebSocketServer } from 'ws';
import { createApp } from './app';
import { getBackendConfig } from './config';
import { lookupSession } from './security/auth';
import { callEngine } from './services/engine';
import { eventBus } from './services/events';

const cfg = getBackendConfig();
const app = createApp();
const server = http.createServer(app);

// Authenticated WebSocket endpoint for live progress and monitoring events
const wss = new WebSocketServer({ server, path: '/ws' });
wss.on('connection', async (ws, req) => {
  try {
    const cookieHeader = req.headers.cookie || '';
    const match = cookieHeader.match(/(?:^|;\s*)wm_session=([^;]+)/);
    const token = match ? decodeURIComponent(match[1]) : '';
    const found = await lookupSession(token);
    if (!found) {
      ws.close(4401, 'Unauthorized');
      return;
    }
    eventBus.addWsClient(ws);
    ws.send(JSON.stringify({ type: 'connected', payload: { user: found.user.username } }));
  } catch {
    ws.close(4500, 'Internal error');
  }
});

server.listen(cfg.port, cfg.host, () => {
  console.log(`WEBMASTER Backend listening on http://${cfg.host}:${cfg.port}`);
  // Recover configured virtual drive mount and Desktop junction state on backend startup
  void callEngine('drive.recover').catch(() => {});
});
