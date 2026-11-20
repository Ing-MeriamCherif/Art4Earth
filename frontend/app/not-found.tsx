import Link from "next/link";

export default function NotFound() {
  return (
    <div className="mx-auto max-w-xl px-4 py-24 text-center">
      <p className="font-display text-7xl text-ochre">404</p>
      <h1 className="font-display mt-4 text-3xl">Cette page s&apos;est évaporée.</h1>
      <p className="mt-3 text-soft">L&apos;eau, elle, est toujours sur la carte.</p>
      <Link href="/carte" className="mt-8 inline-block bg-water px-6 py-3 font-bold text-white hover:bg-water-hover">Ouvrir la carte</Link>
    </div>
  );
}
