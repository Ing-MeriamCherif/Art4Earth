"use client";

import { useState } from "react";
import type { Circuit } from "@/lib/api";
import { km, m3, whyFr } from "@/lib/format";
import { CircuitMap } from "./CircuitMap";

export function CircuitView({ circuit }: { circuit: Circuit }) {
  const [focus, setFocus] = useState<string | null>(null);
  const gmaps =
    "https://www.google.com/maps/dir/" +
    [[circuit.start.lat, circuit.start.lon], ...circuit.stops.map((s) => [s.lat, s.lon])].map(([a, b]) => `${a},${b}`).join("/");

  return (
    <div className="grid gap-8 lg:grid-cols-[1fr_380px]">
      <CircuitMap circuit={circuit} focus={focus} />
      <div>
        <div className="flex items-end justify-between">
          <p className="font-display text-3xl">{circuit.total_km} km</p>
          <a href={gmaps} target="_blank" rel="noreferrer" className="bg-water px-4 py-2 text-sm font-bold text-white hover:bg-water-hover">Itinéraire Google Maps ↗</a>
        </div>
        <ol className="mt-5 space-y-3">
          {circuit.stops.map((s) => (
            <li key={s.id}>
              <button type="button" onClick={() => setFocus(s.id)} aria-pressed={focus === s.id}
                className={`paper-card flex w-full items-center gap-4 p-3 text-left transition ${focus === s.id ? "ring-2 ring-leaf" : ""}`}>
                {/* eslint-disable-next-line @next/next/no-img-element */}
                <img src={`/api/crops/${s.id}`} alt="" className="h-16 w-16 object-cover" loading="lazy" />
                <span className="flex-1">
                  <span className="font-bold">Étape {s.order} · {s.id}</span>
                  <span className="block text-xs text-soft">+{s.leg_km} km · patrimoine à {km(s.dist_heritage_m)} · {m3(s.volume_m3)}/an</span>
                  <span className="block text-xs text-soft">{whyFr(s.why)}</span>
                </span>
              </button>
            </li>
          ))}
        </ol>
      </div>
    </div>
  );
}
