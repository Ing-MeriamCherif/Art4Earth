import { Body, Controller, Get, HttpCode, Post, Req, Res } from '@nestjs/common';
import type { Request, Response } from 'express';
import { AuthUser } from './contracts';
import { clearSessionCookie, COOKIE, readCookie, Sessions, setSessionCookie } from './session';
import { Upstream } from './upstream';

/**
 *   POST /api/auth/register {name, email, password}  creates an account, signs it in (cookie)
 *   POST /api/auth/login   {email, password}  sets the httpOnly session cookie, returns the user
 *   POST /api/auth/logout                     deletes the session, clears the cookie
 *   GET  /api/auth/me                         {user} or {user: null} when signed out (200: not an error)
 * The token never reaches page scripts: only the cookie carries it.
 */
@Controller('auth')
export class AuthController {
  constructor(private readonly up: Upstream, private readonly sessions: Sessions) {}

  /** Sign-up: creates an "analyst" account in auth-service (PostgreSQL) and signs the new user in. */
  @Post('register')
  @HttpCode(201)
  async register(@Body() body: { name?: unknown; email?: unknown; password?: unknown }, @Req() req: Request, @Res({ passthrough: true }) res: Response) {
    const ip = (req.headers['x-forwarded-for'] as string)?.split(',')[0]?.trim() || req.ip || 'unknown';
    const r = await this.up.json<{ user: AuthUser; token: string; expiresAt: string }>('auth', '/auth/register', {
      method: 'POST', body: { name: body?.name, email: body?.email, password: body?.password, ip },
    });
    setSessionCookie(res, r.token, r.expiresAt);
    return { user: r.user, expiresAt: r.expiresAt };
  }

  @Post('login')
  @HttpCode(200)
  async login(@Body() body: { email?: unknown; password?: unknown }, @Req() req: Request, @Res({ passthrough: true }) res: Response) {
    const ip = (req.headers['x-forwarded-for'] as string)?.split(',')[0]?.trim() || req.ip || 'unknown';
    const r = await this.up.json<{ user: AuthUser; token: string; expiresAt: string }>('auth', '/auth/login', {
      method: 'POST', body: { email: body?.email, password: body?.password, ip },
    });
    setSessionCookie(res, r.token, r.expiresAt);
    return { user: r.user, expiresAt: r.expiresAt };
  }

  @Post('logout')
  @HttpCode(204)
  async logout(@Req() req: Request, @Res({ passthrough: true }) res: Response) {
    const token = readCookie(req, COOKIE);
    if (token) await this.up.json('auth', '/auth/logout', { method: 'POST', headers: { 'x-session-token': token } }).catch(() => undefined);
    clearSessionCookie(res);
  }

  @Get('me')
  async me(@Req() req: Request, @Res({ passthrough: true }) res: Response) {
    res.setHeader('cache-control', 'no-store');
    return { user: await this.sessions.user(req) };
  }
}
