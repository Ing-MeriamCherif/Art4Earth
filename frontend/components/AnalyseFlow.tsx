"use client";

import "leaflet/dist/leaflet.css";
import type * as Leaflet from "leaflet";
import { useCallback, useEffect, useRef, useState } from "react";
import Link from "next/link";
import { MODES } from "@/lib/api";
import { refreshUser, useUser } from "@/lib/auth";
import type { Action, AnalysisStatus, BudgetPlan, DikeSignals, Detection, ReviewDecision, Signal, Zone, ZoneSignals } from "@/lib/contracts";
import { CONDITION_COLOR, CONDITION_LABEL, fmt, int } from "@/lib/format";
import { loadLeaflet, satellite, ZONE_CENTER } from "./leaflet";

/**
 * Live analysis supervised by signaux-service (README.md, "Live analysis"):
 *   1. pick a zone (map click or typed coordinates) + optional budget in TND  2. read the supervisor's signals
 *   3. YOLO runs on the zone's satellite image  4. approve / reject each detected dike
 */

type Analysis = {
  id: string; status: AnalysisStatus; zone: Zone; conf: number; zoneSignals?: ZoneSignals; createdAt?: string;
  detections?: Detection[]; dikes?: DikeSignals[]; summary?: { total: number; matched: number; estimated: number; worthRestoring: number };
  inferenceMs?: number; model?: string; imagery?: string; error?: string; review?: { index: number; decision: ReviewDecision }[];
  createdBy?: { name: string }; decidedBy?: { name: string }; reviewedBy?: { name: string };
  budgetTnd?: number | null; budget?: BudgetPlan | null;
};

/** "33,2526" or "33.2526" -> 33.2526 (French keyboards type a comma). */
const num = (t: string) => (t.trim() === "" ? NaN : Number(t.trim().replace(",", ".")));
/**
 * Dinars, Tunisian notation: the comma is the decimal mark (millimes), thousands are separated by spaces or dots.
 * "5 000", "5.000", "5000 TND" -> 5000 · "5,000 DT" -> 5 (5 dinars, 000 millimes) · "5000,5" -> 5000.5 · else NaN.
 * The help text under the field shows the amount as understood, so an ambiguous entry is visible before sending.
 */
const dinars = (t: string) => {
  const v = t.replace(/tnd|dt/gi, "").replace(/[\s\u00a0\u202f]/g, "");
  if (/^\d{1,3}(\.\d{3})+$/.test(v)) return Number(v.replace(/\./g, "")); // dots as thousands separators
  if (/^\d+([.,]\d{1,3})?$/.test(v)) return Number(v.replace(",", "."));      // optional millimes
  return NaN;
};
const fmtTnd = (n: number) => `${int(n)} TND`;

/** Coverage of the signaux data (signaux/config.yaml bbox). */
const COVERED: [[number, number], [number, number]] = [[33.2, 10.14], [33.29, 10.25]];

const VERDICT = {
  go: { label: "Feu vert", cls: "bg-leaf text-white" },
  caution: { label: "Prudence", cls: "bg-ochre text-ink" },
  no_go: { label: "Refusé par le superviseur", cls: "bg-terracotta text-white" },
} as const;
const DOT: Record<Signal["status"], string> = { good: "bg-leaf", warn: "bg-ochre", bad: "bg-terracotta", info: "bg-azure" };
const ACTION_LABEL: Record<Action, string> = {
  repair_now: "Réparer maintenant", restore: "Restaurer", maintain: "Entretenir", rebuild: "Reconstruire",
  alternative: "Citerne plutôt", field_check: "Vérifier sur place",
};
const STATUS_LABEL: Record<AnalysisStatus, string> = {
  awaiting_approval: "en attente", rejected: "refusée", approved: "approuvée", queued: "en file", done: "détectée",
  scored: "à valider", reviewed: "validée", failed: "échec",
};
const RUNNING: AnalysisStatus[] = ["approved", "queued", "done"];

async function post<T>(path: string, body: unknown): Promise<T> {
  const res = await fetch(`/api${path}`, { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify(body) });
  const data = await res.json().catch(() => ({}));
  if (res.status === 401) {
    void refreshUser(); // session expired or signed out in another tab: the panel switches to "Se connecter"
    throw new Error("Votre session a expiré : reconnectez-vous.");
  }
  if (!res.ok) throw new Error(Array.isArray(data?.message) ? data.message.join(", ") : data?.message ?? `Erreur ${res.status}`);
  return data as T;
}

function RainSpark({ series }: { series: { year: number; mm: number }[] }) {
  if (series.length < 2) return null;
  const w = 280, h = 56, max = Math.max(...series.map((s) => s.mm)), bw = w / series.length;
  const mean = series.reduce((a, s) => a + s.mm, 0) / series.length;
  return (
    <figure className="mt-3">
      <svg viewBox={`0 0 ${w} ${h}`} className="h-14 w-full" role="img"
        aria-label={`Pluie annuelle ${series[0].year}–${series[series.length - 1].year}, moyenne ${Math.round(mean)} mm`}>
        {series.map((s, i) => {
          const bh = (s.mm / max) * (h - 4);
          return <rect key={s.year} x={i * bw + 1} y={h - bh} width={bw - 2} height={bh} className={s.mm >= mean ? "fill-azure" : "fill-sand"}><title>{`${s.year} : ${Math.round(s.mm)} mm`}</title></rect>;
        })}
        <line x1="0" x2={w} y1={h - (mean / max) * (h - 4)} y2={h - (mean / max) * (h - 4)} stroke="currentColor" strokeDasharray="3 3" opacity=".5" />
      </svg>
      <figcaption className="text-xs text-soft">Pluie par année hydrologique, {series[0].year}–{series[series.length - 1].year} (CHIRPS). Pointillés : moyenne.</figcaption>
    </figure>
  );
}

export function AnalyseFlow() {
  const user = useUser();
  const box = useRef<HTMLDivElement>(null);
  const mapRef = useRef<Leaflet.Map | null>(null);
  const LRef = useRef<typeof Leaflet | null>(null);
  const overlay = useRef<Leaflet.LayerGroup | null>(null);
  const [ready, setReady] = useState(false);
  const [point, setPoint] = useState<[number, number] | null>(null);
  const [conf, setConf] = useState(0.08);
  // typed inputs: coordinates (synced with map clicks) and the restoration budget in Tunisian dinars
  const [latText, setLatText] = useState("");
  const [lonText, setLonText] = useState("");
  const [budgetText, setBudgetText] = useState("");
  const [job, setJob] = useState<Analysis | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [decisions, setDecisions] = useState<Record<number, ReviewDecision>>({});
  const [selected, setSelected] = useState<number | null>(null);
  const [saved, setSaved] = useState<{ approved: number; rejected: number } | null>(null);
  const [recent, setRecent] = useState<Analysis[]>([]);
  const locked = !!job && job.status !== "awaiting_approval";

  const loadRecent = useCallback(() => {
    fetch("/api/analyses?limit=6").then((r) => (r.ok ? r.json() : [])).then(setRecent).catch(() => undefined);
  }, []);
  useEffect(loadRecent, [loadRecent]);

  // Map: satellite imagery, the covered zone, click to pick a zone
  useEffect(() => {
    let cancelled = false;
    loadLeaflet().then((L) => {
      if (cancelled || !box.current || mapRef.current) return;
      LRef.current = L;
      const map = L.map(box.current, { zoomControl: true, minZoom: 7 }).setView(ZONE_CENTER, 14);
      satellite(L, map);
      L.rectangle(COVERED, { color: "#d9a441", weight: 2, dashArray: "6 6", fill: false, interactive: false }).addTo(map);
      overlay.current = L.layerGroup().addTo(map);
      mapRef.current = map;
      setReady(true);
    });
    return () => { cancelled = true; mapRef.current?.remove(); mapRef.current = null; };
  }, []);

  useEffect(() => {
    const map = mapRef.current;
    if (!map) return;
    const onClick = (e: Leaflet.LeafletMouseEvent) => {
      if (locked || busy) return;
      setJob(null); setError("");
      const p: [number, number] = [+e.latlng.lat.toFixed(6), +e.latlng.lng.toFixed(6)];
      setPoint(p); setLatText(String(p[0])); setLonText(String(p[1]));
    };
    map.on("click", onClick);
    return () => { map.off("click", onClick); };
  }, [ready, locked, busy]);

  // Draw the zone and the detected dikes
  useEffect(() => {
    const L = LRef.current, g = overlay.current;
    if (!L || !g) return;
    g.clearLayers();
    if (job?.zone) {
      const [w, s, e, n] = job.zone.bbox;
      L.rectangle([[s, w], [n, e]], { color: "#ffffff", weight: 2, fill: false, interactive: false }).addTo(g);
    } else if (point) {
      const d = 160 / 111320, dl = d / Math.cos((point[0] * Math.PI) / 180);
      L.rectangle([[point[0] - d, point[1] - dl], [point[0] + d, point[1] + dl]], { color: "#ffffff", weight: 2, dashArray: "4 4", fill: false, interactive: false }).addTo(g);
    }
    const dikes = job?.dikes ?? [];
    (job?.detections ?? []).forEach((det, i) => {
      const k = dikes[i];
      const dec = decisions[i];
      const col = dec === "reject" ? "#8a8172" : k ? CONDITION_COLOR[k.condition] : "#1f4e99";
      const poly = L.polygon(det.boxLonLat.map(([lo, la]) => [la, lo] as [number, number]), {
        color: selected === i ? "#ffffff" : col, weight: selected === i ? 4 : 2.5, fillColor: col,
        fillOpacity: dec === "approve" ? 0.45 : 0.15, dashArray: dec === "reject" ? "4 4" : undefined,
      }).addTo(g);
      poly.on("click", () => {
        setSelected(i);
        document.getElementById(`dike-${i}`)?.scrollIntoView({ behavior: "smooth", block: "nearest" });
      });
      L.marker([det.lat, det.lon], {
        interactive: false,
        icon: L.divIcon({ className: "", iconSize: [22, 22], html: `<div style="width:22px;height:22px;border-radius:11px;background:${col};color:#fff;border:2px solid #fff;display:grid;place-items:center;font:800 11px/1 system-ui">${i + 1}</div>` }),
      }).addTo(g);
    });
  }, [job, point, decisions, selected, ready]);

  useEffect(() => {
    if (!job?.zone || !mapRef.current) return;
    const [w, s, e, n] = job.zone.bbox;
    mapRef.current.fitBounds([[s, w], [n, e]], { padding: [30, 30], maxZoom: 18 });
  }, [job?.id, job?.zone]);

  // Typed coordinates: validate, then place the zone and move the map there
  const lat = num(latText), lon = num(lonText);
  const latErr = latText && !(lat >= -85 && lat <= 85) ? "Latitude entre -85 et 85 (ex. 33,2526)." : "";
  const lonErr = lonText && !(lon >= -180 && lon <= 180) ? "Longitude entre -180 et 180 (ex. 10,1953)." : "";
  const budget = dinars(budgetText);
  const budgetErr = budgetText && !(budget >= 1 && budget <= 100_000_000) ? "Un montant en dinars entre 1 et 100 000 000." : "";

  function onLatChange(v: string) {
    // pasting "33.2526, 10.1953" (or "33,2526 10,1953") into Latitude fills both fields
    const pair = v.match(/^\s*(-?\d+(?:[.,]\d+)?)\s*[,;\s]\s*(-?\d+(?:[.,]\d+)?)\s*$/);
    if (pair && (pair[1].includes(".") || /[;\s]/.test(v))) { setLatText(pair[1]); setLonText(pair[2]); return; }
    setLatText(v);
  }

  function placeTyped() {
    if (!(lat >= -85 && lat <= 85 && lon >= -180 && lon <= 180)) return;
    setJob(null); setError("");
    const p: [number, number] = [+lat.toFixed(6), +lon.toFixed(6)];
    setPoint(p);
    mapRef.current?.setView(p, Math.max(mapRef.current.getZoom(), 15));
  }
  // place the zone as soon as both typed coordinates are valid (after a short pause in typing)
  useEffect(() => {
    if (locked || !(lat >= -85 && lat <= 85 && lon >= -180 && lon <= 180)) return;
    if (point && Math.abs(point[0] - lat) < 1e-7 && Math.abs(point[1] - lon) < 1e-7) return;
    const t = setTimeout(placeTyped, 500);
    return () => clearTimeout(t);
  }, [latText, lonText]);

  async function askSignals() {
    if (!point || budgetErr) return;
    setBusy(true); setError(""); setSaved(null); setDecisions({}); setSelected(null);
    try {
      setJob(await post<Analysis>("/analyses", { lat: point[0], lon: point[1], conf, budgetTnd: budgetText ? budget : null }));
      loadRecent();
    } catch (e) { setError((e as Error).message); } finally { setBusy(false); }
  }

  async function decide(decision: "approve" | "reject") {
    if (!job) return;
    setBusy(true); setError("");
    try {
      const j = await post<Analysis>(`/analyses/${job.id}/decision`, { decision });
      setJob((old) => ({ ...old!, ...j }));
      loadRecent();
      if (decision === "approve") await poll(job.id);
    } catch (e) { setError((e as Error).message); } finally { setBusy(false); }
  }

  async function poll(id: string) {
    const t0 = Date.now();
    while (Date.now() - t0 < 120_000) {
      await new Promise((r) => setTimeout(r, 1000));
      const r = await fetch(`/api/analyses/${id}`);
      if (!r.ok) continue;
      const j: Analysis = await r.json();
      setJob(j);
      if (j.status === "failed") throw new Error(j.error ?? "Analyse impossible");
      if (!RUNNING.includes(j.status)) { loadRecent(); return; }
    }
    throw new Error("Le service d'analyse ne répond pas, réessayez.");
  }

  async function submitReview() {
    if (!job) return;
    const list = Object.entries(decisions).map(([index, decision]) => ({ index: Number(index), decision }));
    setBusy(true); setError("");
    try {
      setSaved(await post<{ approved: number; rejected: number }>(`/analyses/${job.id}/review`, { decisions: list }));
      setJob((j) => (j ? { ...j, status: "reviewed" } : j));
      loadRecent();
    } catch (e) { setError((e as Error).message); } finally { setBusy(false); }
  }

  async function open(id: string) {
    setError(""); setSaved(null); setSelected(null);
    try {
      const r = await fetch(`/api/analyses/${id}`);
      if (!r.ok) throw new Error("Analyse introuvable");
      const j: Analysis = await r.json();
      if (!j.zone) throw new Error("Ancienne analyse (envoi d'image) : elle n'a pas de zone à afficher.");
      setJob(j); setPoint([j.zone.lat, j.zone.lon]); setLatText(String(j.zone.lat)); setLonText(String(j.zone.lon));
      setBudgetText(j.budgetTnd ? String(j.budgetTnd) : "");
      setDecisions(Object.fromEntries((j.review ?? []).map((d) => [d.index, d.decision])));
      if (RUNNING.includes(j.status)) { setBusy(true); await poll(id).catch((e) => setError(e.message)); setBusy(false); }
    } catch (e) { setError((e as Error).message); }
  }

  function reset() { setJob(null); setPoint(null); setLatText(""); setLonText(""); setDecisions({}); setSaved(null); setSelected(null); setError(""); }

  const zs = job?.zoneSignals;
  const decided = Object.keys(decisions).length;
  // index of the current step: 0 zone, 1 signals, 2 detection, 3 validation (earlier steps show as done)
  const step = !job ? 0 : job.status === "awaiting_approval" || job.status === "rejected" ? 1 : RUNNING.includes(job.status) ? 2 : 3;

  return (
    <div className="grid gap-8 lg:grid-cols-[1fr_420px]">
      <div className="lg:sticky lg:top-24 lg:self-start">
        <ol className="mb-4 grid grid-cols-4 gap-1 text-xs font-bold" aria-label="Étapes">
          {["Zone", "Signaux", "Détection", "Validation"].map((s, i) => (
            <li key={s} className={`px-2 py-2 ${step === i && job?.status !== "reviewed" ? "bg-terracotta text-white" : step >= i ? "bg-ink text-paper" : "bg-[var(--bg-2)] text-soft"}`}
              aria-current={step === i ? "step" : undefined}>{i + 1}. {s}</li>
          ))}
        </ol>
        <div ref={box} className="paper-card h-[min(70dvh,620px)] w-full" role="application"
          aria-label="Carte satellite : cliquez pour choisir la zone à analyser" />
        <p className="mt-2 text-xs text-soft">
          Pointillés jaunes : zone couverte par les données du superviseur (Beni Khedache). Carré blanc : la zone analysée
          (≈ 320 × 320 m, une tuile du modèle). Imagerie © Esri.
        </p>
      </div>

      <div className="space-y-5" aria-live="polite">
        {/* 1. pick */}
        {!job && (
          <section className="paper-card p-5">
            <h2 className="font-display text-2xl">1. Choisissez une zone</h2>
            <p className="mt-2 text-soft">
              Cliquez sur la carte ou saisissez les coordonnées. Le superviseur <strong>signaux</strong> lira la pluie, l&apos;eau,
              la végétation et le relief de la zone avant que le modèle de vision ne soit lancé.
            </p>
            <form className="mt-4 space-y-3" noValidate onSubmit={(e) => { e.preventDefault(); placeTyped(); }}>
              <fieldset>
                <legend className="mb-1.5 text-sm font-bold">Coordonnées du centre (WGS84, degrés décimaux)</legend>
                <div className="grid grid-cols-2 gap-2">
                  <div>
                    <label htmlFor="lat" className="mb-1 block text-xs font-semibold">Latitude</label>
                    <input id="lat" inputMode="decimal" autoComplete="off" placeholder="33,2526" value={latText}
                      onChange={(e) => onLatChange(e.target.value)} aria-invalid={!!latErr} aria-describedby="coord-help"
                      className="w-full border border-[var(--line-strong)] bg-[var(--card)] px-3 py-2 tabular-nums aria-[invalid=true]:border-terracotta" />
                  </div>
                  <div>
                    <label htmlFor="lon" className="mb-1 block text-xs font-semibold">Longitude</label>
                    <input id="lon" inputMode="decimal" autoComplete="off" placeholder="10,1953" value={lonText}
                      onChange={(e) => setLonText(e.target.value)} aria-invalid={!!lonErr} aria-describedby="coord-help"
                      className="w-full border border-[var(--line-strong)] bg-[var(--card)] px-3 py-2 tabular-nums aria-[invalid=true]:border-terracotta" />
                  </div>
                </div>
                <p id="coord-help" className={`mt-1 text-xs ${latErr || lonErr ? "font-semibold text-terracotta" : "text-soft"}`}>
                  {latErr || lonErr || "Collez « 33.2526, 10.1953 » dans Latitude pour remplir les deux. Zone couverte : 33,20–33,29 N · 10,14–10,25 E."}
                </p>
              </fieldset>
              <div>
                <label htmlFor="budget" className="mb-1 block text-sm font-bold">
                  Budget de restauration <span className="font-normal text-soft">(dinars tunisiens, facultatif)</span>
                </label>
                <div className="flex">
                  <input id="budget" inputMode="numeric" autoComplete="off" placeholder="5 000" value={budgetText}
                    onChange={(e) => setBudgetText(e.target.value)} aria-invalid={!!budgetErr} aria-describedby="budget-help"
                    className="w-full border border-[var(--line-strong)] bg-[var(--card)] px-3 py-2 tabular-nums aria-[invalid=true]:border-terracotta" />
                  <span className="grid place-items-center border border-l-0 border-[var(--line-strong)] bg-[var(--bg-2)] px-3 text-sm font-bold">TND</span>
                </div>
                <p id="budget-help" className={`mt-1 text-xs ${budgetErr ? "font-semibold text-terracotta" : "text-soft"}`}>
                  {budgetErr || (budget >= 1 ? `${fmt(budget, 3)} TND : le superviseur choisira la combinaison de digues qui rapporte le plus.` : "Le superviseur dira combien de digues ce budget peut restaurer.")}
                </p>
              </div>
              <button type="submit" className="sr-only">Placer la zone</button>
            </form>
            <p className="mt-3 text-sm">{point ? `Zone centrée sur ${point[0].toFixed(4)}° N, ${point[1].toFixed(4)}° E` : "Aucune zone choisie."}</p>
            <fieldset className="mt-4">
              <legend className="mb-2 text-sm font-bold">Seuil de confiance du détecteur</legend>
              <div className="grid grid-cols-3 gap-1 bg-[var(--bg-2)] p-1">
                {MODES.map((m) => (
                  <button key={m.key} type="button" aria-pressed={conf === m.minConf} onClick={() => setConf(m.minConf)} title={m.hint}
                    className={`px-2 py-2 text-sm font-bold ${conf === m.minConf ? "bg-ink text-paper" : ""}`}>{m.label}</button>
                ))}
              </div>
            </fieldset>
            {user === null ? (
              <div className="mt-4 border border-[var(--line-strong)] p-4">
                <p className="text-sm font-semibold">Connectez-vous pour lancer une analyse.</p>
                <p className="mt-1 text-xs text-soft">Chaque approbation et chaque validation est enregistrée à votre nom.</p>
                <Link href="/connexion?next=/analyse" className="mt-3 block bg-ink py-3 text-center font-bold text-paper">Se connecter</Link>
                <p className="mt-2 text-center text-xs text-soft">
                  Pas de compte ?{" "}
                  <Link href="/connexion?mode=inscription&next=/analyse" className="font-semibold text-ink underline underline-offset-2">Créer un compte</Link>
                </p>
              </div>
            ) : (
              <button type="button" onClick={askSignals} disabled={!point || busy || !user || !!budgetErr}
                className="mt-4 w-full bg-ink py-3 font-bold text-paper transition hover:opacity-90 disabled:opacity-40">
                {busy ? "Lecture des signaux…" : "Obtenir les signaux du superviseur"}
              </button>
            )}
          </section>
        )}

        {/* 2. zone signals */}
        {zs && (
          <section className="paper-card p-5">
            <div className="flex items-center justify-between gap-3">
              <h2 className="font-display text-2xl">2. Signaux de la zone</h2>
              <span className={`px-2.5 py-1 text-xs font-bold ${VERDICT[zs.verdict].cls}`}>{VERDICT[zs.verdict].label}</span>
            </div>
            <ul className="mt-2 list-disc pl-5 text-sm">{zs.reasons.map((r) => <li key={r}>{r}</li>)}</ul>
            <details open={job.status === "awaiting_approval"} className="mt-4">
            <summary className="cursor-pointer text-sm font-bold">{zs.signals.length} signaux · pluie, eau, végétation, relief</summary>
            <dl className="mt-2 divide-y divide-[var(--line)] border-y border-line">
              {zs.signals.map((s) => (
                <div key={s.key} className="py-2.5">
                  <dt className="flex items-center justify-between gap-2 text-sm">
                    <span className="flex items-center gap-2 font-semibold">
                      <span className={`inline-block h-2.5 w-2.5 rounded-full ${DOT[s.status]}`} aria-hidden="true" />{s.label}
                    </span>
                    <span className="font-bold">{s.value}</span>
                  </dt>
                  <dd className="mt-0.5 text-xs text-soft">{s.detail}</dd>
                </div>
              ))}
            </dl>
            <RainSpark series={zs.rainSeries} />
            </details>
            {job.status === "awaiting_approval" && (
              <div className="mt-5 grid grid-cols-2 gap-2">
                <button type="button" onClick={() => decide("reject")} disabled={busy}
                  className="border-2 border-ink py-2.5 font-bold disabled:opacity-40">Refuser</button>
                <button type="button" onClick={() => decide("approve")} disabled={busy || zs.verdict === "no_go"}
                  className="bg-terracotta py-2.5 font-bold text-white hover:bg-brick disabled:opacity-40"
                  title={zs.verdict === "no_go" ? "Le superviseur refuse cette zone" : undefined}>
                  Approuver et détecter
                </button>
              </div>
            )}
            {job.status === "rejected" && <p className="mt-4 text-sm font-semibold">Zone refusée : aucune détection lancée.</p>}
            {job.decidedBy && job.status !== "awaiting_approval" && (
              <p className="mt-3 text-xs text-soft">{job.status === "rejected" ? "Refusée" : "Approuvée"} par {job.decidedBy.name}.</p>
            )}
          </section>
        )}

        {/* 3. running */}
        {job && RUNNING.includes(job.status) && (
          <section className="paper-card p-5">
            <h2 className="font-display text-2xl">3. Détection en cours</h2>
            <ol className="mt-3 space-y-1 text-sm">
              <li className={job.status !== "approved" ? "text-leaf" : ""}>• Zone publiée sur Kafka</li>
              <li className={job.status === "done" ? "text-leaf" : ""}>• Image satellite récupérée, YOLOv8 en cours</li>
              <li>• Le superviseur note chaque digue…</li>
            </ol>
          </section>
        )}

        {/* 4. review */}
        {job?.dikes && (
          <section className="paper-card p-5">
            <h2 className="font-display text-2xl">4. Validez chaque digue</h2>
            <p className="mt-1 text-sm text-soft">
              {job.summary?.total ?? 0} détectée(s) en {job.inferenceMs} ms · {job.summary?.matched ?? 0} déjà connue(s) ·{" "}
              {job.summary?.estimated ?? 0} nouvelle(s) · {job.summary?.worthRestoring ?? 0} à restaurer.
            </p>
            {job.budget && (
              <div className="mt-3 border-l-4 border-leaf bg-[var(--bg-2)] p-3 text-sm">
                <p className="font-bold">Plan pour {fmtTnd(job.budget.budgetTnd)}</p>
                {job.budget.selected.length ? (
                  <p className="mt-1">
                    Restaurer {job.budget.selected.map((i) => `n° ${i + 1}`).join(", ")} : {fmtTnd(job.budget.costTnd)} de travaux,
                    gain ≈ {fmtTnd(job.budget.gainTndYear)}/an, reste {fmtTnd(job.budget.leftTnd)}.
                  </p>
                ) : (
                  <p className="mt-1">Le budget ne couvre aucune des restaurations rentables de cette zone.</p>
                )}
                <p className="mt-1 text-xs text-soft">
                  Toutes les restaurations rentables de la zone : {fmtTnd(job.budget.neededTnd)}. Choix : la combinaison qui maximise le gain annuel sans dépasser le budget.
                </p>
              </div>
            )}
            {job.dikes.length === 0 && <p className="mt-3">Aucune digue trouvée dans cette zone.</p>}
            <ul className="mt-3 max-h-[60dvh] space-y-3 overflow-y-auto pr-1">
              {job.dikes.map((k) => {
                const dec = decisions[k.index];
                return (
                  <li key={k.index} id={`dike-${k.index}`}
                    className={`border p-3 ${selected === k.index ? "border-ink" : "border-line"} ${dec === "reject" ? "opacity-60" : ""}`}
                    onMouseEnter={() => setSelected(k.index)}>
                    <div className="flex items-start justify-between gap-2">
                      <p className="font-bold">
                        <span className="mr-1.5 inline-grid h-6 w-6 place-items-center rounded-full text-xs text-white" style={{ background: CONDITION_COLOR[k.condition] }}>{k.index + 1}</span>
                        {ACTION_LABEL[k.action]}
                        {k.inBudget && <span className="ml-2 bg-leaf px-1.5 py-0.5 align-middle text-[10px] font-bold uppercase tracking-wide text-white">Dans le budget</span>}
                      </p>
                      <span className="text-xs text-soft">{Math.round(k.confidence * 100)} % · {int(k.lengthM)} m</span>
                    </div>
                    <p className="mt-1 text-xs">
                      {CONDITION_LABEL[k.condition]}
                      {k.yearsOutOf10 != null && <> · eau {k.yearsOutOf10}/10 ans</>}
                      {k.yearsOutOf10In2030 != null && <> · {k.yearsOutOf10In2030}/10 en 2030</>}
                      {k.abandonRiskPct != null && <> · risque d&apos;abandon {Math.round(k.abandonRiskPct)} %</>}
                    </p>
                    <p className="mt-1.5 text-sm">{k.sentence}</p>
                    {k.flags.length > 0 && <ul className="mt-1.5 space-y-0.5 text-xs text-brick">{k.flags.map((f) => <li key={f}>⚠ {f}</li>)}</ul>}
                    {job.status === "scored" && (
                      <div className="mt-2 grid grid-cols-2 gap-1">
                        {(["reject", "approve"] as const).map((d) => (
                          <button key={d} type="button" aria-pressed={dec === d}
                            onClick={() => setDecisions((m) => ({ ...m, [k.index]: d }))}
                            className={`py-1.5 text-sm font-bold ${dec === d ? (d === "approve" ? "bg-leaf text-white" : "bg-ink text-paper") : "border border-line"}`}>
                            {d === "approve" ? "C'est une digue" : "Pas une digue"}
                          </button>
                        ))}
                      </div>
                    )}
                    {job.status === "reviewed" && dec && (
                      <p className="mt-2 text-xs font-bold">
                        {dec === "approve" ? "✓ Validée" : "✗ Rejetée"}{job.reviewedBy ? ` par ${job.reviewedBy.name}` : ""}
                      </p>
                    )}
                  </li>
                );
              })}
            </ul>
            {job.status === "scored" && job.dikes.length > 0 && (
              <button type="button" onClick={submitReview} disabled={busy || decided === 0}
                className="mt-4 w-full bg-terracotta py-3 font-bold text-white hover:bg-brick disabled:opacity-40">
                Enregistrer la validation ({decided}/{job.dikes.length})
              </button>
            )}
            {saved && (
              <p className="mt-3 text-sm font-semibold text-leaf">
                {saved.approved} digue(s) validée(s), {saved.rejected} rejetée(s). Les digues connues du catalogue sont mises à jour.
              </p>
            )}
          </section>
        )}

        {error && <p role="alert" className="font-semibold text-terracotta">{error}</p>}
        {job && !RUNNING.includes(job.status) && (
          <button type="button" onClick={reset} className="w-full border-2 border-ink py-2.5 font-bold">Nouvelle zone</button>
        )}

        {recent.length > 0 && (
          <section aria-labelledby="recent-t">
            <h2 id="recent-t" className="mb-2 text-sm font-bold">Analyses récentes</h2>
            <ul className="space-y-1 text-sm">
              {recent.map((r) => (
                <li key={r.id}>
                  <button type="button" onClick={() => open(r.id)} className="flex w-full justify-between gap-2 border-b border-line py-1.5 text-left">
                    <span className="truncate">{r.zone ? `${r.zone.lat.toFixed(4)}, ${r.zone.lon.toFixed(4)}` : r.id.slice(0, 8)}</span>
                    <span className={r.status === "reviewed" ? "text-leaf" : r.status === "failed" || r.status === "rejected" ? "text-terracotta" : "text-soft"}>
                      {STATUS_LABEL[r.status] ?? r.status}
                    </span>
                  </button>
                </li>
              ))}
            </ul>
          </section>
        )}
      </div>
    </div>
  );
}
