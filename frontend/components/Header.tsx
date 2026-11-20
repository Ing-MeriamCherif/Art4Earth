"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import { Logo } from "./Logo";
import { AuthButton } from "./AuthButton";

/** Each page has its own accent (underline on hover / active page). */
const NAV = [
  { href: "/carte", label: "Carte", axis: "#2f8f9d" },
  { href: "/top", label: "Top 10", axis: "#b4532a" },
  { href: "/memoire", label: "Mémoire", axis: "#8a3d1d" },
  { href: "/circuit", label: "Circuit", axis: "#5f6b33" },
  { href: "/analyse", label: "Analyser", axis: "#267783" },
  { href: "/methode", label: "Méthode", axis: "#7a6c58" },
];

/** Floating glass top bar: brand, colour-coded links with growing underline, account, CTA, scroll progress. */
export function Header() {
  const path = usePathname();
  const [open, setOpen] = useState(false);
  const [scrolled, setScrolled] = useState(false);
  const bar = useRef<HTMLSpanElement>(null);

  useEffect(() => {
    const native = CSS.supports?.("animation-timeline: scroll()");
    let raf = 0;
    const on = () => {
      cancelAnimationFrame(raf);
      raf = requestAnimationFrame(() => {
        setScrolled(window.scrollY > 8);
        if (!native && bar.current) {
          const max = document.documentElement.scrollHeight - window.innerHeight;
          bar.current.style.setProperty("--p", String(max > 0 ? window.scrollY / max : 0));
        }
      });
    };
    on();
    window.addEventListener("scroll", on, { passive: true });
    return () => {
      cancelAnimationFrame(raf);
      window.removeEventListener("scroll", on);
    };
  }, []);
  useEffect(() => setOpen(false), [path]);

  return (
    <header
      className="fixed left-1/2 top-3 z-[1000] w-[min(1280px,calc(100vw-24px))] -translate-x-1/2 border transition-[background-color,border-color,box-shadow] duration-300"
      style={{
        background: scrolled || open ? "rgb(251 246 236 / .94)" : "var(--glass)",
        borderColor: "var(--glass-edge)",
        backdropFilter: "blur(18px) saturate(160%)",
        WebkitBackdropFilter: "blur(18px) saturate(160%)",
        borderRadius: 10,
        boxShadow: scrolled ? "0 14px 30px -22px rgb(27 23 18 / .45)" : "0 10px 26px -22px rgb(27 23 18 / .35)",
      }}
    >
      <nav aria-label="Navigation principale" className="flex items-center gap-3 py-1.5 pl-3.5 pr-1.5">
        <Link href="/" className="flex min-h-11 items-center gap-2.5" aria-label="Dhakira, accueil">
          <Logo size={30} />
          <span className="leading-none">
            <span className="font-display block text-[17px]">Dhakira</span>
            <span className="label-mono mt-0.5 block text-[9.5px] text-[var(--muted)]">
              <span className="hidden sm:inline">Patrimoine hydraulique · </span>
              <span lang="ar" dir="rtl" className="normal-case tracking-normal">ذاكرة</span>
            </span>
          </span>
        </Link>

        <ul className="mx-auto hidden items-center gap-0.5 lg:flex">
          {NAV.map((n) => {
            const active = path.startsWith(n.href);
            return (
              <li key={n.href}>
                <Link
                  href={n.href}
                  aria-current={active ? "page" : undefined}
                  className="group relative flex min-h-11 items-center gap-2 px-3 text-[15px] font-medium transition-colors hover:text-[var(--color-water-hover)]"
                  style={{ ["--axis" as string]: n.axis }}
                >
                  {n.label}
                  <span
                    aria-hidden="true"
                    className={`absolute inset-x-3 bottom-1.5 h-0.5 origin-center transition-transform duration-[340ms] ${active ? "scale-x-100" : "scale-x-0 group-hover:scale-x-100 group-focus-visible:scale-x-100"}`}
                    style={{ background: n.axis, transitionTimingFunction: "var(--ease-out)" }}
                  />
                </Link>
              </li>
            );
          })}
        </ul>

        <div className="ml-auto flex items-center gap-1.5 lg:ml-0">
          <AuthButton />
          <Link href="/carte" className="btn-arrow hidden min-h-11 items-center gap-2 bg-water px-4 text-[15px] font-semibold text-white hover:bg-water-hover sm:inline-flex">
            Explorer la carte <span className="arrow" aria-hidden="true">→</span>
          </Link>
          <button
            type="button"
            className="min-h-11 border border-[var(--line-strong)] px-3.5 text-sm font-semibold lg:hidden"
            aria-expanded={open}
            aria-controls="mobile-nav"
            onClick={() => setOpen((v) => !v)}
          >
            {open ? "Fermer" : "Menu"}
          </button>
        </div>
      </nav>

      <div
        id="mobile-nav"
        className={`grid overflow-hidden transition-[grid-template-rows] duration-300 lg:hidden ${open ? "grid-rows-[1fr]" : "grid-rows-[0fr]"}`}
        style={{ transitionTimingFunction: "var(--ease-out)" }}
      >
        <ul className="min-h-0">
          {NAV.map((n, i) => (
            <li key={n.href} className="border-t border-[var(--line)]">
              <Link
                href={n.href}
                tabIndex={open ? 0 : -1}
                className="flex items-center gap-3 px-4 py-3.5 font-semibold transition-[opacity,transform] duration-300"
                style={{ opacity: open ? 1 : 0, transform: open ? "none" : "translateY(-6px)", transitionDelay: open ? `${i * 35}ms` : "0ms" }}
              >
                {n.label}
              </Link>
            </li>
          ))}
        </ul>
      </div>

      <span
        ref={bar}
        aria-hidden="true"
        className="nav-progress pointer-events-none absolute inset-x-0 -bottom-px h-0.5"
        style={{ background: "var(--color-water)" }}
      />
    </header>
  );
}
