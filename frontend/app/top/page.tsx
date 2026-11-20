import type { Metadata } from "next";
import Link from "next/link";
import { Reveal } from "@/components/Reveal";
import { serverGet, type TopRow } from "@/lib/api";
import { CONDITION_COLOR, CONDITION_LABEL, fmt, int, km, m3, whyFr } from "@/lib/format";

export const dynamic = "force-dynamic";
export const metadata: Metadata = { title: "Top 10", description: "Les 10 jessour à restaurer en priorité autour de Beni Khedache." };

export default async function TopPage() {
  const top = await serverGet<TopRow[]>("/top?limit=10");
  const total = top?.reduce((s, j) => s + (j.recoverable_m3 || 0), 0) ?? 0;

  return (
    <div className="mx-auto max-w-6xl px-4 py-12 sm:px-6">
      <header className="max-w-3xl">
        <p className="label-mono text-[12px] text-terracotta">Où chaque dinar rapporte le plus d&apos;eau</p>
        <h1 className="font-display mt-4 text-[clamp(2.6rem,5.2vw,4.6rem)]">Les 10 priorités</h1>
        <p className="mt-4 text-lg text-soft">
          Classement par score de priorité : potentiel d&apos;eau (35 %), urgence de l&apos;état (25 %), impact en aval (20 %),
          patrimoine (10 %) et accès (10 %). Les jessour en dégradation passent en tête : ils coûtent le moins à sauver.
        </p>
      </header>

      {!top ? (
        <p className="paper-card mt-10 p-6 text-soft">Le classement est momentanément indisponible.</p>
      ) : (
        <>
          <div className="mt-10 bg-azure p-8 text-white">
            <p className="font-display text-4xl sm:text-5xl">{m3(total)}</p>
            <p className="mt-2">d&apos;eau de pluie recaptée chaque année en restaurant ces 10 ouvrages (estimation centrale).</p>
          </div>
          <ol className="mt-10 grid gap-5">
            {top.map((j, i) => (
              <Reveal as="li" key={j.id} delay={Math.min(i, 5) * 60} className="paper-card grid gap-5 overflow-hidden sm:grid-cols-[180px_1fr_auto]">
                  {/* eslint-disable-next-line @next/next/no-img-element */}
                  <img src={`/api/crops/${j.id}`} alt={`Vue satellite du jessr ${j.id}`} loading="lazy" className="aspect-square h-full w-full object-cover sm:w-[180px]" />
                  <div className="p-5 sm:py-6 sm:pl-0">
                    <div className="flex flex-wrap items-center gap-3">
                      <span className="font-display text-4xl text-sand">#{j.position}</span>
                      <h2 className="font-display text-2xl">{j.id}</h2>
                      <span className="px-3 py-1 text-xs font-bold text-white" style={{ background: CONDITION_COLOR[j.condition] }}>{CONDITION_LABEL[j.condition]}</span>
                    </div>
                    <p className="mt-2 text-soft">{whyFr(j.why)}</p>
                    <p className="mt-3 text-sm">
                      <strong>{m3(j.volume_m3)}</strong> / an ({int(j.volume_lo)} à {int(j.volume_hi)}) · village à {km(j.dist_village_m)} · route à {km(j.dist_road_m)}
                      {j.reports_count > 0 && <> · <span className="font-semibold text-leaf">{j.reports_count} signalement(s)</span></>}
                    </p>
                  </div>
                  <div className="flex items-center gap-4 p-5 sm:flex-col sm:justify-center sm:pr-8">
                    <p className="text-center"><span className="font-display text-4xl">{fmt(j.priority, 1)}</span><span className="block text-xs text-soft">/ 100</span></p>
                    <Link href={`/carte?j=${j.id}`} className="bg-water px-4 py-2 text-sm font-bold text-white transition hover:bg-water-hover">Voir sur la carte</Link>
                  </div>
              </Reveal>
            ))}
          </ol>
          <p className="mt-6 text-sm text-soft">
            Plusieurs priorités voisines se trouvent sur le même oued : restaurer la chaîne de digues ensemble multiplie l&apos;effet.
          </p>
        </>
      )}
    </div>
  );
}
