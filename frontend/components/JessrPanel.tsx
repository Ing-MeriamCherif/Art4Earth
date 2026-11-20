"use client";

import { useState } from "react";
import type { Condition, JessrDetail } from "@/lib/api";
import { CONDITION_COLOR, CONDITION_LABEL, fmt, int, km, m3, mapsLink, whyFr } from "@/lib/format";

const FACTOR_LABEL: Record<string, string> = {
  water_potential: "Potentiel d'eau",
  condition_need: "Urgence (état)",
  downstream_impact: "Impact en aval",
  heritage_value: "Valeur patrimoniale",
  access: "Accès",
};

function Row({ k, v }: { k: string; v: React.ReactNode }) {
  return (
    <div className="flex justify-between gap-4 border-b border-line py-2 text-sm last:border-0">
      <dt className="text-soft">{k}</dt>
      <dd className="text-right font-semibold">{v}</dd>
    </div>
  );
}

export function JessrPanel({ j, onClose, onReported }: { j: JessrDetail; onClose: () => void; onReported: () => void }) {
  const [cond, setCond] = useState<Condition>(j.condition);
  const [note, setNote] = useState("");
  const [author, setAuthor] = useState("");
  const [state, setState] = useState<"idle" | "sending" | "ok" | "error">("idle");
  const [msg, setMsg] = useState("");

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setState("sending");
    try {
      const res = await fetch("/api/reports", {
        method: "POST",
        headers: { "content-type": "application/json" },
        body: JSON.stringify({ jessrId: j.id, observedCondition: cond, note, author }),
      });
      const body = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(body?.message ?? `Erreur ${res.status}`);
      setState("ok");
      setMsg("Merci ! Le signalement est enregistré et transmis au catalogue.");
      setNote("");
      setTimeout(onReported, 1500);
    } catch (err) {
      setState("error");
      setMsg((err as Error).message);
    }
  }

  return (
    <article aria-labelledby="panel-title" className="flex h-full flex-col">
      <div className="relative">
        {/* eslint-disable-next-line @next/next/no-img-element */}
        <img src={`/api/crops/${j.id}`} alt={`Vue satellite du jessr ${j.id}, cadre coloré selon son état`} className="aspect-[4/3] w-full object-cover" />
        <button type="button" onClick={onClose} className="absolute right-3 top-3 bg-ink/80 px-3 py-1.5 text-sm font-bold text-paper" aria-label="Fermer la fiche">
          ✕
        </button>
        <span className="absolute bottom-3 left-3 px-3 py-1 text-xs font-bold text-white" style={{ background: CONDITION_COLOR[j.condition] }}>
          {CONDITION_LABEL[j.condition]}
        </span>
      </div>
      <div className="flex-1 space-y-6 overflow-y-auto p-5">
        <header>
          <p className="text-sm font-bold text-terracotta">Priorité n° {j.rank} sur la zone</p>
          <h2 id="panel-title" className="font-display text-3xl">{j.id}</h2>
          <p className="mt-1 text-sm text-soft">Pourquoi : {whyFr(j.why)}</p>
        </header>

        <div className="grid grid-cols-2 gap-3">
          <div className="bg-ink p-4 text-paper">
            <p className="font-display text-3xl">{fmt(j.priority, 1)}</p>
            <p className="text-xs">score / 100</p>
          </div>
          <div className="bg-azure p-4 text-white">
            <p className="font-display text-2xl">{m3(j.volume_m3)}</p>
            <p className="text-xs">par an ({int(j.volume_lo)} à {int(j.volume_hi)})</p>
          </div>
        </div>

        <section aria-label="Facteurs du score">
          <h3 className="mb-2 font-bold">Ce qui fait le score</h3>
          <ul className="space-y-2">
            {Object.entries(j.factors ?? {}).map(([k, v]) => (
              <li key={k}>
                <div className="flex justify-between text-xs"><span>{FACTOR_LABEL[k] ?? k}</span><span>{Math.round(v * 100)}</span></div>
                <div className="mt-1 h-2 bg-[var(--bg-2)]">
                  <div className="h-2 bg-ochre" style={{ width: `${Math.round(v * 100)}%` }} />
                </div>
              </li>
            ))}
          </ul>
        </section>

        <dl>
          <Row k="Confiance de l'IA" v={`${Math.round(j.confidence * 100)} %`} />
          <Row k="Végétation 2018 → 2026 (rang)" v={j.vigour_2018 == null ? "—" : `${Math.round(j.vigour_2018 * 100)} → ${Math.round((j.vigour_2026 ?? 0) * 100)}`} />
          <Row k="NDVI 2018 → 2026" v={`${fmt(j.ndvi_2018, 2)} → ${fmt(j.ndvi_2026, 2)}`} />
          <Row k="Bassin versant" v={j.catchment_m2 == null ? "—" : `${fmt(j.catchment_m2 / 1e4, 1)} ha`} />
          <Row k="Pluie annuelle" v={`${fmt(j.rain_mm)} mm`} />
          <Row k="Pente" v={`${fmt(j.slope_deg, 1)}°`} />
          <Row k="Village le plus proche" v={km(j.dist_village_m)} />
          <Row k="Route la plus proche" v={km(j.dist_road_m)} />
          <Row k="Site patrimonial" v={km(j.dist_heritage_m)} />
          <Row k="Coordonnées" v={<a className="font-mono text-[13px] underline" href={mapsLink(j.lat, j.lon)} target="_blank" rel="noreferrer">{j.lat.toFixed(5)}, {j.lon.toFixed(5)} ↗</a>} />
        </dl>

        <section aria-labelledby="report-title" className="border border-line p-4">
          <h3 id="report-title" className="font-bold">Signaler l&apos;état sur le terrain</h3>
          <p className="mt-1 text-xs text-soft">
            {j.reports_count > 0
              ? `${j.reports_count} signalement(s). Dernier : ${CONDITION_LABEL[j.last_report?.observedCondition ?? "unknown"]}${j.last_report?.note ? ` · « ${j.last_report.note} »` : ""}`
              : "Aucun signalement pour l'instant."}
          </p>
          <form onSubmit={submit} className="mt-3 space-y-3">
            <fieldset>
              <legend className="mb-1 text-sm font-semibold">État observé</legend>
              <div className="flex flex-wrap gap-2">
                {(["working", "degrading", "abandoned"] as const).map((c) => (
                  <label key={c} className={`cursor-pointer border px-3 py-1.5 text-sm font-semibold ${cond === c ? "border-transparent text-white" : "border-line"}`} style={cond === c ? { background: CONDITION_COLOR[c] } : undefined}>
                    <input type="radio" name="cond" value={c} checked={cond === c} onChange={() => setCond(c)} className="sr-only" />
                    {CONDITION_LABEL[c]}
                  </label>
                ))}
              </div>
            </fieldset>
            <label className="block text-sm font-semibold">
              Note (facultatif)
              <textarea value={note} onChange={(e) => setNote(e.target.value)} maxLength={1000} rows={3} className="mt-1 w-full border border-line bg-transparent p-2 font-normal" placeholder="Ex. : brèche de 2 m côté aval" />
            </label>
            <label className="block text-sm font-semibold">
              Votre nom ou organisme (facultatif)
              <input value={author} onChange={(e) => setAuthor(e.target.value)} maxLength={80} className="mt-1 w-full border border-line bg-transparent p-2 font-normal" placeholder="Ex. : CRDA Médenine" />
            </label>
            <button type="submit" disabled={state === "sending"} className="w-full bg-water py-2.5 font-bold text-white transition hover:bg-water-hover disabled:opacity-60">
              {state === "sending" ? "Envoi…" : "Envoyer le signalement"}
            </button>
            {msg && <p role="status" className={`text-sm font-semibold ${state === "error" ? "text-terracotta" : "text-leaf"}`}>{msg}</p>}
          </form>
        </section>
      </div>
    </article>
  );
}
