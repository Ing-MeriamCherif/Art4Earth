"use client";

import "leaflet/dist/leaflet.css";
import type * as Leaflet from "leaflet";
import { useEffect, useRef } from "react";
import type { Circuit } from "@/lib/api";
import { loadLeaflet, satellite } from "./leaflet";

/** Tourist route: numbered stops linked from Beni Khedache. */
export function CircuitMap({ circuit, focus }: { circuit: Circuit; focus: string | null }) {
  const box = useRef<HTMLDivElement>(null);
  const mapRef = useRef<Leaflet.Map | null>(null);

  useEffect(() => {
    let disposed = false;
    loadLeaflet().then((L) => {
      if (disposed || !box.current || mapRef.current) return;
      const map = L.map(box.current, { scrollWheelZoom: false });
      mapRef.current = map;
      satellite(L, map);
      const path: [number, number][] = [[circuit.start.lat, circuit.start.lon], ...circuit.stops.map((s) => [s.lat, s.lon] as [number, number])];
      L.polyline(path, { color: "#b4532a", weight: 4, dashArray: "10 8" }).addTo(map);
      L.marker([circuit.start.lat, circuit.start.lon], {
        icon: L.divIcon({ className: "", html: `<div style="background:#1b1712;color:#f4ecdc;border-radius:6px;font-family:IBM Plex Mono,monospace;letter-spacing:1px;padding:4px 10px;font-weight:800;font-size:12px;white-space:nowrap">Départ · ${circuit.start.name}</div>`, iconAnchor: [40, 12] }),
      }).addTo(map);
      for (const s of circuit.stops) {
        L.marker([s.lat, s.lon], {
          title: `Étape ${s.order} · ${s.id}`,
          icon: L.divIcon({ className: "", html: `<div style="width:30px;height:30px;border-radius:8px;background:#2f8f9d;color:#fff;border:3px solid #fff;display:grid;place-items:center;font-weight:800">${s.order}</div>`, iconSize: [30, 30], iconAnchor: [15, 15] }),
        }).addTo(map);
      }
      requestAnimationFrame(() => { map.invalidateSize(); map.fitBounds(L.latLngBounds(path).pad(0.15)); });
    });
    return () => {
      disposed = true;
      mapRef.current?.remove();
      mapRef.current = null;
    };
  }, [circuit]);

  useEffect(() => {
    const s = circuit.stops.find((x) => x.id === focus);
    if (s && mapRef.current) mapRef.current.flyTo([s.lat, s.lon], 17, { duration: 0.8 });
  }, [focus, circuit]);

  return <div ref={box} className="h-[60dvh] min-h-[380px] w-full " role="application" aria-label="Carte du circuit des jessour" />;
}
