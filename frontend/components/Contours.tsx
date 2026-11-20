/**
 * Signature texture of the "Sable clair" theme: thin, flowing contour lines (topographic map / water currents).
 * Two groups of 3 parallel S-curves ~60 px apart, one near the top and one near the bottom, clay at 14 %.
 * Fixed behind all content, never interactive; the groups drift slowly (stopped for reduced motion).
 */
const TOP = [
  "M-40 150 C 300 40, 540 230, 880 110 S 1420 -10, 1960 90",
  "M-40 210 C 320 110, 560 290, 900 180 S 1440 60, 1960 160",
  "M-40 270 C 340 180, 580 350, 920 250 S 1460 130, 1960 230",
];
const BOTTOM = [
  "M-40 900 C 300 780, 520 980, 860 840 S 1400 700, 1960 820",
  "M-40 960 C 320 850, 560 1040, 880 910 S 1420 780, 1960 890",
  "M-40 1020 C 340 920, 600 1100, 900 980 S 1440 860, 1960 960",
];

export function Contours() {
  return (
    <svg
      aria-hidden="true"
      className="pointer-events-none fixed inset-0 -z-10 h-full w-full"
      viewBox="0 0 1920 1080"
      preserveAspectRatio="xMidYMid slice"
    >
      <g fill="none" stroke="#b4532a" strokeWidth="2" opacity="0.14">
        <g className="contour-group">{TOP.map((d) => <path key={d} d={d} vectorEffect="non-scaling-stroke" />)}</g>
        <g className="contour-group" style={{ animationDelay: "-9s" }}>
          {BOTTOM.map((d) => <path key={d} d={d} vectorEffect="non-scaling-stroke" />)}
        </g>
      </g>
    </svg>
  );
}
