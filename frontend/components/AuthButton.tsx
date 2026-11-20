"use client";

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import { logout, useUser } from "@/lib/auth";

/** Navbar account control: "Se connecter" when signed out, the user's name + menu when signed in. */
export function AuthButton() {
  const user = useUser();
  const path = usePathname();
  const router = useRouter();
  const [open, setOpen] = useState(false);
  const box = useRef<HTMLDivElement>(null);

  useEffect(() => setOpen(false), [path]);
  useEffect(() => {
    if (!open) return;
    const close = (e: MouseEvent | KeyboardEvent) => {
      if (e instanceof KeyboardEvent ? e.key === "Escape" : !box.current?.contains(e.target as Node)) setOpen(false);
    };
    document.addEventListener("mousedown", close);
    document.addEventListener("keydown", close);
    return () => { document.removeEventListener("mousedown", close); document.removeEventListener("keydown", close); };
  }, [open]);

  const base = "inline-flex min-h-11 items-center gap-2 border border-[var(--line-strong)] px-3.5 text-sm font-semibold";

  // same footprint as the signed-out button while the session is being checked (no layout jump)
  if (user === undefined) {
    return (
      <span className={`${base} invisible whitespace-nowrap`} aria-hidden="true">
        <span className="inline-block h-4 w-4" /><span className="hidden sm:inline">Se connecter</span>
      </span>
    );
  }

  if (!user) {
    const next = path && path !== "/connexion" ? `?next=${encodeURIComponent(path)}` : "";
    return (
      <Link href={`/connexion${next}`} className={`${base} whitespace-nowrap transition-colors hover:bg-[var(--bg-2)]`}
        aria-label="Se connecter">
        <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden="true">
          <circle cx="12" cy="8" r="4" /><path d="M4 21c1.5-4 4.5-6 8-6s6.5 2 8 6" />
        </svg>
        <span className="hidden sm:inline">Se connecter</span>
      </Link>
    );
  }

  const initials = user.name.split(/\s+/).map((w) => w[0]).join("").slice(0, 2).toUpperCase();
  return (
    <div ref={box} className="relative">
      <button type="button" className={base} aria-haspopup="menu" aria-expanded={open} onClick={() => setOpen((v) => !v)}>
        <span className="grid h-6 w-6 place-items-center rounded-full bg-ink text-[11px] text-paper" aria-hidden="true">{initials}</span>
        <span className="hidden max-w-[10rem] truncate sm:inline">{user.name}</span>
      </button>
      {open && (
        <div role="menu" className="paper-card absolute right-0 top-[calc(100%+6px)] z-10 w-64 p-3 text-sm">
          <p className="font-bold">{user.name}</p>
          <p className="truncate text-soft">{user.email}</p>
          <p className="label-mono mt-1 text-[10px] text-soft">{user.role === "admin" ? "Administrateur" : "Analyste"}</p>
          <button type="button" role="menuitem"
            className="mt-3 w-full border border-[var(--line-strong)] py-2 font-semibold hover:bg-[var(--bg-2)]"
            onClick={async () => { await logout(); setOpen(false); router.refresh(); }}>
            Se déconnecter
          </button>
        </div>
      )}
    </div>
  );
}
