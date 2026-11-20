"use client";

import { useEffect, useState } from "react";

const PITCH = new Date("2026-11-20T13:00:00+01:00").getTime(); // Friday 13:00, Tunis

function parts(ms: number) {
  const s = Math.max(0, Math.floor(ms / 1000));
  return { h: Math.floor(s / 3600), m: Math.floor((s % 3600) / 60), s: s % 60 };
}
const pad = (n: number) => String(n).padStart(2, "0");

/** Countdown to the jury pitch (like the reference site's hero timer). */
export function Countdown({ compact = false }: { compact?: boolean }) {
  const [now, setNow] = useState<number | null>(null);
  useEffect(() => {
    setNow(Date.now());
    const t = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(t);
  }, []);
  if (now === null) return <div className={compact ? "h-[44px]" : "h-[74px]"} aria-hidden="true" />;
  const left = PITCH - now;
  if (compact) {
    const t = parts(Math.max(0, left));
    return left <= 0 ? (
      <span className="font-display text-xl text-leaf">Pitch en cours</span>
    ) : (
      <span aria-label={`Pitch dans ${t.h} heures ${t.m} minutes`}>
        <span className="font-display block text-lg tabular-nums sm:text-xl" aria-hidden="true">{pad(t.h)}:{pad(t.m)}:{pad(t.s)}</span>
        <span className="label-mono block text-[10px] text-[var(--muted)]">avant le pitch</span>
      </span>
    );
  }
  if (left <= 0)
    return <p className="font-display text-2xl text-leaf">Le pitch a commencé. Merci de votre écoute.</p>;
  const { h, m, s } = parts(left);
  return (
    <div aria-label={`Pitch dans ${h} heures ${m} minutes`} className="inline-flex items-end gap-4">
      <span className="label-mono text-[12px] text-soft">Pitch devant le jury dans</span>
      <span className="font-display text-4xl tabular-nums" aria-hidden="true">
        {pad(h)}<span className="text-ochre">:</span>{pad(m)}<span className="text-ochre">:</span>{pad(s)}
      </span>
    </div>
  );
}
