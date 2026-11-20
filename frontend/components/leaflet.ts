import type * as Leaflet from "leaflet";

export const ZONE_CENTER: [number, number] = [33.245, 10.195];

/** Loads Leaflet on the client only (it touches window at import time). */
export async function loadLeaflet(): Promise<typeof Leaflet> {
  const L = (await import("leaflet")).default;
  return L;
}

const IMAGERY = "https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer";
const LABELS = "https://server.arcgisonline.com/ArcGIS/rest/services/Reference/World_Boundaries_and_Places/MapServer";
const MAX_ZOOM = 19;
/** Deepest level with real imagery in most of Tunisia (zoom 19 is often the grey "Map data not yet available" tile). */
const DEFAULT_NATIVE = 18;

/** Tile column / row containing a point at a zoom level (Web Mercator). */
function tileXY(lat: number, lon: number, z: number) {
  const n = 2 ** z;
  const r = (lat * Math.PI) / 180;
  return { x: Math.floor(((lon + 180) / 360) * n), y: Math.floor(((1 - Math.log(Math.tan(r) + 1 / Math.cos(r)) / Math.PI) / 2) * n) };
}

/** Esri's tile map says whether a real image tile exists at (z, point). */
async function hasImagery(lat: number, lon: number, z: number): Promise<boolean> {
  const { x, y } = tileXY(lat, lon, z);
  const res = await fetch(`${IMAGERY}/tilemap/${z}/${y}/${x}/1/1?f=json`, { cache: "force-cache" });
  if (!res.ok) throw new Error(String(res.status));
  const d = (await res.json()) as { data?: number[] };
  return d.data?.[0] === 1;
}

/** Deepest real imagery level per ~1 km cell (shared by every map on the page). */
const depthCache = new Map<string, number>();

async function deepestImagery(lat: number, lon: number): Promise<number> {
  const key = `${lat.toFixed(2)},${lon.toFixed(2)}`;
  const known = depthCache.get(key);
  if (known !== undefined) return known;
  const levels = [19, 18, 17, 16, 15];
  // one round trip: ask all levels at once, keep the deepest that has real tiles
  const answers = await Promise.all(levels.map((z) => hasImagery(lat, lon, z).catch(() => z <= DEFAULT_NATIVE)));
  const depth = levels.find((_, i) => answers[i]) ?? 14;
  depthCache.set(key, depth);
  return depth;
}

/**
 * Esri World Imagery + place labels: the same imagery the model was run on.
 * Imagery depth varies by place, so the layer asks Esri's tile map how deep real tiles go at the centre of the
 * view and never requests a level that would return the grey "Map data not yet available" placeholder: past
 * that level, Leaflet enlarges the sharpest real tile instead (maxNativeZoom).
 * Tiles load once a zoom gesture ends (not at every animation step), which keeps zooming smooth.
 */
export function satellite(L: typeof Leaflet, map: Leaflet.Map) {
  const imagery = L.tileLayer(`${IMAGERY}/tile/{z}/{y}/{x}`, {
    maxZoom: MAX_ZOOM,
    maxNativeZoom: DEFAULT_NATIVE,
    updateWhenZooming: false,
    keepBuffer: 3,
    attribution: "Imagerie © Esri, Maxar, Earthstar Geographics",
  }).addTo(map);
  L.tileLayer(`${LABELS}/tile/{z}/{y}/{x}`, {
    maxZoom: MAX_ZOOM,
    maxNativeZoom: DEFAULT_NATIVE,
    updateWhenZooming: false,
    opacity: 0.85,
  }).addTo(map);

  let request = 0;
  let timer: ReturnType<typeof setTimeout> | undefined;
  const adapt = async () => {
    if (map.getZoom() < 15) return; // below 15 every place has imagery
    const id = ++request;
    const c = map.getCenter();
    const depth = await deepestImagery(c.lat, c.lng);
    if (id !== request || !map.hasLayer(imagery) || imagery.options.maxNativeZoom === depth) return;
    imagery.options.maxNativeZoom = depth;
    // Leaflet recomputes the tile level from maxNativeZoom on its view reset (private but stable since 1.0)
    (imagery as unknown as { _resetView: () => void })._resetView();
  };
  const schedule = () => {
    clearTimeout(timer);
    timer = setTimeout(adapt, 200);
  };
  map.on("moveend", schedule);
  map.on("unload", () => clearTimeout(timer));
  schedule();
  return imagery;
}
