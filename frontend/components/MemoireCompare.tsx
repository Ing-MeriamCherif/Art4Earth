"use client";

import "leaflet/dist/leaflet.css";
import type * as Leaflet from "leaflet";
import { useCallback, useEffect, useRef, useState } from "react";
import { loadLeaflet, satellite, ZONE_CENTER } from "./leaflet";

type Layers = { bounds_sw_ne: [[number, number], [number, number]]; layers: Record<string, string>; source: string };

/**
 * Art layer: the valley's vegetation in spring 2018 vs spring 2026, as a swipe comparison
 * over the satellite image, plus a gain/loss view. Each year is ranked within its own spring.
 */
export function MemoireCompare() {
  const box = useRef<HTMLDivElement>(null);
  const mapRef = useRef<Leaflet.Map | null>(null);
  const over = useRef<{ a?: Leaflet.ImageOverlay; b?: Leaflet.ImageOverlay; c?: Leaflet.ImageOverlay }>({});
  const [meta, setMeta] = useState<Layers | null>(null);
  const [split, setSplit] = useState(50);
  const [view, setView] = useState<"compare" | "change">("compare");
  const [err, setErr] = useState<string | null>(null);

  const applyClip = useCallback(() => {
    const map = mapRef.current;
    const img = over.current.b?.getElement();
    if (!map || !img || !box.current) return;
    const cont = box.current.getBoundingClientRect();
    const r = img.getBoundingClientRect();
    const x = cont.left + (cont.width * split) / 100 - r.left; // split line in image pixels
    img.style.clipPath = `inset(0 0 0 ${Math.max(0, Math.min(r.width, x))}px)`;
  }, [split]);

  useEffect(() => {
    let disposed = false;
    Promise.all([loadLeaflet(), fetch("/api/art/layers.json").then((r) => (r.ok ? r.json() : Promise.reject(new Error("couches indisponibles"))))])
      .then(([L, m]: [typeof Leaflet, Layers]) => {
        if (disposed || !box.current || mapRef.current) return;
        setMeta(m);
        const map = L.map(box.current, { scrollWheelZoom: false, zoomSnap: 0.25, zoomDelta: 0.5 }).setView(ZONE_CENTER, 13);
        mapRef.current = map;
        satellite(L, map);
        const b = m.bounds_sw_ne;
        over.current.a = L.imageOverlay("/api/art/ndvi_2018.png", b, { opacity: 0.85, className: "pixelated" }).addTo(map);
        over.current.b = L.imageOverlay("/api/art/ndvi_2026.png", b, { opacity: 0.85, className: "pixelated" }).addTo(map);
        over.current.c = L.imageOverlay("/api/art/ndvi_change.png", b, { opacity: 0.95, className: "pixelated" });
        // the container gets its final size after layout: measure, then fit the zone
        requestAnimationFrame(() => { map.invalidateSize(); map.fitBounds(b, { padding: [12, 12] }); });
      })
      .catch((e: Error) => setErr(e.message));
    return () => {
      disposed = true;
      mapRef.current?.remove();
      mapRef.current = null;
    };
  }, []);

  useEffect(() => {
    const map = mapRef.current;
    if (!map) return;
    const sync = () => requestAnimationFrame(applyClip);
    map.on("move zoom zoomend moveend resize", sync);
    over.current.b?.once("load", sync);
    sync();
    return () => {
      map.off("move zoom zoomend moveend resize", sync);
    };
  }, [applyClip, meta]);

  useEffect(() => {
    const map = mapRef.current;
    const { a, b, c } = over.current;
    if (!map || !a || !b || !c) return;
    if (view === "change") {
      a.remove(); b.remove(); c.addTo(map);
    } else {
      c.remove(); a.addTo(map); b.addTo(map);
      requestAnimationFrame(applyClip);
    }
  }, [view, meta, applyClip]);

  return (
    <div>
      <div className="mb-4 flex flex-wrap items-center gap-3">
        <div className="grid grid-cols-2 gap-1 bg-[var(--bg-2)] p-1" role="group" aria-label="Vue">
          {(["compare", "change"] as const).map((v) => (
            <button key={v} type="button" onClick={() => setView(v)} aria-pressed={view === v}
              className={`px-4 py-2 text-sm font-bold ${view === v ? "bg-ink text-paper" : ""}`}>
              {v === "compare" ? "2018 ↔ 2026" : "Ce qui a changé"}
            </button>
          ))}
        </div>
        {view === "compare" && (
          <label className="flex flex-1 items-center gap-3 text-sm font-semibold">
            <span>2018</span>
            <input type="range" min={0} max={100} value={split} onChange={(e) => setSplit(Number(e.target.value))}
              className="w-full accent-terracotta" aria-label="Position du rideau entre 2018 et 2026" />
            <span>2026</span>
          </label>
        )}
      </div>
      <div className="relative">
        <div ref={box} className="h-[65dvh] min-h-[420px] w-full overflow-hidden " role="application" aria-label="Carte de la végétation 2018 et 2026" />
        {view === "compare" && (
          <div aria-hidden="true" className="pointer-events-none absolute inset-y-0 z-[500] w-0.5 bg-white shadow-[0_0_12px_rgb(255_255_255/.6)]" style={{ left: `${split}%` }} />
        )}
        {err && <p role="alert" className="absolute left-4 top-4 z-[600] bg-terracotta px-4 py-2 font-semibold text-white">{err}</p>}
      </div>
      <div className="mt-4 flex flex-wrap items-center gap-6 text-sm">
        {view === "compare" ? (
          <span className="flex items-center gap-2">
            <span className="h-3 w-24 " style={{ background: "linear-gradient(90deg,#e2c48b,#d9a441,#6e8b3d,#1f5c3a)" }} />
            terre nue → végétation dense (rang dans la zone, chaque printemps)
          </span>
        ) : (
          <>
            <span className="flex items-center gap-2"><span className="h-3 w-3 bg-leaf" />a reverdi</span>
            <span className="flex items-center gap-2"><span className="h-3 w-3 bg-terracotta" />s&apos;est asséché</span>
          </>
        )}
        {meta && <span className="text-xs text-soft">{meta.source}</span>}
      </div>
    </div>
  );
}
