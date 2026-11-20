"use client";

import { useEffect, useState } from "react";

type Health = { status: string; kafka: boolean; services: { service: string; up: boolean }[] };

/** Live health of the microservices + Kafka, polled through the gateway. */
export function StatusBadge() {
  const [h, setH] = useState<Health | null>(null);
  const [err, setErr] = useState(false);

  useEffect(() => {
    let alive = true;
    const load = () =>
      fetch("/api/health", { cache: "no-store" })
        .then((r) => r.json())
        .then((d) => alive && (setH(d), setErr(false)))
        .catch(() => alive && setErr(true));
    load();
    const t = setInterval(load, 20000);
    return () => {
      alive = false;
      clearInterval(t);
    };
  }, []);

  const ok = !err && h?.status === "ok";
  const label = err || !h ? "Hors ligne" : ok ? "Services en ligne" : "Service dégradé";
  const detail = h
    ? [...h.services.map((s) => `${s.service}: ${s.up ? "ok" : "hors ligne"}`), `kafka: ${h.kafka ? "ok" : "hors ligne"}`].join(" · ")
    : "Passerelle injoignable";
  return (
    <span
      className="hidden min-h-11 items-center gap-2 border border-line px-3 text-xs font-semibold sm:inline-flex"
      title={detail}
      role="status"
      aria-live="polite"
    >
      <span
        className="h-2 w-2 animate-pulse"
        style={{ background: !h && !err ? "#7a6c58" : ok ? "#2f8f9d" : "#8a3d1d" }}
        aria-hidden="true"
      />
      {label}
    </span>
  );
}
