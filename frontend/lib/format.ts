import type { Condition } from "./contracts";

const nf = new Intl.NumberFormat("fr-FR");
/** U+202F (narrow no-break space) collapses in the tight display font: use a regular no-break space. */
const nb = (x: string) => x.replace(/\u202f/g, "\u00a0");
export const fmt = (n: number | null | undefined, digits = 0) =>
  n == null || !Number.isFinite(n) ? "—" : nb(new Intl.NumberFormat("fr-FR", { maximumFractionDigits: digits }).format(n));
export const int = (n: number | null | undefined) => (n == null ? "—" : nb(nf.format(Math.round(n))));
export const m3 = (n: number | null | undefined) => (n == null ? "—" : `${int(n)} m³`);
export const km = (m: number | null | undefined) =>
  m == null ? "—" : m < 1000 ? `${Math.round(m)} m` : `${fmt(m / 1000, 1)} km`;
export const pct = (v: number | null | undefined) => (v == null ? "—" : `${Math.round(v * 100)} %`);

export const CONDITION_LABEL: Record<Condition, string> = {
  working: "Fonctionnel",
  degrading: "En dégradation",
  abandoned: "Abandonné",
  unknown: "Inconnu",
};

export const CONDITION_COLOR: Record<Condition, string> = {
  working: "#2f8f9d",
  degrading: "#b4532a",
  abandoned: "#8a3d1d",
  unknown: "#7a6c58",
};

export const WHY_FR: Record<string, string> = {
  "high water potential": "fort potentiel d'eau",
  "condition (cheap to save)": "état critique (peu coûteux à sauver)",
  "close to villages / farmland": "proche des villages et cultures",
  "near heritage sites": "proche de sites patrimoniaux",
  "easy access by road": "accès facile par la route",
};
export const whyFr = (why: string | null | undefined) =>
  (why ?? "").split(" + ").map((w) => WHY_FR[w] ?? w).join(" · ");

export const mapsLink = (lat: number, lon: number) =>
  `https://www.google.com/maps/@?api=1&map_action=map&center=${lat},${lon}&zoom=19&basemap=satellite`;
