import {
  BadRequestException, Body, ConflictException, Controller, Get, Headers, HttpCode, HttpException, Post,
  UnauthorizedException,
} from '@nestjs/common';
import { createHash, randomBytes } from 'crypto';
import { AuthUser } from './contracts';
import { DbService } from './db.service';
import { DUMMY_HASH, hashPassword, verifyPassword } from './password';

const SESSION_DAYS = Number(process.env.SESSION_DAYS ?? 7);
/** Failures before a 5-minute lock: low per email (guessing one account), higher per IP because users behind
 *  the same proxy or network share an IP and one person's typos must not lock everyone out. */
const MAX_FAILS = { e: 5, i: 30 } as const;
const max = (key: string) => MAX_FAILS[key[0] as 'e' | 'i'];
const LOCK_MS = 5 * 60_000;
const EMAIL = /^[^\s@]{1,64}@[^\s@]{1,190}\.[^\s@]{2,}$/;
/** Sign-ups per IP per hour (on top of the gateway's 30 POST/min). */
const MAX_SIGNUPS = 5;
const SIGNUP_WINDOW_MS = 60 * 60_000;

/** Password rules, shared wording with the sign-up form (frontend/components/AuthPanel.tsx). */
export function passwordProblem(password: string, email: string, name: string): string | null {
  if (password.length < 10) return 'Le mot de passe doit contenir au moins 10 caractères.';
  if (password.length > 128) return 'Le mot de passe doit contenir au plus 128 caractères.';
  if (!/[A-Za-zÀ-ÿ]/.test(password) || !/[0-9]/.test(password)) return 'Le mot de passe doit contenir des lettres et des chiffres.';
  const low = password.toLowerCase();
  const local = email.split('@')[0];
  if ((local.length >= 4 && low.includes(local)) || (name.length >= 4 && low.includes(name.toLowerCase()))) {
    return 'Le mot de passe ne doit pas contenir votre nom ou votre email.';
  }
  if (/^(.)\1+$/.test(password) || /^(?:0123456789|1234567890|azertyuiop|qwertyuiop|motdepasse|password)/i.test(password)) {
    return 'Ce mot de passe est trop facile à deviner.';
  }
  return null;
}

const sha256 = (s: string) => createHash('sha256').update(s).digest('hex');
const toUser = (r: { id: string; email: string; name: string; role: AuthUser['role'] }): AuthUser =>
  ({ id: r.id, email: r.email, name: r.name, role: r.role });

/**
 * Internal API, called only by the api-gateway (which owns the cookie):
 *   POST /auth/register {name, email, password, ip} -> {user, token, expiresAt}  (new "analyst" account)
 *   POST /auth/login    {email, password, ip}  -> {user, token, expiresAt}
 *   POST /auth/logout   header x-session-token -> 204
 *   GET  /auth/session  header x-session-token -> {user, expiresAt} or 401
 */
@Controller()
export class AuthController {
  /** Failed logins per email and per IP (see MAX_FAILS); in memory, reset when the service restarts. */
  private readonly fails = new Map<string, { n: number; until: number }>();
  /** Sign-ups per IP in the current window. */
  private readonly signups = new Map<string, { n: number; reset: number }>();

  constructor(private readonly db: DbService) {}

  @Get('health')
  health() {
    return { service: 'auth-service', status: this.db.ready ? 'ok' : 'degraded', db: this.db.ready };
  }

  private locked(keys: string[]) {
    const now = Date.now();
    return keys.some((k) => (this.fails.get(k)?.until ?? 0) > now);
  }

  private fail(keys: string[]) {
    const now = Date.now();
    for (const k of keys) {
      const f = this.fails.get(k);
      const n = f && f.until && f.until < now ? 1 : (f?.n ?? 0) + 1;
      this.fails.set(k, { n, until: n >= max(k) ? now + LOCK_MS : 0 });
    }
    if (this.fails.size > 10_000) this.fails.clear();
  }

  /** New session for a user: random token for the cookie, only its SHA-256 in the database. */
  private async openSession(userId: string, ip: string) {
    const token = randomBytes(32).toString('base64url');
    const expiresAt = new Date(Date.now() + SESSION_DAYS * 86_400_000);
    await this.db.pool.query('DELETE FROM sessions WHERE expires_at < now()');
    await this.db.pool.query('INSERT INTO sessions (token_hash, user_id, expires_at, ip) VALUES ($1, $2, $3, $4)',
      [sha256(token), userId, expiresAt, ip]);
    await this.db.pool.query('UPDATE users SET last_login_at = now() WHERE id = $1', [userId]);
    return { token, expiresAt: expiresAt.toISOString() };
  }

  /** Public sign-up: always role "analyst" (admins are only created from infra/.env). Signs the user in. */
  @Post('auth/register')
  @HttpCode(201)
  async register(@Body() body: { name?: unknown; email?: unknown; password?: unknown; ip?: unknown }) {
    const name = typeof body?.name === 'string' ? body.name.replace(/[\u0000-\u001f\u007f]/g, '').replace(/\s+/g, ' ').trim() : '';
    const email = typeof body?.email === 'string' ? body.email.trim().toLowerCase() : '';
    const password = typeof body?.password === 'string' ? body.password : '';
    const ip = typeof body?.ip === 'string' ? body.ip.slice(0, 64) : 'unknown';
    if (name.length < 2 || name.length > 80) throw new BadRequestException('Le nom doit contenir entre 2 et 80 caractères.');
    if (!EMAIL.test(email) || email.length > 254) throw new BadRequestException('Adresse email invalide.');
    const problem = passwordProblem(password, email, name);
    if (problem) throw new BadRequestException(problem);

    const now = Date.now();
    const s = this.signups.get(ip);
    if (s && s.reset > now && s.n >= MAX_SIGNUPS) throw new HttpException('Trop de créations de compte, réessayez plus tard.', 429);
    this.signups.set(ip, s && s.reset > now ? { n: s.n + 1, reset: s.reset } : { n: 1, reset: now + SIGNUP_WINDOW_MS });
    if (this.signups.size > 10_000) this.signups.clear();

    const r = await this.db.pool.query(
      `INSERT INTO users (email, name, password_hash, role) VALUES ($1, $2, $3, 'analyst')
       ON CONFLICT ((lower(email))) DO NOTHING RETURNING id, email, name, role`,
      [email, name, await hashPassword(password)],
    );
    if (!r.rows[0]) throw new ConflictException('Un compte existe déjà avec cet email : connectez-vous.');
    const session = await this.openSession(r.rows[0].id, ip);
    return { user: toUser(r.rows[0]), ...session };
  }

  @Post('auth/login')
  @HttpCode(200)
  async login(@Body() body: { email?: unknown; password?: unknown; ip?: unknown }) {
    const email = typeof body?.email === 'string' ? body.email.trim().toLowerCase() : '';
    const password = typeof body?.password === 'string' ? body.password : '';
    const ip = typeof body?.ip === 'string' ? body.ip.slice(0, 64) : 'unknown';
    if (!EMAIL.test(email) || !password || password.length > 256) throw new BadRequestException('email et mot de passe requis');
    const keys = [`e:${email}`, `i:${ip}`];
    if (this.locked(keys)) throw new HttpException('Trop de tentatives, réessayez dans 5 minutes.', 429);

    const r = await this.db.pool.query('SELECT id, email, name, role, password_hash FROM users WHERE lower(email) = $1', [email]);
    const row = r.rows[0];
    // Always run scrypt, even for an unknown email, so the response time does not reveal which accounts exist.
    const ok = await verifyPassword(password, row?.password_hash ?? (await DUMMY_HASH));
    if (!row || !ok) {
      this.fail(keys);
      throw new UnauthorizedException('Email ou mot de passe incorrect.');
    }
    keys.forEach((k) => this.fails.delete(k));

    return { user: toUser(row), ...(await this.openSession(row.id, ip)) };
  }

  @Get('auth/session')
  async session(@Headers('x-session-token') token?: string) {
    if (!token || token.length > 100) throw new UnauthorizedException('not signed in');
    const r = await this.db.pool.query(
      `SELECT u.id, u.email, u.name, u.role, s.expires_at FROM sessions s JOIN users u ON u.id = s.user_id
       WHERE s.token_hash = $1 AND s.expires_at > now()`,
      [sha256(token)],
    );
    if (!r.rows[0]) throw new UnauthorizedException('session expired');
    return { user: toUser(r.rows[0]), expiresAt: r.rows[0].expires_at };
  }

  @Post('auth/logout')
  @HttpCode(204)
  async logout(@Headers('x-session-token') token?: string) {
    if (token && token.length <= 100) await this.db.pool.query('DELETE FROM sessions WHERE token_hash = $1', [sha256(token)]);
  }
}
