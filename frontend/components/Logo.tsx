/** Mark: three water drops, a light-blue drop in front of two deeper ones, basalt outline. */
export function Logo({ size = 34 }: { size?: number }) {
  const drop = "M0 -11 C4 -5 7 -1 7 3 a7 7 0 0 1 -14 0 C-7 -1 -4 -5 0 -11Z";
  return (
    <svg width={size * 1.45} height={size} viewBox="0 0 58 40" aria-hidden="true">
      <g stroke="#1b1712" strokeWidth="1.6" strokeLinejoin="round">
        <path d={drop} transform="translate(15 17)" fill="#5eaed8" />
        <path d={drop} transform="translate(43 17)" fill="#5eaed8" />
        <path d={drop} transform="translate(29 23) scale(1.12)" fill="#84d8ff" />
      </g>
    </svg>
  );
}
