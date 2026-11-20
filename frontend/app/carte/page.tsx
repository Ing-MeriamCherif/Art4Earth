import type { Metadata } from "next";
import { Suspense } from "react";
import { JessrMap } from "@/components/JessrMap";

export const metadata: Metadata = {
  title: "Carte",
  description: "Carte satellite interactive des jessour détectés par l'IA autour de Beni Khedache.",
};

export default function CartePage() {
  return (
    <Suspense fallback={<p className="p-8 font-semibold">Chargement de la carte…</p>}>
      <JessrMap />
    </Suspense>
  );
}
