import { HttpException, Injectable, Logger, ServiceUnavailableException } from '@nestjs/common';
import type { Response } from 'express';

export const SERVICES = {
  jessour: process.env.JESSOUR_URL ?? 'http://localhost:4001',
  reports: process.env.REPORTS_URL ?? 'http://localhost:4002',
  vision: process.env.VISION_URL ?? 'http://localhost:8000',
  signaux: process.env.SIGNAUX_URL ?? 'http://localhost:8001',
  auth: process.env.AUTH_URL ?? 'http://localhost:4003',
} as const;
export type ServiceName = keyof typeof SERVICES;

/** Proves to the internal services that the call comes from the gateway (see internal-auth.ts). */
const INTERNAL = { 'x-internal-token': process.env.INTERNAL_TOKEN ?? '' };

/** Thin HTTP client to the internal services, with timeouts and clean error mapping. */
@Injectable()
export class Upstream {
  private readonly log = new Logger(Upstream.name);

  private url(service: ServiceName, path: string, query?: Record<string, unknown>) {
    const u = new URL(path, SERVICES[service]);
    for (const [k, v] of Object.entries(query ?? {})) if (v !== undefined && v !== '') u.searchParams.set(k, String(v));
    return u;
  }

  async json<T = unknown>(service: ServiceName, path: string, init?: { query?: Record<string, unknown>; method?: string; body?: unknown; headers?: Record<string, string>; timeoutMs?: number }): Promise<T> {
    let res: globalThis.Response;
    try {
      res = await fetch(this.url(service, path, init?.query), {
        method: init?.method ?? 'GET',
        headers: { ...INTERNAL, ...(init?.body ? { 'content-type': 'application/json' } : {}), ...init?.headers },
        body: init?.body ? JSON.stringify(init.body) : undefined,
        signal: AbortSignal.timeout(init?.timeoutMs ?? 8000),
      });
    } catch (e) {
      this.log.warn(`${service} unreachable: ${(e as Error).message}`);
      throw new ServiceUnavailableException(`${service} service unavailable`);
    }
    const text = await res.text();
    const data = text ? JSON.parse(text) : null;
    if (!res.ok) throw new HttpException(data ?? { message: res.statusText }, res.status);
    return data as T;
  }

  /** Stream a binary resource (crop, art layer) with caching headers. */
  async pipe(service: ServiceName, path: string, out: Response) {
    let res: globalThis.Response;
    try {
      res = await fetch(this.url(service, path), { headers: INTERNAL, signal: AbortSignal.timeout(8000) });
    } catch {
      throw new ServiceUnavailableException(`${service} service unavailable`);
    }
    if (!res.ok) throw new HttpException({ message: 'not found' }, res.status);
    out.setHeader('content-type', res.headers.get('content-type') ?? 'application/octet-stream');
    out.setHeader('cache-control', 'public, max-age=86400, immutable');
    out.send(Buffer.from(await res.arrayBuffer()));
  }

  async health(service: ServiceName): Promise<{ service: ServiceName; up: boolean; [k: string]: unknown }> {
    try {
      const res = await fetch(this.url(service, '/health'), { signal: AbortSignal.timeout(2000) });
      const body = (await res.json()) as Record<string, unknown>;
      return { ...body, service, up: res.ok };
    } catch {
      return { service, up: false };
    }
  }
}
