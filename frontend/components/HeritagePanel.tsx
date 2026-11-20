"use client";

import { CONDITION_COLOR, CONDITION_LABEL, mapsLink } from "@/lib/format";
import { HERITAGE, type HeritageProps } from "./patrimoine";

/** Card of a water-heritage structure: what it is, its name, and the facts chosen for its type. */
export function HeritagePanel({ h, onClose }: { h: HeritageProps; onClose: () => void }) {
  const t = HERITAGE[h.type];
  const facts = (h.facts ?? []).filter(([, v]) => v);
  return (
    <article aria-labelledby="heritage-title" className="flex h-full flex-col">
      <div className="flex-1 space-y-5 overflow-y-auto p-5">
        <div className="flex items-start justify-between gap-3">
          <p className="label-mono text-[12px] text-terracotta">{t.label}</p>
          <button type="button" onClick={onClose} className="bg-water px-3 py-1.5 text-sm font-bold text-white hover:bg-water-hover" aria-label="Fermer la fiche">
            ✕
          </button>
        </div>
        <header>
          <h2 id="heritage-title" className="font-display text-3xl leading-tight">{h.name}</h2>
          <div className="mt-2 flex flex-wrap items-center gap-2">
            <span className="px-3 py-1 text-xs font-bold text-white" style={{ background: CONDITION_COLOR[h.condition] }}>
              {CONDITION_LABEL[h.condition]}
            </span>
            {h.region && <span className="border border-line px-3 py-1 text-xs font-semibold">{h.region}</span>}
          </div>
        </header>

        <section aria-labelledby="what-t" className="bg-[var(--bg-2)] p-4">
          <h3 id="what-t" className="text-sm font-bold">Qu&apos;est-ce que c&apos;est ?</h3>
          <p className="mt-1 text-sm text-soft">{t.about}</p>
        </section>

        <section aria-labelledby="facts-t">
          <h3 id="facts-t" className="mb-1 font-bold">Fiche</h3>
          <dl>
            {facts.map(([k, v]) => (
              <div key={k} className="flex justify-between gap-4 border-b border-line py-2 text-sm">
                <dt className="shrink-0 text-soft">{k}</dt>
                <dd className="text-right font-semibold">{v}</dd>
              </div>
            ))}
            <div className="flex justify-between gap-4 py-2 text-sm">
              <dt className="text-soft">Coordonnées</dt>
              <dd className="text-right font-semibold">
                <a className="font-mono text-[13px] underline" href={mapsLink(h.lat, h.lon)} target="_blank" rel="noreferrer">
                  {h.lat.toFixed(5)}, {h.lon.toFixed(5)} ↗
                </a>
              </dd>
            </div>
          </dl>
        </section>

        <p className="text-xs text-soft"><span className="font-semibold">Source :</span> {h.basis}</p>
      </div>
    </article>
  );
}
