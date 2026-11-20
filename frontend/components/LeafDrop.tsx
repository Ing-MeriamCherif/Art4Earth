/**
 * A water drop made of leaves (the project's mark, large). Pure SVG + CSS:
 * on hover each leaf drifts outward from the drop's centre and tilts a little (globals.css, .leaf-drop),
 * then settles back when the pointer leaves. Layout is computed once, deterministically, so the server
 * and the browser render the same leaves (no hydration mismatch).
 */

const SHAPES = [
  "M0,-10 C6,-5 6,5 0,10 C-6,5 -6,-5 0,-10Z", // olive leaf
  "M0,-11 C8,-6 5,6 0,11 C-4,5 -7,-5 0,-11Z", // asymmetric leaf
  "M0,-12 C3.5,-6 3.5,6 0,12 C-3.5,6 -3.5,-6 0,-12Z", // long blade
];
// outer rings: water; inner rings: the terraces the water feeds (greens), a few clay accents
const WATER = ["#2f8f9d", "#267783", "#5eaed8", "#3c9fc0"];
const LIFE = ["#5f6b33", "#7d8a45", "#9aa36a", "#2f8f9d"];
const CLAY = ["#b4532a", "#c98a4b"];

function rand(seed: number) {
  let s = seed;
  return () => ((s = (s * 16807) % 2147483647) - 1) / 2147483646;
}

/** Teardrop outline (same curve as the home hero): x = 0.82·sin t·sin(t/2), y = −cos t; point up. */
const drop = (t: number) => ({ x: Math.sin(t) * Math.sin(t / 2) * 0.82, y: -Math.cos(t) });
/** Visual centre of the drop's body (lower than the middle: the drop is heavy at the bottom). */
const CY = 0.32;
const W = 150, H = 175; // half width / half height in SVG units

type Leaf = { x: number; y: number; rot: number; s: number; shape: number; color: string; dx: number; dy: number; tilt: number; d: number; vein: boolean };

const LEAVES: Leaf[] = (() => {
  const r = rand(11);
  const out: Leaf[] = [];
  const rings = [1, 0.84, 0.68, 0.52, 0.36, 0.2];
  rings.forEach((k, ring) => {
    const n = Math.max(3, Math.round(34 * k));
    for (let i = 0; i < n; i++) {
      const t = ((i + (ring % 2) * 0.5) / n) * Math.PI * 2 + 0.0001;
      const p = drop(t);
      // scale the outline towards the body centre for inner rings
      const x = p.x * k * W;
      const y = (CY + (p.y - CY) * k) * H;
      const q = drop(t + 0.01);
      const tangent = (Math.atan2((CY + (q.y - CY) * k) * H - y, q.x * k * W - x) * 180) / Math.PI;
      const rot = ring < 2 ? tangent + 90 + (r() - 0.5) * 18 : r() * 360;
      // outward direction from the body centre: further leaves move further
      const vx = x, vy = y - CY * H, len = Math.hypot(vx, vy) || 1;
      const push = 7 + 13 * k + r() * 5;
      const palette = ring < 2 ? WATER : r() < 0.15 ? CLAY : LIFE;
      out.push({
        x, y, rot, s: 1.55 - ring * 0.12 + r() * 0.25, shape: Math.floor(r() * SHAPES.length),
        color: palette[Math.floor(r() * palette.length)], dx: (vx / len) * push, dy: (vy / len) * push,
        tilt: (r() - 0.5) * 50, d: Math.round(r() * 120), vein: r() < 0.55,
      });
    }
  });
  // the tip: one leaf pointing up
  out.push({ x: 0, y: -H + 14, rot: 0, s: 1.5, shape: 2, color: WATER[0], dx: 0, dy: -16, tilt: 0, d: 0, vein: true });
  return out;
})();

export function LeafDrop({ className = "" }: { className?: string }) {
  return (
    <div className={`leaf-drop-wrap ${className}`}>
    <svg viewBox={`${-W - 40} ${-H - 40} ${2 * W + 80} ${2 * H + 80}`} className="leaf-drop block h-auto w-full" aria-hidden="true">
      {/* water halo, brightens when the leaves open */}
      <path className="leaf-drop-halo"
        d={Array.from({ length: 121 }, (_, i) => {
          const p = drop((i / 120) * Math.PI * 2);
          return `${i ? "L" : "M"}${(p.x * W * 0.96).toFixed(1)},${(p.y * H * 0.96).toFixed(1)}`;
        }).join("") + "Z"} />
      {LEAVES.map((L, i) => (
        <g key={i} className="leaf-shift"
          style={{ ["--dx" as string]: `${L.dx.toFixed(1)}px`, ["--dy" as string]: `${L.dy.toFixed(1)}px`, ["--d" as string]: `${L.d}ms` }}>
          <g transform={`translate(${L.x.toFixed(1)} ${L.y.toFixed(1)}) rotate(${L.rot.toFixed(0)}) scale(${L.s.toFixed(2)})`}>
            <g className="leaf-tilt" style={{ ["--tilt" as string]: `${L.tilt.toFixed(0)}deg`, ["--d" as string]: `${L.d}ms` }}>
              <path d={SHAPES[L.shape]} fill={L.color} />
              {L.vein && <path d="M0,-8 L0,8" stroke="rgb(27 23 18 / .35)" strokeWidth="0.8" />}
            </g>
          </g>
        </g>
      ))}
    </svg>
    </div>
  );
}
