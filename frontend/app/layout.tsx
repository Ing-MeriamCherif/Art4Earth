import type { Metadata, Viewport } from "next";
import Link from "next/link";
import { Contours } from "@/components/Contours";
import { Header } from "@/components/Header";
import "./globals.css";

export const metadata: Metadata = {
  title: { default: "Dhakira · ذاكرة", template: "%s · Dhakira" },
  description:
    "Une IA qui retrouve les jessour de Beni Khedache sur les images satellite, évalue leur état et indique lesquels restaurer en priorité pour recapter l'eau de pluie perdue.",
  applicationName: "Dhakira",
  keywords: ["jessour", "Tunisie", "Médenine", "eau de pluie", "patrimoine", "IA", "YOLOv8", "Art4Earth"],
  openGraph: {
    title: "Dhakira · ذاكرة",
    description: "Redonner vie aux ouvrages hydrauliques ancestraux grâce à l'IA.",
    type: "website",
    locale: "fr_TN",
  },
};

export const viewport: Viewport = {
  themeColor: "#f4ecdc",
  colorScheme: "light",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="fr" suppressHydrationWarning>
      <head>
        {/* Mark JS as available before paint: reveal animations only hide content when they can show it again */}
        <script dangerouslySetInnerHTML={{ __html: "document.documentElement.classList.add('js')" }} />
        <link rel="preconnect" href="https://fonts.googleapis.com" />
        <link rel="preconnect" href="https://fonts.gstatic.com" crossOrigin="anonymous" />
        {/* eslint-disable-next-line @next/next/no-page-custom-font */}
        <link
          rel="stylesheet"
          href="https://fonts.googleapis.com/css2?family=IBM+Plex+Mono:wght@400;500;600&family=Noto+Kufi+Arabic:wght@700;800&family=Schibsted+Grotesk:wght@400;500;600;700;800&display=swap"
        />
      </head>
      <body className="min-h-dvh">
        <a href="#contenu" className="skip-link">Aller au contenu</a>
        <Contours />
        <Header />
        <main id="contenu" className="pt-[var(--nav-h)]">{children}</main>
        <footer className="relative mt-24 border-t border-line">

          <div className="mx-auto grid max-w-7xl gap-8 px-4 py-12 sm:px-6 md:grid-cols-3">
            <div>
              <p className="font-display flex items-baseline gap-3 text-3xl">
                Dhakira <span lang="ar" dir="rtl" className="font-sans text-2xl font-bold text-soft">ذاكرة</span>
              </p>
              <p className="mt-2 max-w-sm text-sm text-soft">
                Hackathon Art4Earth 2026 · Université de Tunis. Patrimoine bâti &amp; changement climatique.
              </p>
            </div>
            <nav aria-label="Pied de page" className="grid grid-cols-2 gap-2 text-sm font-semibold">
              <Link href="/carte">Carte</Link>
              <Link href="/top">Top 10</Link>
              <Link href="/memoire">Mémoire</Link>
              <Link href="/circuit">Circuit</Link>
              <Link href="/analyse">Analyser une zone</Link>
              <Link href="/methode">Méthode &amp; limites</Link>
            </nav>
            <p className="text-xs leading-relaxed text-soft">
              Imagerie : Esri, Maxar, Earthstar Geographics (usage démo non commercial). Contient des données Copernicus
              Sentinel modifiées (2018, 2026). Copernicus DEM GLO-30 © DLR, Airbus. CHIRPS v3 (UCSB). © contributeurs
              OpenStreetMap (ODbL).
            </p>
          </div>
        </footer>
      </body>
    </html>
  );
}
