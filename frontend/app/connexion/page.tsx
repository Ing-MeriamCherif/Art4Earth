import type { Metadata } from "next";
import { Suspense } from "react";
import { AmbientLeaves } from "@/components/AmbientLeaves";
import { LeafDrop } from "@/components/LeafDrop";
import { AuthPanel } from "@/components/AuthPanel";

export const metadata: Metadata = {
  title: "Se connecter ou créer un compte",
  description: "Connectez-vous ou créez un compte analyste pour lancer et valider des analyses.",
  robots: { index: false },
};

export default function ConnexionPage() {
  return (
    <div className="relative isolate overflow-hidden">
      <AmbientLeaves />

      <div className="relative z-10 mx-auto grid max-w-6xl items-center gap-10 px-4 py-12 sm:px-6 lg:min-h-[calc(100dvh-7rem)] lg:grid-cols-[1.1fr_minmax(0,440px)] lg:gap-16">
        {/* left: the drop made of leaves (hover: the leaves part) */}
        <section aria-labelledby="brand-t" className="flex flex-col items-center text-center">
          <LeafDrop className="w-[min(62vw,280px)] cursor-pointer lg:w-[min(30vw,380px)]" />
          <p className="label-mono mt-6 text-[12px] text-azure">
            Dhakira · <span lang="ar" dir="rtl" className="normal-case tracking-normal">ذاكرة</span>
          </p>
          <h2 id="brand-t" className="font-display mt-3 text-[clamp(1.9rem,3.4vw,2.8rem)] leading-tight">
            Chaque goutte a une mémoire.
          </h2>
          <p className="mt-3 max-w-md text-balance text-soft">
            Les jessour retiennent la pluie du désert depuis des siècles. Notre IA les retrouve, le superviseur juge où
            l&apos;eau reviendra, et vous décidez.
          </p>
        </section>

        {/* right: the account card (sign in / create an account) */}
        <section aria-label="Compte" className="paper-card w-full p-7 sm:p-8">
          <Suspense fallback={<div className="h-96" />}>
            <AuthPanel />
          </Suspense>
        </section>
      </div>
    </div>
  );
}
