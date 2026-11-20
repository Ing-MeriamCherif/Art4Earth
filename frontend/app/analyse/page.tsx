import type { Metadata } from "next";
import { AnalyseFlow } from "@/components/AnalyseFlow";

export const metadata: Metadata = {
  title: "Analyser une zone",
  description: "Choisissez une zone : le superviseur lit ses signaux, vous approuvez, l'IA détecte les jessour, vous validez.",
};

export default function AnalysePage() {
  return (
    <div className="mx-auto max-w-7xl px-4 py-12 sm:px-6">
      <header className="max-w-3xl">
        <p className="label-mono text-[12px] text-azure">IA supervisée</p>
        <h1 className="font-display mt-4 text-[clamp(2.6rem,5.2vw,4.6rem)]">Analyser une zone</h1>
        <p className="mt-4 text-lg text-soft">
          Choisissez une zone sur la carte. Le superviseur <strong>signaux</strong> lit d&apos;abord sa pluie, son eau et sa
          végétation et donne son avis. Si vous approuvez, le modèle de vision (YOLOv8) cherche les digues sur l&apos;image
          satellite, le superviseur note chacune, et vous validez ce qui est vraiment une digue.
        </p>
      </header>
      <div className="mt-10">
        <AnalyseFlow />
      </div>
    </div>
  );
}
