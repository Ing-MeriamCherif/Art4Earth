"use client";

export default function Error({ reset }: { error: Error & { digest?: string }; reset: () => void }) {
  return (
    <div className="mx-auto max-w-xl px-4 py-24 text-center">
      <p className="font-display text-6xl text-terracotta">Oups</p>
      <h1 className="font-display mt-4 text-3xl">Une digue a cédé quelque part.</h1>
      <p className="mt-3 text-soft">Une erreur inattendue s&apos;est produite. Réessayez dans un instant.</p>
      <button type="button" onClick={reset} className="mt-8 bg-water px-6 py-3 font-bold text-white hover:bg-water-hover">Réessayer</button>
    </div>
  );
}
