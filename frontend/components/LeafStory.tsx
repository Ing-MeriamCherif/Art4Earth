"use client";

import { FallingLeaves } from "falling-leaves/react";
import Link from "next/link";
import { useEffect, useMemo, useRef, useState } from "react";

/**
 * Hero "film". Two leaf layers:
 *  - ambient: the `falling-leaves` package (canvas), olive / earth palette, fades out as you scroll;
 *  - story: 44 leaves (DOM + rAF) that leave their fall and gather into a water drop, then the drop lights up.
 * prefers-reduced-motion: the drop is shown formed and nothing moves (the package also stays still).
 */

const PALETTE = ["#5f6b33", "#7d8a45", "#b4532a", "#8a3d1d", "#2f8f9d", "#267783", "#a48a5c", "#c98a4b"];
const AMBIENT = ["#5f6b33", "#7d8a45", "#9aa36a", "#b4532a", "#c98a4b", "#a48a5c"];
const SHAPES = [
  "M0,-22 C13,-11 13,11 0,22 C-13,11 -13,-11 0,-22Z", // olive leaf
  "M0,-24 C17,-14 11,12 0,24 C-9,10 -15,-12 0,-24Z", // asymmetric leaf
  "M0,-18 C16,-18 18,6 0,20 C-18,6 -16,-18 0,-18Z", // round leaf
  "M0,-26 C7,-12 7,12 0,26 C-7,12 -7,-12 0,-26Z", // long blade
];
const N = 44;
/** Same teardrop the leaves follow: x = 0.82·sin t·sin(t/2) (× W), y = -cos t (× H/2). */
const DROP_PATH =
  Array.from({ length: 121 }, (_, i) => {
    const t = (i / 120) * Math.PI * 2;
    return `${i ? "L" : "M"}${(Math.sin(t) * Math.sin(t / 2) * 0.82).toFixed(4)},${(-Math.cos(t)).toFixed(4)}`;
  }).join("") + "Z";

type Leaf = {
  shape: number; color: string; size: number; vein: boolean;
  x0: number; y0: number; speed: number; sway: number; swayF: number; spin: number; rot0: number;
  tx: number; ty: number; trot: number; delay: number;
};

function rand(seed: number) {
  let s = seed; // deterministic: server and client agree on the first paint
  return () => ((s = (s * 16807) % 2147483647) - 1) / 2147483646;
}

function buildLeaves(): Leaf[] {
  const r = rand(20261119);
  return Array.from({ length: N }, (_, i) => {
    // teardrop outline: x = sin t · sin(t/2), y = -cos t (tip on top)
    const t = (i / N) * Math.PI * 2 + 0.0001;
    const tx = Math.sin(t) * Math.sin(t / 2) * 0.82;
    const ty = -Math.cos(t);
    const dx = Math.cos(t) * Math.sin(t / 2) + 0.5 * Math.sin(t) * Math.cos(t / 2);
    const trot = (Math.atan2(Math.sin(t), dx) * 180) / Math.PI + 90;
    return {
      shape: Math.floor(r() * SHAPES.length), color: PALETTE[Math.floor(r() * PALETTE.length)],
      size: 0.8 + r() * 0.9, vein: r() > 0.35,
      x0: r(), y0: r(), speed: 0.05 + r() * 0.07, sway: 0.02 + r() * 0.05, swayF: 0.4 + r() * 0.9,
      spin: (r() - 0.5) * 70, rot0: r() * 360, tx, ty, trot, delay: (i / N) * 0.22,
    };
  });
}

const ease = (x: number) => (x < 0.5 ? 4 * x * x * x : 1 - Math.pow(-2 * x + 2, 3) / 2);
const clamp = (x: number) => Math.min(1, Math.max(0, x));

export function LeafStory({ total, recoverable }: { total: number | null; recoverable: number | null }) {
  const section = useRef<HTMLElement>(null);
  const els = useRef<(SVGSVGElement | null)[]>([]);
  const ambient = useRef<HTMLDivElement>(null);
  const drop = useRef<SVGSVGElement>(null);
  const statRef = useRef<HTMLDivElement>(null);
  const leaves = useMemo(buildLeaves, []);
  const [phase, setPhase] = useState(0); // 0 intro, 1 gathering, 2 drop formed

  useEffect(() => {
    const sec = section.current;
    if (!sec) return;
    const reduced = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    let raf = 0;
    let visible = true;
    let lastPhase = -1;
    const t0 = performance.now();

    const frame = (now: number) => {
      const rect = sec.getBoundingClientRect();
      const vw = window.innerWidth;
      const vh = window.innerHeight;
      const p = reduced ? 1 : clamp(-rect.top / Math.max(rect.height - vh, 1));
      const t = (now - t0) / 1000;
      const mobile = vw < 900;
      const cx = mobile ? vw * 0.5 : vw * 0.72;
      const cy = vh * (mobile ? 0.58 : 0.55);
      const H = Math.min(vh * (mobile ? 0.48 : 0.64), 560);
      const W = H * 0.62;
      if (statRef.current) {
        statRef.current.style.left = `${cx}px`;
        statRef.current.style.top = `${cy + H * 0.2}px`;
      }
      if (drop.current) {
        const k = ease(clamp((p - 0.62) / 0.25));
        drop.current.style.left = `${cx}px`;
        drop.current.style.top = `${cy}px`;
        drop.current.style.width = `${W * 2}px`;   // viewBox x: [-1, 1] in units of W
        drop.current.style.height = `${H * 1.1}px`; // viewBox y: [-1.1, 1.1] in units of H/2
        drop.current.style.opacity = String(k);
        drop.current.style.transform = `translate(-50%, -50%) scale(${0.92 + 0.08 * k})`;
      }
      if (ambient.current) ambient.current.style.opacity = String(1 - ease(clamp((p - 0.05) / 0.45)));
      for (let i = 0; i < leaves.length; i++) {
        const L = leaves[i];
        const el = els.current[i];
        if (!el) continue;
        const fy = ((L.y0 * (vh + 240) + t * L.speed * vh) % (vh + 240)) - 120;
        const fx = (mobile ? L.x0 : 0.5 + L.x0 * 0.5) * vw + Math.sin(t * L.swayF + i) * L.sway * vw;
        const frot = L.rot0 + t * L.spin;
        const e = ease(clamp((p - 0.08 - L.delay) / 0.5));
        const x = fx + (cx + L.tx * W - fx) * e;
        const y = fy + (cy + L.ty * (H / 2) - fy) * e;
        const rot = frot + (L.trot - frot) * e;
        const s = L.size * (H / 520) * (1 + 0.15 * (1 - e));
        el.style.transform = `translate3d(${x}px, ${y}px, 0) translate(-50%, -50%) rotate(${rot}deg) scale(${s})`;
        if (mobile) el.style.opacity = String(0.3 + 0.7 * e);
      }
      const ph = p < 0.12 ? 0 : p < 0.7 ? 1 : 2;
      if (ph !== lastPhase) {
        lastPhase = ph;
        setPhase(ph);
      }
      if (visible && !reduced) raf = requestAnimationFrame(frame);
    };

    const io = new IntersectionObserver(([entry]) => {
      visible = entry.isIntersecting;
      cancelAnimationFrame(raf);
      if (visible) raf = requestAnimationFrame(frame);
    });
    io.observe(sec);
    raf = requestAnimationFrame(frame);
    const onResize = () => requestAnimationFrame(frame);
    window.addEventListener("resize", onResize);
    return () => {
      io.disconnect();
      cancelAnimationFrame(raf);
      window.removeEventListener("resize", onResize);
    };
  }, [leaves]);

  return (
    <section ref={section} aria-labelledby="hero-title" className="relative -mt-[var(--nav-h)] h-[260vh]">
      <div className="sticky top-0 h-dvh overflow-hidden">
        {/* ambient falling leaves (npm: falling-leaves) */}
        <div ref={ambient} aria-hidden="true" className="pointer-events-none absolute inset-0 z-0 transition-opacity">
          <FallingLeaves count={26} shapes={["oval", "birch"]} colors={AMBIENT} size={[10, 22]} speed={[0.4, 1.1]}
            wind={[-0.2, 0.5]} opacity={0.55} />
        </div>

        {/* the drop's glowing rim, revealed once the leaves have gathered */}
        <svg ref={drop} aria-hidden="true" viewBox="-1 -1.1 2 2.2" preserveAspectRatio="none" className="pointer-events-none absolute left-0 top-0 z-0 opacity-0" style={{ overflow: "visible" }}>
          <path d={DROP_PATH} fill="#84d8ff" fillOpacity=".22" stroke="#2f8f9d" strokeOpacity=".7" strokeWidth="1.5" vectorEffect="non-scaling-stroke" />
        </svg>

        {/* story leaves that form the drop */}
        <div aria-hidden="true" className="pointer-events-none absolute inset-0 z-[1]">
          {leaves.map((L, i) => (
            <svg key={i} ref={(el) => { els.current[i] = el; }} width="48" height="56" viewBox="-24 -28 48 56"
              className="absolute left-0 top-0 will-change-transform" style={{ transform: "translate3d(-200px,-200px,0)" }}>
              <path d={SHAPES[L.shape]} fill={L.color} />
              {L.vein && <path d="M0,-18 L0,18" stroke="rgb(27 23 18 / .45)" strokeWidth="1.3" />}
            </svg>
          ))}
        </div>

        <div className="relative z-10 mx-auto flex h-full max-w-7xl flex-col justify-center px-4 pt-[var(--nav-h)] sm:px-6">
          <div className={`max-w-2xl transition-opacity duration-700 ${phase === 2 ? "opacity-0 lg:opacity-100" : "opacity-100"}`}>
            <p className="label-mono flex items-center gap-2 text-[12px] text-clay">
              <span className="h-2 w-2 rounded-[2px] bg-clay" aria-hidden="true" /> Hackathon Art4Earth · Beni Khedache, Médenine
            </p>
            <h1 id="hero-title" className="font-display mt-5 text-[clamp(2.6rem,5.6vw,5rem)] lg:w-[min(48vw,820px)]">
              Chaque goutte <span className="block text-water">a une mémoire.</span>
            </h1>
            <p className="mt-6 max-w-xl text-lg text-soft">
              Les jessour retiennent la pluie du désert depuis des siècles. Notre IA les retrouve sur les images satellite,
              mesure leur état et montre lesquels restaurer en premier.
            </p>

            <div className="mt-8 flex flex-wrap gap-3">
              <Link href="/carte" className="btn-arrow inline-flex min-h-12 items-center gap-2.5 bg-water px-6 font-semibold text-white hover:bg-water-hover">
                Explorer la carte <span className="arrow" aria-hidden="true">→</span>
              </Link>
              <Link href="/top" className="inline-flex min-h-12 items-center border border-[var(--line-strong)] bg-[var(--card)] px-6 font-semibold hover:bg-[var(--raised)]">
                Les 10 priorités
              </Link>
            </div>
          </div>

          <div ref={statRef}
            className={`pointer-events-none absolute z-10 w-60 -translate-x-1/2 -translate-y-1/2 text-center transition-[opacity,transform] duration-700 ${phase === 2 ? "opacity-100" : "translate-y-2 opacity-0"}`}
            aria-live="polite">
            <p className="font-display text-6xl text-water">{total != null ? total.toLocaleString("fr-FR").replace(/\u202f/g, "\u00a0") : "…"}</p>
            <p className="mt-1 font-semibold leading-tight">jessour retrouvés par l&apos;IA</p>
            {recoverable != null && (
              <p className="mt-1 text-xs text-soft">
                jusqu&apos;à {(recoverable / 1e6).toLocaleString("fr-FR", { maximumFractionDigits: 1 })} millions de m³ de pluie à recapter par an
              </p>
            )}
          </div>

          <p className={`absolute bottom-7 left-1/2 flex -translate-x-1/2 items-center gap-3 text-sm font-medium text-soft transition-opacity ${phase === 0 ? "opacity-100" : "opacity-0"}`}>
            <span className="animate-drip inline-block h-6 w-px bg-clay" aria-hidden="true" /> Faites défiler, les feuilles deviennent une goutte
          </p>
        </div>
      </div>
    </section>
  );
}
