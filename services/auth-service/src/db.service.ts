import { Injectable, Logger, OnModuleDestroy, OnModuleInit } from '@nestjs/common';
import { Pool } from 'pg';
import { hashPassword } from './password';

const SCHEMA = `
CREATE TABLE IF NOT EXISTS users (
  id             UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  email          TEXT NOT NULL,
  name           TEXT NOT NULL,
  password_hash  TEXT NOT NULL,
  role           TEXT NOT NULL DEFAULT 'analyst' CHECK (role IN ('admin', 'analyst')),
  created_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
  last_login_at  TIMESTAMPTZ
);
CREATE UNIQUE INDEX IF NOT EXISTS users_email_idx ON users (lower(email));

-- Only the SHA-256 of a session token is stored: a database leak does not leak usable sessions.
CREATE TABLE IF NOT EXISTS sessions (
  token_hash  TEXT PRIMARY KEY,
  user_id     UUID NOT NULL REFERENCES users (id) ON DELETE CASCADE,
  created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
  expires_at  TIMESTAMPTZ NOT NULL,
  ip          TEXT
);
CREATE INDEX IF NOT EXISTS sessions_user_idx ON sessions (user_id);
CREATE INDEX IF NOT EXISTS sessions_expiry_idx ON sessions (expires_at);
`;

@Injectable()
export class DbService implements OnModuleInit, OnModuleDestroy {
  private readonly log = new Logger(DbService.name);
  readonly pool = new Pool({
    connectionString: process.env.DATABASE_URL ?? 'postgres://memoire:memoire@localhost:5432/memoire',
    max: 5,
    idleTimeoutMillis: 30_000,
  });
  ready = false;

  async onModuleInit() {
    for (let attempt = 1; ; attempt++) {
      try {
        await this.pool.query(SCHEMA);
        break;
      } catch (e) {
        if (attempt >= 30) throw e;
        this.log.warn(`database not ready (${(e as Error).message}), retry ${attempt}/30`);
        await new Promise((r) => setTimeout(r, 2000));
      }
    }
    await this.seed();
    this.ready = true;
  }

  /**
   * First account, from AUTH_SEED_EMAIL / AUTH_SEED_PASSWORD / AUTH_SEED_NAME (infra/.env, git-ignored).
   * Created once: an existing account is never overwritten, so a password changed later is kept.
   */
  private async seed() {
    const email = process.env.AUTH_SEED_EMAIL?.trim().toLowerCase();
    const password = process.env.AUTH_SEED_PASSWORD;
    if (!email || !password) {
      this.log.warn('no AUTH_SEED_EMAIL / AUTH_SEED_PASSWORD: no account created');
      return;
    }
    if (password.length < 12) {
      this.log.warn('AUTH_SEED_PASSWORD shorter than 12 characters: seed account not created');
      return;
    }
    const r = await this.pool.query(
      `INSERT INTO users (email, name, password_hash, role) VALUES ($1, $2, $3, 'admin')
       ON CONFLICT ((lower(email))) DO NOTHING RETURNING id`,
      [email, process.env.AUTH_SEED_NAME?.trim() || 'Administrateur', await hashPassword(password)],
    );
    this.log.log(r.rowCount ? `seed account created: ${email}` : `seed account already exists: ${email}`);
  }

  async onModuleDestroy() {
    await this.pool.end();
  }
}
