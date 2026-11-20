/** Route loader shown while a server page streams in. */
export default function Loading() {
  return (
    <div role="status" className="grid min-h-[70dvh] place-items-center">
      <div className="flex flex-col items-center gap-5">
        <span className="loader-square" aria-hidden="true" />
        <span className="text-sm font-semibold text-soft">Chargement…</span>
      </div>
    </div>
  );
}
