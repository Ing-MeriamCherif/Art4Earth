import { Logger } from '@nestjs/common';
import { timingSafeEqual } from 'crypto';
import type { IncomingMessage, ServerResponse } from 'http';

/**
 * Service-to-service authentication: every request must carry the shared secret INTERNAL_TOKEN
 * (infra/.env, git-ignored) in the x-internal-token header. Only the health check is exempt, for Docker.
 * Fails closed: without INTERNAL_TOKEN configured, every request is refused.
 */
export function internalAuth(service: string) {
  const token = Buffer.from(process.env.INTERNAL_TOKEN ?? '');
  if (token.length < 32) new Logger(service).error('INTERNAL_TOKEN missing or shorter than 32 characters: every request will be refused');
  return (req: IncomingMessage, res: ServerResponse, next: () => void) => {
    if ((req.url ?? '').split('?')[0] === '/api/health') return next();
    const given = Buffer.from(String(req.headers['x-internal-token'] ?? ''));
    if (token.length >= 32 && given.length === token.length && timingSafeEqual(given, token)) return next();
    res.statusCode = 401;
    res.setHeader('content-type', 'application/json');
    res.end(JSON.stringify({ statusCode: 401, message: 'internal token required' }));
  };
}
