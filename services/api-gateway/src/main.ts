import 'reflect-metadata';
import { Logger } from '@nestjs/common';
import { NestFactory } from '@nestjs/core';
import type { NextFunction, Request, Response } from 'express';
import { AppModule } from './app.module';
import { internalAuth } from './internal-auth';

/** Fixed-window rate limit per client IP for write endpoints (POST). */
function rateLimit(maxPerMinute: number) {
  const hits = new Map<string, { n: number; reset: number }>();
  return (req: Request, res: Response, next: NextFunction) => {
    if (req.method !== 'POST') return next();
    const key = (req.headers['x-forwarded-for'] as string)?.split(',')[0]?.trim() || req.ip || 'unknown';
    const now = Date.now();
    const h = hits.get(key);
    if (!h || h.reset < now) hits.set(key, { n: 1, reset: now + 60_000 });
    else if (++h.n > maxPerMinute) {
      res.setHeader('Retry-After', Math.ceil((h.reset - now) / 1000));
      return res.status(429).json({ statusCode: 429, message: 'Trop de requêtes, réessayez dans une minute.' });
    }
    if (hits.size > 10_000) hits.clear();
    next();
  };
}

async function bootstrap() {
  const app = await NestFactory.create(AppModule, { logger: ['log', 'warn', 'error'] });
  const log = new Logger('http');
  app.setGlobalPrefix('api');
  app.enableCors({
    origin: (process.env.CORS_ORIGINS ?? 'http://localhost:3000').split(','),
    methods: ['GET', 'POST'],
  });
  app.use((req: Request, res: Response, next: NextFunction) => {
    res.setHeader('X-Content-Type-Options', 'nosniff');
    res.setHeader('X-Frame-Options', 'DENY');
    res.setHeader('Referrer-Policy', 'strict-origin-when-cross-origin');
    const t0 = Date.now();
    res.on('finish', () => {
      if (!req.originalUrl.endsWith('/health')) log.log(`${req.method} ${req.originalUrl} ${res.statusCode} ${Date.now() - t0}ms`);
    });
    next();
  });
  app.use(rateLimit(Number(process.env.RATE_LIMIT_PER_MIN ?? 30)));
  app.use(internalAuth('api-gateway')); // only callers holding INTERNAL_TOKEN (gateway / frontend server)
  app.enableShutdownHooks();
  const port = Number(process.env.PORT ?? 4000);
  await app.listen(port, '0.0.0.0');
  new Logger('api-gateway').log(`listening on :${port}`);
}
bootstrap();
