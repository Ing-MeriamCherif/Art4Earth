import Link from "next/link";
import { ChapterNav } from "@/components/ChapterNav";
import { Gallery } from "@/components/Gallery";
import { JessrDiagram } from "@/components/JessrDiagram";
import { LeafStory } from "@/components/LeafStory";
import { CountUp, Reveal } from "@/components/Reveal";
import { serverGet, type Stats, type TopRow } from "@/lib/api";
import { CONDITION_COLOR, int } from "@/lib/format";

const PLURAL = { working: "fonctionnels", degrading: "en dégradation", abandoned: "abandonnés" } as const;

export const dynamic = "force-dynamic";

const CHAPTERS = [
  { id: "constat", label: "Le constat", accent: "var(--color-terracotta)" },
  { id: "jessour", label: "Les jessour", accent: "var(--color-leaf)" },
  { id: "ia", label: "L'IA", accent: "var(--color-violet)" },
  { id: "chiffres", label: "Les chiffres", accent: "var(--color-azure)" },
  { id: "souvenirs", label: "Souvenirs", accent: "var(--color-ochre)" },
  { id: "etapes", label: "Trois étapes", accent: "var(--color-leaf)" },
];

function Chapter({ id, n, title, children }: { id: string; n: number; title: React.ReactNode; children: React.ReactNode }) {
  const c = CHAPTERS.find((x) => x.id === id)!;
  return (
    <section id={id} aria-labelledby={`${id}-t`} className="chapter-band scroll-mt-24 py-28" style={{ ["--accent" as string]: c.accent }}>
      <div className="mx-auto max-w-7xl px-4 sm:px-6">
        <Reveal>
          <p className="flex items-center gap-3 text-[13px] label-mono text-[12px] text-soft">
            <span className="accent-dot" aria-hidden="true" /> {String(n).padStart(2, "0")} · {c.label}
          </p>
          <h2 id={`${id}-t`} className="font-display mt-4 max-w-4xl text-[clamp(2rem,4vw,3.3rem)]">{title}</h2>
        </Reveal>
        <div className="mt-12">{children}</div>
      </div>
    </section>
  );
}

export default async function Home() {
  const [stats, top] = await Promise.all([serverGet<Stats>("/stats"), serverGet<TopRow[]>("/top?limit=12")]);
  const by = stats?.byCondition;

  return (
    <>
      <LeafStory total={stats?.total ?? null} recoverable={stats?.recoverable_m3 ?? null} />
      <ChapterNav chapters={CHAPTERS} />

      <Chapter id="constat" n={1} title={<>Dans le Sud, <span className="text-azure">la pluie est rare</span> et repart aussitôt.</>}>
        <div className="grid gap-8 md:grid-cols-3">
          {[
            ["173 mm", "de pluie par an en moyenne à Beni Khedache (CHIRPS, 2006–2025)."],
            ["Quelques heures", "c'est le temps d'un orage : l'eau dévale les pentes et part vers la mer ou la sebkha."],
            ["Des siècles", "que les jessour la retiennent. Beaucoup sont aujourd'hui fissurés ou abandonnés."],
          ].map(([big, text], i) => (
            <Reveal key={big} delay={i * 120}>
              <div className="paper-card h-full p-8">
                <p className="font-display text-4xl text-terracotta">{big}</p>
                <p className="mt-3 text-soft">{text}</p>
              </div>
            </Reveal>
          ))}
        </div>
      </Chapter>

      <Chapter id="jessour" n={2} title={<>Un savoir-faire <span className="text-leaf">ancestral</span> : retenir l&apos;eau là où elle tombe.</>}>
        <div className="grid items-center gap-10 lg:grid-cols-2">
          <Reveal>
            <div className="border border-[var(--line-strong)] bg-[#efe6d2] p-4 sm:p-6">
              <JessrDiagram />
            </div>
          </Reveal>
          <Reveal delay={150}>
            <div className="space-y-5 text-lg">
              <p>
                Un <strong>jessr</strong> est une digue de pierre et de terre bâtie en travers d&apos;un talweg. À chaque orage,
                elle arrête l&apos;eau qui ruisselle des pentes et la terre qu&apos;elle charrie.
              </p>
              <p className="text-soft">
                Derrière la digue se forme une terrasse fertile (<em>tabia</em>) où poussent oliviers, figuiers et céréales,
                là où rien ne pousserait sinon. Quand une digue cède, la terrasse sèche et l&apos;eau est perdue.
              </p>
              <p className="text-soft">Restaurer un jessr qui se dégrade coûte bien moins cher que d&apos;en reconstruire un abandonné.</p>
            </div>
          </Reveal>
        </div>
      </Chapter>

      <Chapter id="ia" n={3} title={<>Une IA qui <span className="text-ochre">lit le paysage</span> comme un ancien.</>}>
        <ol className="grid gap-6 md:grid-cols-2 lg:grid-cols-4">
          {[
            ["Voir", "YOLOv8 repère chaque digue sur 1 260 images satellite à 0,5 m (CLAHE, 960 px, TTA)."],
            ["Situer", "Chaque digue reçoit ses coordonnées GPS exactes, prêtes pour le terrain."],
            ["Évaluer", "Sentinel-2 compare la végétation de la terrasse au printemps 2018 et 2026 : fonctionnel, en dégradation ou abandonné."],
            ["Prioriser", "Pente, bassin versant, pluie, villages, routes, patrimoine : un score de 0 à 100 et les m³ récupérables."],
          ].map(([t, d], i) => (
            <Reveal key={t} delay={i * 100}>
              <li className="paper-card h-full list-none p-6">
                <span className="font-display text-5xl text-sand">{i + 1}</span>
                <h3 className="font-display mt-2 text-2xl">{t}</h3>
                <p className="mt-2 text-soft">{d}</p>
              </li>
            </Reveal>
          ))}
        </ol>
        <Reveal>
          <p className="mt-8 max-w-3xl text-soft">
            Mesuré honnêtement par validation croisée en 5 plis : l&apos;IA localise les <strong>zones à jessour</strong> avec
            100 % de précision et 96 % de rappel, et retrouve environ <strong>2 digues sur 3</strong> une à une.{" "}
            <Link href="/methode" className="font-semibold underline decoration-ochre decoration-2 underline-offset-4">
              Voir la méthode et les limites
            </Link>
          </p>
        </Reveal>
      </Chapter>

      <Chapter id="chiffres" n={4} title="Ce que l'IA a retrouvé autour de Beni Khedache (≈ 100 km²).">
        {stats && by ? (
          <div className="grid gap-6 sm:grid-cols-2 lg:grid-cols-4">
            <Reveal>
              <div className="bg-ink p-8 text-paper">
                <p className="font-display text-5xl"><CountUp value={stats.total} /></p>
                <p className="mt-2 font-semibold">jessour détectés</p>
              </div>
            </Reveal>
            {(["working", "degrading", "abandoned"] as const).map((c, i) => (
              <Reveal key={c} delay={(i + 1) * 100}>
                <div className="paper-card p-8">
                  <p className="font-display text-5xl" style={{ color: CONDITION_COLOR[c] }}><CountUp value={by[c]} /></p>
                  <p className="mt-2 font-semibold">{PLURAL[c]}</p>
                </div>
              </Reveal>
            ))}
            <Reveal className="sm:col-span-2 lg:col-span-4">
              <div className="bg-azure p-8 text-white sm:p-10">
                <p className="font-display text-4xl sm:text-6xl"><CountUp value={stats.recoverable_m3} suffix=" m³" /></p>
                <p className="mt-3 max-w-2xl text-lg">
                  d&apos;eau de pluie par an que l&apos;on pourrait recapter en restaurant les jessour dégradés et abandonnés
                  (fourchette {int(stats.recoverable_range_m3[0])} à {int(stats.recoverable_range_m3[1])} m³, coefficient de ruissellement 0,1 à 0,3).
                </p>
              </div>
            </Reveal>
          </div>
        ) : (
          <p className="paper-card p-6 text-soft">Les chiffres en direct sont momentanément indisponibles.</p>
        )}
      </Chapter>

      <Chapter id="souvenirs" n={5} title="Les jessour les plus urgents, vus du ciel.">
        {top?.length ? <Gallery items={top} /> : <p className="text-soft">Galerie indisponible pour le moment.</p>}
      </Chapter>

      <Chapter id="etapes" n={6} title="Trois étapes avant le chantier.">
        <div className="grid gap-6 md:grid-cols-3">
          {[
            ["Explorer", "Ouvrez la carte, filtrez par état et par fiabilité, cliquez un jessr pour sa fiche.", "/carte", "Ouvrir la carte"],
            ["Choisir", "Le Top 10 classe les ouvrages où chaque dinar rapporte le plus d'eau.", "/top", "Voir le Top 10"],
            ["Signaler", "Sur le terrain, un agent CRDA ou un agriculteur confirme l'état depuis la fiche.", "/carte?j=" + (top?.[0]?.id ?? ""), "Faire un signalement"],
          ].map(([t, d, href, cta], i) => (
            <Reveal key={t} delay={i * 120}>
              <div className="paper-card flex h-full flex-col p-8">
                <h3 className="font-display text-3xl">{t}</h3>
                <p className="mt-3 flex-1 text-soft">{d}</p>
                <Link href={href} className="mt-6 inline-flex w-fit bg-water px-5 py-2.5 font-bold text-white transition hover:bg-water-hover">
                  {cta} →
                </Link>
              </div>
            </Reveal>
          ))}
        </div>
      </Chapter>
    </>
  );
}
