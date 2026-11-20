"use client";

import { useEffect, useState } from "react";

/** Chapter rail (desktop): squares on the right edge; the current one grows and shows its label. */
export function ChapterNav({ chapters }: { chapters: { id: string; label: string; accent?: string }[] }) {
  const [active, setActive] = useState<string | null>(null);
  useEffect(() => {
    const io = new IntersectionObserver(
      (entries) => {
        for (const e of entries) if (e.isIntersecting) setActive(e.target.id);
      },
      { rootMargin: "-45% 0px -50% 0px" },
    );
    chapters.forEach((c) => {
      const el = document.getElementById(c.id);
      if (el) io.observe(el);
    });
    return () => io.disconnect();
  }, [chapters]);

  return (
    <nav aria-label="Chapitres" className="group/rail fixed right-[18px] top-1/2 z-40 hidden -translate-y-1/2 xl:block">
      <ol className="grid gap-1">
        {chapters.map((c, i) => {
          const on = active === c.id;
          return (
            <li key={c.id}>
              <a href={`#${c.id}`} aria-current={on ? "step" : undefined}
                className="group flex min-h-[30px] items-center justify-end gap-2.5 pl-2 text-[13px] font-medium text-soft hover:text-[var(--fg)]">
                <span className={`transition-[opacity,transform] duration-200 ${on ? "text-[var(--fg)]" : ""} translate-x-1.5 bg-[var(--glass)] px-2 py-0.5 opacity-0 backdrop-blur group-hover/rail:translate-x-0 group-hover/rail:opacity-100 group-focus-visible:translate-x-0 group-focus-visible:opacity-100`}
                  style={{ transitionTimingFunction: "var(--ease-out)" }}>
                  {String(i + 1).padStart(2, "0")} · {c.label}
                </span>
                <i aria-hidden="true" className={`block h-2 w-2 transition-[transform,background-color] duration-200 ${on ? "scale-[1.4]" : ""}`}
                  style={{ background: on ? (c.accent ?? "var(--fg)") : "var(--line-strong)", transitionTimingFunction: "var(--ease-out)" }} />
              </a>
            </li>
          );
        })}
      </ol>
    </nav>
  );
}
