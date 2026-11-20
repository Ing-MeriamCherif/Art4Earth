"use client";

import { useEffect, useRef, useState } from "react";
import { MODES } from "@/lib/api";

type Det = { x0: number; y0: number; x1: number; y1: number; confidence: number };
type Job = { id: string; status: "queued" | "done" | "failed"; detections?: Det[]; width?: number; height?: number; inferenceMs?: number; model?: string; error?: string; filename?: string; createdAt?: string };

const MAX_BYTES = 680 * 1024;
const DEMOS = [
  { src: "/demo/r009_c003.jpg", label: "Vallée non étiquetée n° 1" },
  { src: "/demo/r026_c008.jpg", label: "Vallée non étiquetée n° 2" },
];

/** Re-encode in the browser so uploads stay under the Kafka message budget. */
async function shrink(file: Blob): Promise<Blob> {
  if (file.size <= MAX_BYTES && /image\/(jpeg|png|webp)/.test(file.type)) return file;
  const bmp = await createImageBitmap(file);
  const k = Math.min(1, 1600 / Math.max(bmp.width, bmp.height));
  const c = document.createElement("canvas");
  c.width = Math.round(bmp.width * k);
  c.height = Math.round(bmp.height * k);
  c.getContext("2d")!.drawImage(bmp, 0, 0, c.width, c.height);
  for (let q = 0.9; q >= 0.5; q -= 0.1) {
    const out = await new Promise<Blob>((r) => c.toBlob((b) => r(b!), "image/jpeg", q));
    if (out.size <= MAX_BYTES) return out;
  }
  throw new Error("Image trop lourde même après compression.");
}

export function AnalyseUploader() {
  const [file, setFile] = useState<Blob | null>(null);
  const [name, setName] = useState("");
  const [preview, setPreview] = useState<string | null>(null);
  const [mode, setMode] = useState(0.08);
  const [job, setJob] = useState<Job | null>(null);
  const [phase, setPhase] = useState<"idle" | "sending" | "waiting" | "done" | "error">("idle");
  const [msg, setMsg] = useState("");
  const [recent, setRecent] = useState<Job[]>([]);
  const canvas = useRef<HTMLCanvasElement>(null);
  const drop = useRef<HTMLLabelElement>(null);

  const loadRecent = () => fetch("/api/analyses?limit=5").then((r) => (r.ok ? r.json() : [])).then(setRecent).catch(() => undefined);
  useEffect(() => { loadRecent(); }, []);

  async function choose(f: Blob, label: string) {
    setJob(null); setPhase("idle"); setMsg("");
    try {
      const small = await shrink(f);
      setFile(small); setName(label);
      setPreview((p) => { if (p) URL.revokeObjectURL(p); return URL.createObjectURL(small); });
    } catch (e) {
      setPhase("error"); setMsg((e as Error).message);
    }
  }

  async function analyse() {
    if (!file) return;
    setPhase("sending"); setMsg("");
    try {
      const fd = new FormData();
      fd.append("image", file, name.endsWith(".jpg") || name.endsWith(".png") ? name : `${name || "image"}.jpg`);
      const res = await fetch(`/api/analyses?conf=${mode}`, { method: "POST", body: fd });
      const body = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(body?.message ?? `Erreur ${res.status}`);
      setPhase("waiting");
      const t0 = Date.now();
      while (Date.now() - t0 < 90_000) {
        await new Promise((r) => setTimeout(r, 900));
        const r = await fetch(`/api/analyses/${body.jobId}`);
        if (r.status === 404) continue; // the job record is written by an async consumer
        const j: Job = await r.json();
        if (j.status !== "queued") {
          setJob(j); setPhase(j.status === "done" ? "done" : "error");
          if (j.status === "failed") setMsg(j.error ?? "Analyse impossible");
          loadRecent();
          return;
        }
      }
      throw new Error("Le service d'analyse ne répond pas, réessayez.");
    } catch (e) {
      setPhase("error"); setMsg((e as Error).message);
    }
  }

  // Draw the image with the detected dikes
  useEffect(() => {
    if (!preview || !canvas.current) return;
    const img = new Image();
    img.onload = () => {
      const c = canvas.current!;
      c.width = img.naturalWidth; c.height = img.naturalHeight;
      const g = c.getContext("2d")!;
      g.drawImage(img, 0, 0);
      if (!job?.detections || !job.width) return;
      const sx = img.naturalWidth / job.width, sy = img.naturalHeight / (job.height ?? job.width);
      g.lineWidth = Math.max(2, img.naturalWidth / 260);
      g.font = `700 ${Math.max(12, img.naturalWidth / 45)}px system-ui`;
      job.detections.forEach((d, i) => {
        const col = d.confidence >= 0.2 ? "#2f8f9d" : d.confidence >= 0.13 ? "#b4532a" : "#8a3d1d";
        g.strokeStyle = col; g.fillStyle = col;
        g.strokeRect(d.x0 * sx, d.y0 * sy, (d.x1 - d.x0) * sx, (d.y1 - d.y0) * sy);
        if (d.confidence < 0.13) return;
        const label = `${i + 1} · ${Math.round(d.confidence * 100)}%`;
        const w = g.measureText(label).width + 8;
        g.fillRect(d.x0 * sx, Math.max(0, d.y0 * sy - 20), w, 20);
        g.fillStyle = "#fff"; g.fillText(label, d.x0 * sx + 4, Math.max(14, d.y0 * sy - 5));
      });
    };
    img.src = preview;
  }, [preview, job]);

  return (
    <div className="grid gap-8 lg:grid-cols-[1fr_360px]">
      <div>
        <label
          ref={drop}
          className="paper-card flex min-h-[320px] cursor-pointer flex-col items-center justify-center gap-3 border-2 border-dashed border-line p-6 text-center"
          onDragOver={(e) => { e.preventDefault(); drop.current?.classList.add("ring-2"); }}
          onDragLeave={() => drop.current?.classList.remove("ring-2")}
          onDrop={(e) => { e.preventDefault(); drop.current?.classList.remove("ring-2"); const f = e.dataTransfer.files[0]; if (f) choose(f, f.name); }}
        >
          <input type="file" accept="image/jpeg,image/png,image/webp" className="sr-only"
            onChange={(e) => { const f = e.target.files?.[0]; if (f) choose(f, f.name); }} />
          {preview ? (
            <canvas ref={canvas} className="max-h-[70dvh] w-full object-contain" aria-label="Image analysée avec les digues détectées" />
          ) : (
            <>
              <p className="font-display text-2xl">Déposez une image aérienne</p>
              <p className="text-soft">ou cliquez pour choisir (JPEG, PNG, WebP · idéalement ~0,5 m par pixel)</p>
            </>
          )}
        </label>
        <div className="mt-4 flex flex-wrap gap-2">
          <span className="text-sm text-soft">Ou essayez :</span>
          {DEMOS.map((d) => (
            <button key={d.src} type="button" className="border border-line px-3 py-1.5 text-sm font-semibold"
              onClick={async () => choose(await (await fetch(d.src)).blob(), d.src.split("/").pop()!)}>
              {d.label}
            </button>
          ))}
        </div>
      </div>

      <div className="space-y-5">
        <fieldset>
          <legend className="mb-2 text-sm font-bold">Seuil de confiance</legend>
          <div className="grid grid-cols-3 gap-1 bg-[var(--bg-2)] p-1">
            {MODES.map((m) => (
              <button key={m.key} type="button" aria-pressed={mode === m.minConf} onClick={() => setMode(m.minConf)}
                className={`px-2 py-2 text-sm font-bold ${mode === m.minConf ? "bg-ink text-paper" : ""}`}>{m.label}</button>
            ))}
          </div>
        </fieldset>
        <button type="button" onClick={analyse} disabled={!file || phase === "sending" || phase === "waiting"}
          className="w-full bg-terracotta py-3 font-bold text-white transition hover:bg-brick disabled:opacity-50">
          {phase === "sending" ? "Envoi…" : phase === "waiting" ? "Analyse en cours…" : "Analyser l'image"}
        </button>
        <div role="status" aria-live="polite" className="min-h-6 text-sm">
          {phase === "waiting" && <p className="text-soft">Image publiée sur Kafka, le service vision la traite…</p>}
          {phase === "error" && <p className="font-semibold text-terracotta">{msg}</p>}
          {phase === "done" && job && (
            <div className="paper-card p-4">
              <p className="font-display text-3xl">{job.detections?.length ?? 0} jessr</p>
              <p className="text-soft">détectés en {job.inferenceMs} ms · {job.model}</p>
              <p className="mt-2 text-xs text-soft">Eau ≥ 20 %, argile ≥ 13 %, argile foncée ≥ 8 % de confiance.</p>
            </div>
          )}
        </div>
        {recent.length > 0 && (
          <section aria-labelledby="recent-t">
            <h2 id="recent-t" className="mb-2 text-sm font-bold">Analyses récentes</h2>
            <ul className="space-y-1 text-sm">
              {recent.map((r) => (
                <li key={r.id} className="flex justify-between gap-2 border-b border-line py-1.5">
                  <span className="truncate">{r.filename ?? r.id.slice(0, 8)}</span>
                  <span className={r.status === "done" ? "text-leaf" : r.status === "failed" ? "text-terracotta" : "text-soft"}>{r.status}</span>
                </li>
              ))}
            </ul>
          </section>
        )}
      </div>
    </div>
  );
}
