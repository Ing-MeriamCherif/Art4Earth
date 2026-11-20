import { HttpException, Injectable, UnauthorizedException } from '@nestjs/common';
import type { Request, Response } from 'express';
import { AuthUser } from './contracts';
import { Upstream } from './upstream';

export const COOKIE = 'memoire_session';
const SECURE = (process.env.COOKIE_SECURE ?? 'false') === 'true';

/** Reads one cookie from the raw header (no cookie-parser dependency). */
export function readCookie(req: Request, name: string): string | undefined {
  for (const part of (req.headers.cookie ?? '').split(';')) {
    const i = part.indexOf('=');
    if (i > 0 && part.slice(0, i).trim() === name) {
      try {
        return decodeURIComponent(part.slice(i + 1).trim());
      } catch {
        return undefined; // malformed cookie: treat as signed out
      }
    }
  }
  return undefined;
}

/**
 * Session cookie: httpOnly (page scripts cannot read it), SameSite=Lax (not sent on cross-site POSTs),
 * Secure when COOKIE_SECURE=true (set it behind HTTPS).
 */
export function setSessionCookie(res: Response, token: string, expiresAt: string) {
  res.cookie(COOKIE, token, { httpOnly: true, sameSite: 'lax', secure: SECURE, path: '/', expires: new Date(expiresAt) });
}

export function clearSessionCookie(res: Response) {
  res.clearCookie(COOKIE, { httpOnly: true, sameSite: 'lax', secure: SECURE, path: '/' });
}

/** Resolves the signed-in user through auth-service. */
@Injectable()
export class Sessions {
  constructor(private readonly up: Upstream) {}

  async user(req: Request): Promise<AuthUser | null> {
    const token = readCookie(req, COOKIE);
    if (!token) return null;
    try {
      const s = await this.up.json<{ user: AuthUser }>('auth', '/auth/session', { headers: { 'x-session-token': token } });
      return s.user;
    } catch (e) {
      if (e instanceof HttpException && e.getStatus() === 401) return null;
      throw e; // auth-service down: 503, not a silent "signed out"
    }
  }

  async require(req: Request): Promise<AuthUser> {
    const u = await this.user(req);
    if (!u) throw new UnauthorizedException('Connectez-vous pour continuer.');
    return u;
  }
}
