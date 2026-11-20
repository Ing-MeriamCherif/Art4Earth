"use client";

import { FallingLeaves } from "falling-leaves/react";

/** Project palette: olive / earth leaves with a few water-blue ones. */
const COLORS = ["#5f6b33", "#7d8a45", "#9aa36a", "#b4532a", "#c98a4b", "#a48a5c", "#2f8f9d", "#5eaed8"];

/**
 * Leaves falling slowly over the whole viewport, behind the page content (fixed layer, clicks pass through).
 * Slow fall, light wind and wide sway for a calm drift; the package stops moving under prefers-reduced-motion.
 */
export function AmbientLeaves({ count = 38 }: { count?: number }) {
  return (
    <div aria-hidden="true" className="pointer-events-none fixed inset-0 z-0">
      <FallingLeaves count={count} shapes={["oval", "birch"]} colors={COLORS} size={[20, 40]} speed={[0.45, 1.1]}
        wind={[-0.15, 0.4]} sway={[0.4, 1.1]} rotationSpeed={[-1.2, 1.2]} opacity={0.85} />
    </div>
  );
}
