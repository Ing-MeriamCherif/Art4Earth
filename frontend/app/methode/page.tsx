import type { Metadata } from "next";
import { serverGet } from "@/lib/api";

export const dynamic = "force-dynamic";
export const metadata: Metadata = { title: "Méthode & limites", description: "Comment l'IA détecte, évalue et priorise les jessour, et ce qu'elle ne sait pas encore faire." };

type ModelCard = { name: string; recipe: string; imgsz: number; tta: boolean; clahe: boolean; default_conf: number; folds: number; runtime: string };

const ROWS: [string, string, string, string][] = [
  ["Zone (tuile 320 × 320 m) contient des jessour", "100 %", "96 %", "Repérer les vallées à restaurer"],
  ["Digue touchée (à ~5 m près)", "61 %", "64 %", "Liste de terrain, seuil « Équilibré »"],
  ["Digue touchée, seuil « Fiable » 0,13", "75 %", "42 %", "Liste pour bailleurs"],
  ["Boîte exacte (IoU ≥ 0,5)", "23 %", "36 %", "Comptage fin : pas encore fiable"],
];

export default async function MethodePage() {
  const model = await serverGet<ModelCard>("/model");
  return (
    <div className="mx-auto max-w-5xl px-4 py-12 sm:px-6">
      <p className="label-mono text-[12px] text-terracotta">Transparence</p>
      <h1 className="font-display mt-4 text-[clamp(2.6rem,5.2vw,4.6rem)]">Méthode &amp; limites</h1>

      <section className="mt-10 space-y-4 text-lg" aria-labelledby="pipe">
        <h2 id="pipe" className="font-display text-3xl">La chaîne de traitement</h2>
        <ol className="list-decimal space-y-3 pl-6 text-soft">
          <li><strong className="text-[var(--fg)]">Détection</strong> : YOLOv8n affiné sur 159 digues étiquetées à la main, images Esri à 0,5 m, contraste CLAHE, entrée 960 px, augmentation au test (TTA).</li>
          <li><strong className="text-[var(--fg)]">Géoréférencement</strong> : chaque boîte devient un point GPS ; les doublons entre tuiles qui se chevauchent sont fusionnés.</li>
          <li><strong className="text-[var(--fg)]">État</strong> : NDVI Sentinel-2 (printemps 2018 vs 2026) autour de la terrasse, classé en rang dans la zone ; fonctionnel si la terrasse est plus verte que 75 % de la zone.</li>
          <li><strong className="text-[var(--fg)]">Contexte</strong> : bassin versant par accumulation de flux D8 sur le MNT Copernicus 30 m, pluie CHIRPS 2006–2025, distances OpenStreetMap.</li>
          <li><strong className="text-[var(--fg)]">Priorité</strong> : 0,35 eau + 0,25 état + 0,20 aval + 0,10 patrimoine + 0,10 accès ; volume = bassin (saturé vers 20 ha) × pluie × ruissellement 0,2 (0,1 à 0,3).</li>
        </ol>
      </section>

      <section className="mt-14" aria-labelledby="metrics">
        <h2 id="metrics" className="font-display text-3xl">Ce que vaut le modèle</h2>
        <p className="mt-3 text-soft">
          Validation croisée en 5 plis sur 43 tuiles (159 digues) : chaque tuile est évaluée par un modèle qui ne l&apos;a jamais vue.
        </p>
        <div className="mt-6 overflow-x-auto border border-line">
          <table className="w-full text-left text-sm">
            <caption className="sr-only">Précision et rappel selon le niveau d&apos;exigence</caption>
            <thead className="bg-ink text-paper">
              <tr><th className="p-3">Question posée</th><th className="p-3">Précision</th><th className="p-3">Rappel</th><th className="p-3">Usage</th></tr>
            </thead>
            <tbody>
              {ROWS.map((r) => (
                <tr key={r[0]} className="border-t border-line">
                  <td className="p-3 font-semibold">{r[0]}</td><td className="p-3">{r[1]}</td><td className="p-3">{r[2]}</td><td className="p-3 text-soft">{r[3]}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        {model && (
          <p className="mt-4 text-sm text-soft">
            Modèle en service : <strong>{model.name}</strong> · {model.runtime} · seuil par défaut {String(model.default_conf).replace(".", ",")}.
          </p>
        )}
        <details className="mt-6 border border-line p-4">
          <summary className="cursor-pointer font-semibold">Tableau complet de la validation croisée</summary>
          {/* eslint-disable-next-line @next/next/no-img-element */}
          <img src="/results_table.png" alt="Tableau des résultats de validation croisée : précision et rappel par seuil et par recette" className="mt-4 w-full " loading="lazy" />
        </details>
      </section>

      <section className="mt-14" aria-labelledby="limits">
        <h2 id="limits" className="font-display text-3xl">Limites, sans détour</h2>
        <ul className="mt-4 list-disc space-y-2 pl-6 text-soft">
          <li>159 digues étiquetées seulement : le modèle trouve environ 2 digues sur 3, les digues diagonales et serrées lui échappent.</li>
          <li>Au seuil « Équilibré », environ 4 détections sur 10 sont de fausses alertes (alignements d&apos;oliviers, bords de champs) ; certaines sont en fait des digues non étiquetées.</li>
          <li>Les volumes sont des ordres de grandeur : le coefficient de ruissellement réel dépend du sol et de l&apos;intensité des pluies.</li>
          <li>Le NDVI à 10 m sous-estime les oliviers clairsemés : une terrasse peut sembler « abandonnée » alors qu&apos;elle est cultivée. D&apos;où les signalements de terrain.</li>
          <li>Imagerie Esri : usage démonstration non commercial. Un déploiement réel demande une imagerie sous licence (Pléiades, drone, CNCT).</li>
        </ul>
      </section>
    </div>
  );
}
