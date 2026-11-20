import type { Metadata } from "next";
import { CircuitView } from "@/components/CircuitView";
import { serverGet, type Circuit } from "@/lib/api";

export const dynamic = "force-dynamic";
export const metadata: Metadata = { title: "Circuit", description: "Un circuit de randonnée à travers les jessour vivants de Beni Khedache." };

export default async function CircuitPage() {
  const circuit = await serverGet<Circuit>("/circuit");
  return (
    <div className="mx-auto max-w-7xl px-4 py-12 sm:px-6">
      <header className="max-w-3xl">
        <p className="label-mono text-[12px] text-leaf">Tourisme durable</p>
        <h1 className="font-display mt-4 text-[clamp(2.6rem,5.2vw,4.6rem)]">Le circuit des jessour vivants</h1>
        <p className="mt-4 text-lg text-soft">
          Huit jessour fonctionnels, choisis pour la fiabilité de leur détection, leur proximité avec le patrimoine et leur accès,
          reliés depuis Beni Khedache. Un revenu pour les familles qui entretiennent les terrasses.
        </p>
      </header>
      <div className="mt-10">
        {circuit?.stops.length ? <CircuitView circuit={circuit} /> : <p className="paper-card p-6 text-soft">Le circuit est momentanément indisponible.</p>}
      </div>
    </div>
  );
}
