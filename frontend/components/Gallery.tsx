"use client";

import Link from "next/link";
import { useRef, useState } from "react";
import type { TopRow } from "@/lib/api";
import { CONDITION_COLOR, CONDITION_LABEL, fmt, m3 } from "@/lib/format";

/** Swipeable strip of detected jessour: grayscale "memories" that come back to colour on hover/tap. */
export function Gallery({ items }: { items: TopRow[] }) {
  const strip = useRef<HTMLUListElement>(null);
  const [active, setActive] = useState<string | null>(null);
  const scroll = (dir: number) => strip.current?.scrollBy({ left: dir * strip.current.clientWidth * 0.8, behavior: "smooth" });

  return (
    <div>
      <div className="mb-4 flex items-center justify-between gap-4">
        <p className="text-sm text-soft">Glissez pour parcourir · survolez ou touchez une image pour la voir en couleurs.</p>
        <div className="flex gap-2">
          <button type="button" onClick={() => scroll(-1)} className="border border-line px-4 py-2 font-bold" aria-label="Précédent">←</button>
          <button type="button" onClick={() => scroll(1)} className="border border-line px-4 py-2 font-bold" aria-label="Suivant">→</button>
        </div>
      </div>
      <ul ref={strip} className="no-scrollbar flex snap-x snap-mandatory gap-4 overflow-x-auto pb-2" aria-label="Jessour détectés">
        {items.map((j) => (
          <li key={j.id} className="snap-start">
            <Link
              href={`/carte?j=${j.id}`}
              className={`memory paper-card block w-64 overflow-hidden ${active === j.id ? "is-active" : ""}`}
              onTouchStart={() => setActive(j.id)}
            >
              <div className="aspect-square overflow-hidden bg-[var(--bg-2)]">
                {/* eslint-disable-next-line @next/next/no-img-element */}
                <img src={`/api/crops/${j.id}`} alt={`Vue satellite du jessr ${j.id}`} loading="lazy" className="h-full w-full object-cover" />
              </div>
              <div className="p-4">
                <div className="flex items-center justify-between">
                  <span className="font-display text-lg">#{j.position}</span>
                  <span className="px-2.5 py-0.5 text-xs font-bold text-white" style={{ background: CONDITION_COLOR[j.condition] }}>
                    {CONDITION_LABEL[j.condition]}
                  </span>
                </div>
                <p className="mt-1 text-sm text-soft">{j.id} · priorité {fmt(j.priority, 1)}</p>
                <p className="mt-1 text-sm font-semibold">{m3(j.recoverable_m3 || j.volume_m3)} / an</p>
              </div>
            </Link>
          </li>
        ))}
      </ul>
    </div>
  );
}
