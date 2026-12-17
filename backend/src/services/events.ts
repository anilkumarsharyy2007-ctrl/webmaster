import { EventEmitter } from 'node:events';
import type { Response } from 'express';
import type { WebSocket } from 'ws';

export interface LiveEvent {
  type: string;
  timestamp: string;
  payload: unknown;
}

class EventBroadcaster extends EventEmitter {
  private sseClients = new Set<Response>();
  private wsClients = new Set<WebSocket>();

  addSseClient(res: Response): void {
    this.sseClients.add(res);
    res.on('close', () => {
      this.sseClients.delete(res);
    });
  }

  addWsClient(ws: WebSocket): void {
    this.wsClients.add(ws);
    ws.on('close', () => {
      this.wsClients.delete(ws);
    });
  }

  publish(type: string, payload: unknown): void {
    const event: LiveEvent = {
      type,
      timestamp: new Date().toISOString(),
      payload,
    };
    const serialized = JSON.stringify(event);
    for (const res of this.sseClients) {
      res.write(`event: ${type}\ndata: ${serialized}\n\n`);
    }
    for (const ws of this.wsClients) {
      if (ws.readyState === 1) {
        ws.send(serialized);
      }
    }
  }
}

export const eventBus = new EventBroadcaster();
