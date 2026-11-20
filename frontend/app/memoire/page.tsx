import type { Metadata } from "next";
import { MemoireCompare } from "@/components/MemoireCompare";

export const metadata: Metadata = {
  title: "Mémoire",
  description: "La vallée de Beni Khedache vue par Sentinel-2 : printemps 2018 et printemps 2026, ce qui a reverdi et ce qui s'est asséché.",
};

export default function MemoirePage() {
  return (
    <div className="mx-auto max-w-7xl px-4 py-12 sm:px-6">
      <header className="max-w-3xl">
        <p className="label-mono text-[12px] text-ochre">Art &amp; données</p>
        <h1 className="font-display mt-4 text-[clamp(2.6rem,5.2vw,4.6rem)]">La mémoire de la vallée</h1>
        <p className="mt-4 text-lg text-soft">
          Faites glisser le rideau : à gauche le printemps 2018, à droite le printemps 2026. Les fonds de talweg verts sont les
          terrasses que les jessour nourrissent encore. Là où la couleur s&apos;éteint, une digue a peut-être cédé.
        </p>
      </header>
      <div className="mt-10">
        <MemoireCompare />
      </div>
      <p className="mt-6 max-w-3xl text-sm text-soft">
        Méthode : NDVI médian du printemps (mars à mi-mai, nuages masqués) à 10 m, classé en rang au sein de la zone pour
        chaque année. Les deux années deviennent comparables malgré des pluies et des traitements différents.
      </p>
    </div>
  );
}
