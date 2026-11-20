import { Injectable, Logger, OnModuleDestroy, OnModuleInit } from '@nestjs/common';
import { createHash } from 'crypto';
import { existsSync, readFileSync } from 'fs';
import { Pool } from 'pg';

/** Numeric columns copied 1:1 from the pipeline's GeoJSON properties. */
export const NUMERIC_COLUMNS = [
  'rank', 'priority', 'confidence', 'lat', 'lon', 'volume_m3', 'recoverable_m3', 'catchment_m2',
  'catchment_eff_m2', 'rain_mm', 'slope_deg', 'ndvi_2018', 'ndvi_2026', 'vigour_2018', 'vigour_2026',
  'dist_village_m', 'dist_farmland_m', 'dist_dam_m', 'dist_heritage_m', 'dist_road_m', 'length_m',
] as const;

const SCHEMA = `
CREATE TABLE IF NOT EXISTS jessour (
  id               TEXT PRIMARY KEY,
  rank             INTEGER NOT NULL,
  priority         DOUBLE PRECISION NOT NULL,
  condition        TEXT NOT NULL,
  confidence       DOUBLE PRECISION NOT NULL,
  lat              DOUBLE PRECISION NOT NULL,
  lon              DOUBLE PRECISION NOT NULL,
  volume_m3        DOUBLE PRECISION, volume_lo DOUBLE PRECISION, volume_hi DOUBLE PRECISION,
  recoverable_m3   DOUBLE PRECISION,
  catchment_m2     DOUBLE PRECISION, catchment_eff_m2 DOUBLE PRECISION,
  rain_mm          DOUBLE PRECISION, slope_deg DOUBLE PRECISION,
  ndvi_2018        DOUBLE PRECISION, ndvi_2026 DOUBLE PRECISION,
  vigour_2018      DOUBLE PRECISION, vigour_2026 DOUBLE PRECISION,
  dist_village_m   DOUBLE PRECISION, dist_farmland_m DOUBLE PRECISION, dist_dam_m DOUBLE PRECISION,
  dist_heritage_m  DOUBLE PRECISION, dist_road_m DOUBLE PRECISION,
  length_m         DOUBLE PRECISION,
  why              TEXT,
  factors          JSONB,
  box_lonlat       JSONB,
  tile             TEXT,
  reports_count    INTEGER NOT NULL DEFAULT 0,
  last_report      JSONB,
  updated_at       TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS jessour_latlon_idx ON jessour (lat, lon);
CREATE INDEX IF NOT EXISTS jessour_priority_idx ON jessour (priority DESC);
CREATE INDEX IF NOT EXISTS jessour_conf_idx ON jessour (confidence);
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value JSONB NOT NULL);
-- client review of live detections (analysis flow): how many times this dike was confirmed / rejected
ALTER TABLE jessour ADD COLUMN IF NOT EXISTS client_approved INTEGER NOT NULL DEFAULT 0;
ALTER TABLE jessour ADD COLUMN IF NOT EXISTS client_rejected INTEGER NOT NULL DEFAULT 0;
`;

const INSERT_COLUMNS = [
  'id', 'condition', ...NUMERIC_COLUMNS, 'volume_lo', 'volume_hi', 'why', 'factors', 'box_lonlat', 'tile',
];

@Injectable()
export class DbService implements OnModuleInit, OnModuleDestroy {
  private readonly log = new Logger(DbService.name);
  readonly pool = new Pool({
    connectionString: process.env.DATABASE_URL ?? 'postgres://memoire:memoire@localhost:5432/memoire',
    max: 8,
    idleTimeoutMillis: 30_000,
  });
  ready = false;

  async onModuleInit() {
    // Postgres may still be starting: retry instead of crashing the container.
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

  async onModuleDestroy() {
    await this.pool.end();
  }

  /** Load the pipeline output. Re-loads only when the file content changed (hash in meta). */
  private async seed() {
    const path = process.env.GEOJSON_PATH ?? '/data/outputs/jessour_scored.geojson';
    if (!existsSync(path)) {
      this.log.warn(`no GeoJSON at ${path}: catalogue left as is`);
      return;
    }
    const raw = readFileSync(path);
    const hash = createHash('sha256').update(raw).digest('hex');
    const prev = await this.pool.query(`SELECT value FROM meta WHERE key = 'source_hash'`);
    if (prev.rows[0]?.value === hash) {
      this.log.log('catalogue already up to date');
      return;
    }
    // Python's json writes NaN for missing values (e.g. no NDVI at the zone edge): not valid JSON.
    const gj = JSON.parse(raw.toString('utf8').replace(/:\s*-?(NaN|Infinity)\b/g, ': null'));
    const feats: any[] = gj.features ?? [];
    const client = await this.pool.connect();
    try {
      await client.query('BEGIN');
      await client.query('TRUNCATE jessour');
      const batch = 400;
      for (let i = 0; i < feats.length; i += batch) {
        const values: unknown[] = [];
        const rows = feats.slice(i, i + batch).map((f) => {
          const p = f.properties;
          const row = [
            p.id, p.condition,
            ...NUMERIC_COLUMNS.map((c) => (p[c] ?? null)),
            p.volume_m3_range?.[0] ?? null, p.volume_m3_range?.[1] ?? null,
            p.why ?? null, JSON.stringify(p.factors ?? {}), JSON.stringify(p.box_lonlat ?? []), p.tile ?? null,
          ];
          const base = values.length;
          values.push(...row);
          return `(${row.map((_, j) => `$${base + j + 1}`).join(',')})`;
        });
        await client.query(`INSERT INTO jessour (${INSERT_COLUMNS.join(',')}) VALUES ${rows.join(',')}`, values);
      }
      await client.query(
        `INSERT INTO meta (key, value) VALUES ('source_hash', $1), ('pipeline', $2)
         ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value`,
        [JSON.stringify(hash), JSON.stringify(gj.metadata ?? {})],
      );
      await client.query('COMMIT');
      this.log.log(`catalogue loaded: ${feats.length} jessour from ${path}`);
    } catch (e) {
      await client.query('ROLLBACK');
      throw e;
    } finally {
      client.release();
    }
  }
}
