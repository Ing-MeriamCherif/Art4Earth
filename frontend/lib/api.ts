import type { Condition, JessrPoint } from "./contracts";

export type { Condition, JessrPoint };

export interface Stats {
  minConf: number;
  total: number;
  byCondition: Record<Condition, number>;
  recoverable_m3: number;
  recoverable_range_m3: [number, number];
  volume_m3: number;
}

export interface TopRow {
  position: number; id: string; lat: number; lon: number; condition: Condition; confidence: number;
  priority: number; rank: number; volume_m3: number; volume_lo: number; volume_hi: number;
  recoverable_m3: number; why: string; dist_village_m: number | null; dist_road_m: number | null; reports_count: number;
}

export interface JessrDetail extends TopRow {
  ndvi_2018: number | null; ndvi_2026: number | null; vigour_2018: number | null; vigour_2026: number | null;
  catchment_m2: number | null; catchment_eff_m2: number | null; rain_mm: number | null; slope_deg: number | null;
  dist_farmland_m: number | null; dist_dam_m: number | null; dist_heritage_m: number | null; length_m: number | null;
  factors: Record<string, number>; box_lonlat: [number, number][];
  last_report: { observedCondition: Condition; note: string; author: string; createdAt: string } | null;
}

export interface CircuitStop {
  id: string; lat: number; lon: number; order: number; leg_km: number; confidence: number; volume_m3: number;
  dist_heritage_m: number | null; why: string;
}
export interface Circuit { start: { name: string; lat: number; lon: number }; stops: CircuitStop[]; total_km: number }

/** Confidence modes, from the 5-fold cross-validated table (lenient "touches the dike" rule). */
export const MODES = [
  { key: "equilibre", label: "Équilibré", minConf: 0.08, hint: "≈ 61 % précision · 64 % rappel" },
  { key: "fiable", label: "Fiable", minConf: 0.13, hint: "≈ 75 % précision · 42 % rappel" },
  { key: "tres-fiable", label: "Très fiable", minConf: 0.2, hint: "≈ 89 % précision · 25 % rappel" },
] as const;
export type ModeKey = (typeof MODES)[number]["key"];

/**
 * Server-side fetch to the API gateway (inside Docker: http://api-gateway:4000).
 * Returns null when the backend is down, so pages render a graceful fallback.
 */
export async function serverGet<T>(path: string): Promise<T | null> {
  const base = process.env.GATEWAY_URL ?? "http://localhost:4000";
  try {
    const res = await fetch(`${base}/api${path}`, {
      cache: "no-store",
      signal: AbortSignal.timeout(6000),
      headers: { "x-internal-token": process.env.INTERNAL_TOKEN ?? "" }, // server-side only, never in the browser bundle
    });
    if (!res.ok) return null;
    return (await res.json()) as T;
  } catch {
    return null;
  }
}

/** Browser-side fetch through the same-origin proxy (app/api/[...path]/route.ts). */
export async function clientGet<T>(path: string): Promise<T> {
  const res = await fetch(`/api${path}`, { headers: { accept: "application/json" } });
  if (!res.ok) {
    const body = await res.json().catch(() => ({}));
    throw new Error(body?.message ?? `Erreur ${res.status}`);
  }
  return res.json() as Promise<T>;
}

export const cropUrl = (id: string) => `/api/crops/${id}`;
