"use client";

import "leaflet/dist/leaflet.css";
import type * as Leaflet from "leaflet";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { clientGet, MODES, type Condition, type JessrDetail, type JessrPoint, type ModeKey, type Stats } from "@/lib/api";
import { CONDITION_COLOR, CONDITION_LABEL, int } from "@/lib/format";
import { HeritagePanel } from "./HeritagePanel";
import { JessrPanel } from "./JessrPanel";
import { loadLeaflet, satellite, ZONE_CENTER } from "./leaflet";
import {
  HERITAGE, HERITAGE_TYPES, isMajor, TUNISIA_BOUNDS, ZONE_IA, type HeritageCollection, type HeritageFeature, type LayerKey,
} from "./patrimoine";

const ALL: Condition[] = ["working", "degrading", "abandoned"];
const ALL_LAYERS: LayerKey[] = ["jessr", ...HERITAGE_TYPES];
/** Below this zoom, structures are plain canvas dots (fast for the whole country); above, lettered icons. */
const DETAIL_ZOOM = 11;

/** Square badge with the structure's letter, filled with its condition colour. */
function glyphHtml(glyph: string, fill: string, size: number, selected: boolean) {
  return `<div style="width:${size}px;height:${size}px;border-radius:${Math.round(size / 3.5)}px;background:${fill};`
    + `border:${selected ? 3 : 1.5}px solid ${selected ? "#ffffff" : "#1b1915"};color:#fff;display:grid;place-items:center;`
    + `font:800 ${Math.round(size * 0.58)}px/1 system-ui,sans-serif;box-shadow:0 1px 3px rgb(0 0 0/.4)">${glyph}</div>`;
}

export function JessrMap() {
  const router = useRouter();
  const pathname = usePathname();
  const params = useSearchParams();
  const box = useRef<HTMLDivElement>(null);
  const mapRef = useRef<Leaflet.Map | null>(null);
  const LRef = useRef<typeof Leaflet | null>(null);
  // One shared canvas renderer (creating one per redraw stacked a new full-screen canvas at every zoom)
  const renderer = useRef<Leaflet.Canvas | null>(null);
  const jLayer = useRef<Leaflet.LayerGroup | null>(null);   // jessour dots (canvas)
  const hDots = useRef<Leaflet.LayerGroup | null>(null);    // heritage dots, country / region view (canvas)
  const hIcons = useRef<Leaflet.LayerGroup | null>(null);   // heritage lettered icons, detailed view, only in view
  const jMarkers = useRef(new Map<string, Leaflet.CircleMarker>());
  const hMarkers = useRef(new Map<string, Leaflet.CircleMarker>());
  const outline = useRef<Leaflet.Polygon | null>(null);

  const initialMode = (MODES.find((m) => m.key === params.get("mode"))?.key ?? "equilibre") as ModeKey;
  const [mode, setMode] = useState<ModeKey>(initialMode);
  const [conds, setConds] = useState<Set<Condition>>(new Set(ALL));
  const [points, setPoints] = useState<JessrPoint[]>([]);
  const [stats, setStats] = useState<Stats | null>(null);
  const [selected, setSelected] = useState<string | null>(params.get("j"));
  const [layers, setLayers] = useState<Set<LayerKey>>(new Set(ALL_LAYERS));
  const [heritage, setHeritage] = useState<HeritageCollection | null>(null);
  const [selectedH, setSelectedH] = useState<string | null>(params.get("o"));
  const [detail, setDetail] = useState<JessrDetail | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [ready, setReady] = useState(false);
  const [zoom, setZoom] = useState(14);
  const [viewTick, setViewTick] = useState(0);
  const minConf = MODES.find((m) => m.key === mode)!.minConf;

  // URL <-> state (shareable links: /carte?j=J0499&mode=fiable)
  useEffect(() => {
    const q = new URLSearchParams();
    if (selected) q.set("j", selected);
    if (selectedH) q.set("o", selectedH);
    if (mode !== "equilibre") q.set("mode", mode);
    const s = q.toString();
    router.replace(s ? `${pathname}?${s}` : pathname, { scroll: false });
  }, [selected, selectedH, mode, pathname, router]);

  // National water-heritage layer (static file, loaded once)
  useEffect(() => {
    fetch("/data/patrimoine_tunisie.geojson")
      .then((r) => (r.ok ? r.json() : null))
      .then(setHeritage)
      .catch(() => setHeritage(null));
  }, []);

  // Map init (once)
  useEffect(() => {
    let disposed = false;
    loadLeaflet().then((L) => {
      if (disposed || !box.current || mapRef.current) return;
      LRef.current = L;
      const map = L.map(box.current, { preferCanvas: true, zoomControl: true, minZoom: 6, maxBounds: [[28, 5], [39.5, 13.5]] });
      // A shared link to one structure opens on it; otherwise the whole country
      if (params.get("j")) map.setView(ZONE_CENTER, 14);
      else map.fitBounds(TUNISIA_BOUNDS);
      satellite(L, map);
      renderer.current = L.canvas({ padding: 0.3 });
      hDots.current = L.layerGroup().addTo(map);
      jLayer.current = L.layerGroup().addTo(map);
      hIcons.current = L.layerGroup().addTo(map);
      L.control.scale({ imperial: false }).addTo(map);
      L.rectangle(ZONE_IA, { color: "#ffffff", weight: 2, dashArray: "6 5", fill: false, interactive: true })
        .bindTooltip("Zone analysée par l'IA · Beni Khedache", { direction: "top" })
        .on("click", () => map.flyToBounds(ZONE_IA, { duration: 1.2 }))
        .addTo(map);
      mapRef.current = map;
      setZoom(map.getZoom());
      map.on("zoomend", () => setZoom(map.getZoom()));
      map.on("moveend", () => setViewTick((t) => t + 1));
      requestAnimationFrame(() => map.invalidateSize());
      setReady(true);
    });
    return () => {
      disposed = true;
      mapRef.current?.remove();
      mapRef.current = null;
    };
  }, []);

  // Data for the current mode
  useEffect(() => {
    setLoading(true);
    setError(null);
    Promise.all([clientGet<JessrPoint[]>(`/jessour?minConf=${minConf}`), clientGet<Stats>(`/stats?minConf=${minConf}`)])
      .then(([p, s]) => {
        setPoints(p);
        setStats(s);
      })
      .catch((e: Error) => setError(e.message))
      .finally(() => setLoading(false));
  }, [minConf]);

  const visible = useMemo(
    () => (layers.has("jessr") ? points.filter((p) => conds.has(p.condition)) : []),
    [points, conds, layers],
  );
  const visibleH = useMemo(
    () => (heritage?.features ?? []).filter((f) => layers.has(f.properties.type) && conds.has(f.properties.condition)),
    [heritage, layers, conds],
  );
  const heritageSel: HeritageFeature | undefined = useMemo(
    () => heritage?.features.find((f) => f.properties.id === selectedH),
    [heritage, selectedH],
  );

  // Latest selection / zoom for the builders below, without making them rebuild on every change
  const selRef = useRef({ selected, selectedH });
  selRef.current = { selected, selectedH };
  const detailed = zoom >= DETAIL_ZOOM;

  /*
   * Drawing, split so that each change touches only what it must:
   *   data or filter change -> rebuild the jessour dots / heritage dots (once, not on zoom)
   *   zoom                  -> resize the existing dots (no new objects)
   *   pan (detailed view)   -> rebuild only the lettered icons inside the view
   *   selection             -> restyle the previous and the new selected marker
   */
  const jStyle = (id: string, condition: Condition, z: number): Leaflet.CircleMarkerOptions => {
    const sel = id === selRef.current.selected;
    const r = z >= 17 ? 8 : z >= 15 ? 5.5 : z >= 14 ? 4 : z >= 11 ? 3 : 2;
    return {
      radius: sel ? r + 4 : r, weight: sel ? 3 : z >= 15 ? 1.2 : 0.6,
      color: sel ? "#ffffff" : "#1b1915", fillColor: CONDITION_COLOR[condition], fillOpacity: 0.92,
    };
  };
  const hStyle = (id: string, condition: Condition, z: number): Leaflet.CircleMarkerOptions => {
    const sel = id === selRef.current.selectedH;
    const major = isMajor(id);
    return {
      radius: sel ? 7 : major ? (z >= 9 ? 7 : 5.5) : z >= 9 ? 3.5 : 2.6, weight: sel || major ? 2.5 : 1,
      color: sel ? "#ffffff" : "#1b1915", fillColor: CONDITION_COLOR[condition], fillOpacity: 0.95,
    };
  };

  // Jessour dots: rebuilt only when the data or the filters change
  useEffect(() => {
    const L = LRef.current, map = mapRef.current, group = jLayer.current;
    if (!ready || !L || !map || !group) return;
    group.clearLayers();
    jMarkers.current.clear();
    const z = map.getZoom();
    for (const p of visible) {
      const m = L.circleMarker([p.lat, p.lon], { renderer: renderer.current!, ...jStyle(p.id, p.condition, z) });
      m.bindTooltip(`${p.id} · ${CONDITION_LABEL[p.condition]} · priorité ${p.priority.toFixed(0)}`);
      m.on("click", () => { setSelectedH(null); setSelected(p.id); });
      m.addTo(group);
      jMarkers.current.set(p.id, m);
    }
  }, [visible, ready]);

  // Heritage dots (country / region view): rebuilt only when the data or the filters change
  useEffect(() => {
    const L = LRef.current, map = mapRef.current, group = hDots.current;
    if (!ready || !L || !map || !group) return;
    group.clearLayers();
    hMarkers.current.clear();
    const z = map.getZoom();
    for (const f of visibleH) {
      const h = f.properties;
      const dot = L.circleMarker([h.lat, h.lon], { renderer: renderer.current!, ...hStyle(h.id, h.condition, z) });
      dot.on("click", () => { setSelected(null); setSelectedH(h.id); });
      dot.addTo(group);
      hMarkers.current.set(h.id, dot);
    }
    // the dots belong to the country / region view; above DETAIL_ZOOM the lettered icons replace them
    if (z >= DETAIL_ZOOM) map.removeLayer(group);
    else if (!map.hasLayer(group)) group.addTo(map);
  }, [visibleH, ready]);

  // Zoom: resize the existing dots; heritage dots only below the detailed zoom (icons take over above it)
  useEffect(() => {
    const map = mapRef.current;
    if (!ready || !map) return;
    for (const p of visible) jMarkers.current.get(p.id)?.setStyle(jStyle(p.id, p.condition, zoom)); // setStyle also applies the radius
    if (detailed) {
      if (hDots.current && map.hasLayer(hDots.current)) map.removeLayer(hDots.current);
    } else {
      for (const f of visibleH) {
        hMarkers.current.get(f.properties.id)?.setStyle(hStyle(f.properties.id, f.properties.condition, zoom));
      }
      if (hDots.current && !map.hasLayer(hDots.current)) hDots.current.addTo(map);
    }
  }, [zoom, ready]);

  // Selection: restyle only the previous and the new selected markers
  const prevSel = useRef<{ selected: string | null; selectedH: string | null }>({ selected: null, selectedH: null });
  useEffect(() => {
    const map = mapRef.current;
    if (!ready || !map) return;
    const z = map.getZoom();
    const byJ = new Map(visible.map((p) => [p.id, p]));
    for (const id of new Set([prevSel.current.selected, selected])) {
      const p = id ? byJ.get(id) : undefined;
      const m = id ? jMarkers.current.get(id) : undefined;
      if (p && m) { m.setStyle(jStyle(p.id, p.condition, z)); if (id === selected) m.bringToFront(); }
    }
    const byH = new Map(visibleH.map((f) => [f.properties.id, f.properties]));
    for (const id of new Set([prevSel.current.selectedH, selectedH])) {
      const h = id ? byH.get(id) : undefined;
      const m = id ? hMarkers.current.get(id) : undefined;
      if (h && m) { m.setStyle(hStyle(h.id, h.condition, z)); if (id === selectedH) m.bringToFront(); }
    }
    prevSel.current = { selected, selectedH };
  }, [selected, selectedH, ready]);

  // Detailed view: lettered DOM icons (+ aqueduct lines) only for what is inside the view; rebuilt on pan / zoom
  const iconKey = detailed ? `${zoom}:${viewTick}` : "off";
  useEffect(() => {
    const L = LRef.current, map = mapRef.current, group = hIcons.current;
    if (!ready || !L || !map || !group) return;
    group.clearLayers();
    if (!detailed) return;
    const size = zoom >= 16 ? 22 : zoom >= 14 ? 17 : 13;
    const view = map.getBounds().pad(0.2);
    for (const f of visibleH) {
      const h = f.properties;
      const isSel = h.id === selectedH;
      if (!view.contains([h.lat, h.lon]) && !isSel) continue;
      const t = HERITAGE[h.type];
      const fill = CONDITION_COLOR[h.condition];
      const open = () => { setSelected(null); setSelectedH(h.id); };
      if (f.geometry.type === "LineString") {
        const line = L.polyline(f.geometry.coordinates.map(([lo, la]) => [la, lo] as [number, number]), {
          renderer: renderer.current!, color: isSel ? "#ffffff" : fill, weight: zoom >= 15 ? 5 : 3, opacity: 0.95,
        });
        line.on("click", open);
        line.addTo(group);
      }
      const s = (isSel ? size + 8 : size) + (isMajor(h.id) ? 8 : 0);
      const m = L.marker([h.lat, h.lon], {
        icon: L.divIcon({ className: "", html: glyphHtml(t.glyph, fill, s, isSel), iconSize: [s, s], iconAnchor: [s / 2, s / 2] }),
        title: `${t.label} · ${h.name}`,
        zIndexOffset: isSel ? 1000 : isMajor(h.id) ? 500 : 0,
        keyboard: false,
      });
      m.bindTooltip(`${t.label} · ${h.name} · ${CONDITION_LABEL[h.condition]}`);
      m.on("click", open);
      m.addTo(group);
    }
  }, [visibleH, ready, iconKey, selectedH]);

  const loadDetail = useCallback((id: string) => {
    clientGet<JessrDetail>(`/jessour/${id}`)
      .then(setDetail)
      .catch(() => {
        setDetail(null);
        setSelected(null);
      });
  }, []);

  // Selected jessr: details + outline of its dike box + fly to it
  useEffect(() => {
    if (!selected) {
      setDetail(null);
      outline.current?.remove();
      return;
    }
    loadDetail(selected);
  }, [selected, loadDetail]);

  useEffect(() => {
    const L = LRef.current;
    const map = mapRef.current;
    if (!ready || !L || !map || !detail) return;
    map.invalidateSize();
    // phones: the panel sits under the map, bring it into view
    if (window.innerWidth < 1024) document.getElementById("jessr-aside")?.scrollIntoView({ behavior: "smooth", block: "start" });
    outline.current?.remove();
    if (detail.box_lonlat?.length) {
      outline.current = L.polygon(detail.box_lonlat.map(([lo, la]) => [la, lo] as [number, number]), {
        color: "#ffffff", weight: 2, dashArray: "4 4", fill: false,
      }).addTo(map);
    }
    map.flyTo([detail.lat, detail.lon], Math.max(map.getZoom(), 17), { duration: 0.8 });
  }, [detail, ready]);

  // Selected water structure: fly to it
  useEffect(() => {
    const map = mapRef.current;
    if (!ready || !map || !heritageSel) return;
    outline.current?.remove();
    map.invalidateSize();
    if (window.innerWidth < 1024) document.getElementById("jessr-aside")?.scrollIntoView({ behavior: "smooth", block: "start" });
    const target: [number, number] = [heritageSel.properties.lat, heritageSel.properties.lon];
    const zoomTo = Math.max(map.getZoom(), 15);
    // nearby: smooth flight; across the country: instant jump (a long flyTo stalls while tiles load)
    if (map.distance(map.getCenter(), target) < 60_000) map.flyTo(target, zoomTo, { duration: 1.2 });
    else map.setView(target, zoomTo, { animate: false });
  }, [heritageSel, ready]);

  const toggleLayer = (k: LayerKey) =>
    setLayers((s) => {
      const n = new Set(s);
      if (n.has(k)) n.delete(k);
      else n.add(k);
      return n.size ? n : new Set(ALL_LAYERS);
    });

  const toggle = (c: Condition) =>
    setConds((s) => {
      const n = new Set(s);
      if (n.has(c)) n.delete(c);
      else n.add(c);
      return n.size ? n : new Set(ALL);
    });

  return (
    <div className="relative grid lg:h-[calc(100dvh-var(--nav-h))] lg:grid-cols-[1fr_420px]">
      <div className="relative h-[62dvh] lg:h-auto">
        <div ref={box} className="absolute inset-0" role="application" aria-label="Carte satellite des jessour" />
        {(loading || !ready) && (
          <div className="absolute inset-0 grid place-items-center bg-[var(--bg)]/60" role="status">
            <p className="paper-card px-5 py-2 font-semibold">Chargement de la carte…</p>
          </div>
        )}
        {error && (
          <div className="absolute left-1/2 top-4 z-[500] -translate-x-1/2 bg-terracotta px-5 py-2 font-semibold text-white" role="alert">
            {error}
          </div>
        )}
        <div className="pointer-events-none absolute bottom-6 left-4 z-[500] bg-[var(--card)]/95 p-3 text-xs shadow-lg">
          <p className="mb-1 font-bold">Couleur = état de l&apos;ouvrage</p>
          {ALL.map((c) => (
            <p key={c} className="flex items-center gap-2"><span className="h-3 w-3 " style={{ background: CONDITION_COLOR[c] }} />{CONDITION_LABEL[c]}</p>
          ))}
          <p className="mb-1 mt-2 font-bold">Forme = type</p>
          <p className="flex items-center gap-2"><span className="h-3 w-3 border border-ink bg-ink-soft" />Jessr (IA)</p>
          <p className="mt-0.5 max-w-[190px] leading-snug text-soft">
            {HERITAGE_TYPES.map((t) => `${HERITAGE[t].glyph} ${HERITAGE[t].label.toLowerCase()}`).join(" · ")}
          </p>
          {zoom < DETAIL_ZOOM && <p className="mt-1 max-w-[190px] font-semibold">Zoomez pour voir les lettres.</p>}
        </div>
      </div>

      <aside id="jessr-aside" className="scroll-mt-16 border-t border-line bg-[var(--bg)] lg:overflow-hidden lg:border-l lg:border-t-0" aria-label="Filtres et fiche">
        {detail && selected ? (
          <JessrPanel j={detail} onClose={() => setSelected(null)} onReported={() => loadDetail(detail.id)} />
        ) : heritageSel ? (
          <HeritagePanel h={heritageSel.properties} onClose={() => setSelectedH(null)} />
        ) : (
          <div className="space-y-6 p-5">
            <div>
              <h1 className="font-display text-3xl">Patrimoine hydraulique</h1>
              <p className="mt-1 text-sm text-soft">Tunisie · zoomez et cliquez un ouvrage pour ouvrir sa fiche.</p>
              <div className="mt-3 flex flex-wrap gap-2">
                <button type="button" onClick={() => mapRef.current?.flyToBounds(TUNISIA_BOUNDS, { duration: 1.4 })}
                  className="border border-line px-3 py-1.5 text-sm font-bold transition hover:bg-[var(--bg-2)]">
                  Vue Tunisie
                </button>
                <button type="button" onClick={() => mapRef.current?.flyToBounds(ZONE_IA, { duration: 1.6 })}
                  className="bg-ink px-3 py-1.5 text-sm font-bold text-paper transition hover:bg-white">
                  Zone IA · Beni Khedache
                </button>
              </div>
            </div>
            <fieldset>
              <legend className="mb-2 text-sm font-bold">Ouvrages affichés</legend>
              <div className="flex flex-wrap gap-2">
                <button type="button" onClick={() => toggleLayer("jessr")} aria-pressed={layers.has("jessr")}
                  className={`border px-3 py-1.5 text-sm font-semibold transition ${layers.has("jessr") ? "border-[var(--line-strong)] bg-[var(--raised)]" : "border-line opacity-45 hover:opacity-80"}`}>
                  ● Jessour {stats ? `(${int(stats.total)})` : ""}
                </button>
                {HERITAGE_TYPES.map((t) => (
                  <button key={t} type="button" onClick={() => toggleLayer(t)} aria-pressed={layers.has(t)}
                    className={`border px-3 py-1.5 text-sm font-semibold transition ${layers.has(t) ? "border-[var(--line-strong)] bg-[var(--raised)]" : "border-line opacity-45 hover:opacity-80"}`}>
                    <span className="mr-1 inline-grid h-4 w-4 place-items-center bg-paper text-[10px] font-extrabold text-ink">{HERITAGE[t].glyph}</span>
                    {HERITAGE[t].plural} {heritage ? `(${heritage.metadata.counts[t] ?? 0})` : ""}
                  </button>
                ))}
              </div>
              <p className="mt-2 text-xs text-soft">
                ● Jessour détectés par l&apos;IA (zone de Beni Khedache). Autres ouvrages : inventaire indicatif
                (OpenStreetMap, monuments, techniques de chaque région).
              </p>
              {heritage?.metadata.official && heritage.metadata.by_category && (
                <div className="mt-3 bg-[var(--bg-2)] p-3 text-xs">
                  <p className="mb-1 font-bold">Chiffres nationaux</p>
                  {[
                    ["Grands barrages", heritage.metadata.official.grands_barrages, heritage.metadata.by_category.barrage],
                    ["Barrages collinaires", heritage.metadata.official.barrages_collinaires, heritage.metadata.by_category.barrage_c],
                    ["Lacs collinaires", heritage.metadata.official.lacs_collinaires, heritage.metadata.by_category.lac],
                    ["Oasis", heritage.metadata.official.oasis, heritage.metadata.by_category.oasis],
                  ].map(([label, official, mapped]) => (
                    <p key={label as string} className="flex justify-between gap-2 border-b border-line py-1 last:border-0">
                      <span>{label}</span>
                      <span className="font-semibold">{int(official as number)} recensés · {int((mapped as number) ?? 0)} sur la carte</span>
                    </p>
                  ))}
                  <p className="mt-1 text-soft">Rapport national du secteur de l&apos;eau 2022 · ministère de l&apos;Environnement.</p>
                </div>
              )}
            </fieldset>
            <fieldset>
              <legend className="mb-2 text-sm font-bold">Fiabilité de la détection</legend>
              <div className="grid grid-cols-3 gap-1 bg-[var(--bg-2)] p-1">
                {MODES.map((m) => (
                  <button key={m.key} type="button" onClick={() => setMode(m.key)} aria-pressed={mode === m.key}
                    className={`px-2 py-2 text-sm font-bold transition ${mode === m.key ? "bg-ink text-paper" : ""}`}>
                    {m.label}
                  </button>
                ))}
              </div>
              <p className="mt-2 text-xs text-soft">{MODES.find((m) => m.key === mode)!.hint} (validation croisée, digue touchée)</p>
            </fieldset>
            <fieldset>
              <legend className="mb-2 text-sm font-bold">États affichés</legend>
              <div className="flex flex-wrap gap-2">
                {ALL.map((c) => (
                  <button key={c} type="button" onClick={() => toggle(c)} aria-pressed={conds.has(c)}
                    className={`border px-3 py-1.5 text-sm font-semibold transition ${conds.has(c) ? "border-transparent text-white" : "border-line opacity-60"}`}
                    style={conds.has(c) ? { background: CONDITION_COLOR[c] } : undefined}>
                    {CONDITION_LABEL[c]} {stats ? `(${int(stats.byCondition[c])})` : ""}
                  </button>
                ))}
              </div>
            </fieldset>
            {stats && (
              <dl className="grid grid-cols-2 gap-3">
                <div className="bg-ink p-4 text-paper">
                  <dt className="text-xs">Affichés</dt>
                  <dd className="font-display text-3xl">{int(visible.length + visibleH.length)}</dd>
                </div>
                <div className="bg-azure p-4 text-white">
                  <dt className="text-xs">Eau récupérable / an</dt>
                  <dd className="font-display text-xl">{int(stats.recoverable_m3)} m³</dd>
                </div>
              </dl>
            )}
            <p className="text-xs text-soft">
              Les volumes supposent un coefficient de ruissellement de 0,2 (fourchette 0,1 à 0,3) et un impluvium plafonné vers 20 ha par digue.
            </p>
          </div>
        )}
      </aside>
    </div>
  );
}
