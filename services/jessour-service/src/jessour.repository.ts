import { Injectable } from '@nestjs/common';
import { Condition, JessrPoint } from './contracts';
import { DbService } from './db.service';

export interface ListQuery {
  minConf: number;
  conditions: Condition[] | null;
  bbox: [number, number, number, number] | null;
  limit: number;
}

// Beni Khedache centre: start of the tourist circuit.
const TOWN = { lat: 33.2526, lon: 10.1953 };

function haversineKm(a: { lat: number; lon: number }, b: { lat: number; lon: number }) {
  const R = 6371;
  const dLat = ((b.lat - a.lat) * Math.PI) / 180;
  const dLon = ((b.lon - a.lon) * Math.PI) / 180;
  const s = Math.sin(dLat / 2) ** 2 + Math.cos((a.lat * Math.PI) / 180) * Math.cos((b.lat * Math.PI) / 180) * Math.sin(dLon / 2) ** 2;
  return 2 * R * Math.asin(Math.sqrt(s));
}

@Injectable()
export class JessourRepository {
  constructor(private readonly db: DbService) {}

  private where(q: Pick<ListQuery, 'minConf' | 'conditions' | 'bbox'>) {
    const clauses = ['confidence >= $1'];
    const params: unknown[] = [q.minConf];
    if (q.conditions?.length) {
      params.push(q.conditions);
      clauses.push(`condition = ANY($${params.length})`);
    }
    if (q.bbox) {
      const [w, s, e, n] = q.bbox;
      params.push(w, e, s, n);
      const k = params.length;
      clauses.push(`lon BETWEEN $${k - 3} AND $${k - 2} AND lat BETWEEN $${k - 1} AND $${k}`);
    }
    return { sql: clauses.join(' AND '), params };
  }

  async list(q: ListQuery): Promise<JessrPoint[]> {
    const w = this.where(q);
    w.params.push(q.limit);
    const r = await this.db.pool.query(
      `SELECT id, lat, lon, condition, confidence, priority, rank, recoverable_m3
       FROM jessour WHERE ${w.sql} ORDER BY priority DESC LIMIT $${w.params.length}`,
      w.params,
    );
    return r.rows;
  }

  async get(id: string) {
    const r = await this.db.pool.query('SELECT * FROM jessour WHERE id = $1', [id]);
    return r.rows[0] ?? null;
  }

  async top(minConf: number, limit: number, conditions: Condition[] | null) {
    const w = this.where({ minConf, conditions, bbox: null });
    w.params.push(limit);
    const r = await this.db.pool.query(
      `SELECT id, lat, lon, condition, confidence, priority, rank, volume_m3, volume_lo, volume_hi,
              recoverable_m3, why, dist_village_m, dist_road_m, reports_count
       FROM jessour WHERE ${w.sql} ORDER BY priority DESC LIMIT $${w.params.length}`,
      w.params,
    );
    return r.rows.map((row, i) => ({ ...row, position: i + 1 }));
  }

  async stats(minConf: number) {
    const r = await this.db.pool.query(
      `SELECT condition, count(*)::int AS n, coalesce(sum(recoverable_m3), 0)::float AS recoverable,
              coalesce(sum(volume_m3), 0)::float AS volume,
              coalesce(sum(CASE WHEN recoverable_m3 > 0 THEN volume_lo END), 0)::float AS rec_lo,
              coalesce(sum(CASE WHEN recoverable_m3 > 0 THEN volume_hi END), 0)::float AS rec_hi
       FROM jessour WHERE confidence >= $1 GROUP BY condition`,
      [minConf],
    );
    const meta = await this.db.pool.query(`SELECT value FROM meta WHERE key = 'pipeline'`);
    const byCondition: Record<string, number> = { working: 0, degrading: 0, abandoned: 0, unknown: 0 };
    let total = 0, recoverable = 0, volume = 0, recLo = 0, recHi = 0;
    for (const row of r.rows) {
      byCondition[row.condition] = row.n;
      total += row.n; recoverable += row.recoverable; volume += row.volume; recLo += row.rec_lo; recHi += row.rec_hi;
    }
    const pipeline = meta.rows[0]?.value ?? {};
    return {
      minConf, total, byCondition,
      recoverable_m3: Math.round(recoverable), recoverable_range_m3: [Math.round(recLo), Math.round(recHi)],
      volume_m3: Math.round(volume),
      method: { score: pipeline.score ?? null, condition: pipeline.condition ?? null, model: pipeline.model ?? null },
    };
  }

  /**
   * Tourist circuit: remarkable *working* jessour (confident detection, near heritage sites,
   * reachable by road), at least 400 m apart, ordered as a walk from Beni Khedache.
   */
  async circuit(minConf: number, stops = 8) {
    const r = await this.db.pool.query(
      `SELECT id, lat, lon, condition, confidence, priority, why, dist_heritage_m, dist_road_m, volume_m3,
              (0.45 * least(confidence / 0.5, 1)
               + 0.30 * exp(-coalesce(dist_heritage_m, 5000) / 2000.0)
               + 0.25 * exp(-coalesce(dist_road_m, 2000) / 500.0)) AS remarkable
       FROM jessour WHERE condition = 'working' AND confidence >= $1
       ORDER BY remarkable DESC LIMIT 300`,
      [Math.max(minConf, 0.15)],
    );
    const chosen: any[] = [];
    for (const c of r.rows) {
      if (chosen.every((s) => haversineKm(s, c) >= 0.4)) chosen.push(c);
      if (chosen.length === stops) break;
    }
    // Nearest-neighbour ordering starting from the town.
    const route: any[] = [];
    let here: { lat: number; lon: number } = TOWN;
    const left = [...chosen];
    let km = 0;
    while (left.length) {
      left.sort((a, b) => haversineKm(here, a) - haversineKm(here, b));
      const next = left.shift()!;
      const leg = haversineKm(here, next);
      km += leg;
      route.push({ ...next, order: route.length + 1, leg_km: Math.round(leg * 100) / 100 });
      here = next;
    }
    return { start: { name: 'Beni Khedache', ...TOWN }, stops: route, total_km: Math.round(km * 10) / 10 };
  }

  async applyReport(jessrId: string, report: Record<string, unknown>) {
    await this.db.pool.query(
      `UPDATE jessour SET reports_count = reports_count + 1, last_report = $2, updated_at = now() WHERE id = $1`,
      [jessrId, JSON.stringify(report)],
    );
  }

  /**
   * A client approved or rejected a live detection: update the catalogued dike at that place (nearest within
   * 30 m). Matched by position, not by id: the signaux pipeline numbers its dikes differently.
   * Returns the catalogue id, or null for a dike the catalogue does not have.
   */
  async applyReview(lat: number, lon: number, decision: 'approve' | 'reject'): Promise<string | null> {
    const col = decision === 'approve' ? 'client_approved' : 'client_rejected';
    const kx = 111320 * Math.cos((lat * Math.PI) / 180);
    const r = await this.db.pool.query(
      `UPDATE jessour SET ${col} = ${col} + 1, updated_at = now()
       WHERE id = (SELECT id FROM jessour
                   WHERE lat BETWEEN $1 - 0.0005 AND $1 + 0.0005 AND lon BETWEEN $2 - 0.0006 AND $2 + 0.0006
                     AND ((lat - $1) * 111320) ^ 2 + ((lon - $2) * $3) ^ 2 <= 900
                   ORDER BY ((lat - $1) * 111320) ^ 2 + ((lon - $2) * $3) ^ 2 LIMIT 1)
       RETURNING id`,
      [lat, lon, kx],
    );
    return r.rows[0]?.id ?? null;
  }
}
