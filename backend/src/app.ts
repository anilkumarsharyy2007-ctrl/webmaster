import fs from 'node:fs';
import path from 'node:path';
import cookieParser from 'cookie-parser';
import express, { type Express } from 'express';
import { getBackendConfig } from './config';
import { createApiRouter } from './routes/api';
import { securityHeaders } from './security/middleware';

export function createApp(): Express {
  const app = express();
  const cfg = getBackendConfig();

  app.disable('x-powered-by');
  app.use(securityHeaders);
  app.use(cookieParser());
  app.use(express.json({ limit: '60mb' }));

  app.use('/api', createApiRouter());

  // Serve built React dashboard when available
  if (fs.existsSync(cfg.frontendDistDir)) {
    app.use(express.static(cfg.frontendDistDir));
    app.get('*', (req, res, next) => {
      if (req.path.startsWith('/api')) {
        next();
        return;
      }
      res.sendFile(path.join(cfg.frontendDistDir, 'index.html'));
    });
  }

  return app;
}

const defaultApp = createApp();
export default defaultApp;
