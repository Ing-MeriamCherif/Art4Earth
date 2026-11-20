/** Cut-paper cross-section of a jessr: impluvium -> runoff -> dike -> terrace with olive trees. */
export function JessrDiagram() {
  return (
    <svg viewBox="0 0 600 300" role="img" aria-labelledby="jd-title jd-desc" className="h-auto w-full">
      <title id="jd-title">Coupe d&apos;un jessr</title>
      <desc id="jd-desc">
        La pluie tombe sur les pentes (impluvium), ruisselle vers le fond du talweg, est arrêtée par une digue en pierre
        et s&apos;infiltre dans la terrasse où poussent oliviers et figuiers.
      </desc>
      <path d="M0 60 L210 205 L600 205 L600 300 L0 300Z" fill="#e2c48b" />
      <path d="M0 60 L210 205 L250 205 L60 80Z" fill="#d9a441" opacity=".7" />
      <path d="M210 205 L470 205 L470 232 L210 232Z" fill="#8c5a2b" />
      <path d="M440 150 L500 150 L512 232 L428 232Z" fill="#c2412d" />
      <path d="M440 150 L500 150 L503 170 L437 170Z" fill="#a8322a" />
      <path d="M500 160 L600 245 L600 300 L512 300 L512 232Z" fill="#d9a441" />
      {[270, 330, 390].map((x) => (
        <g key={x}>
          <rect x={x - 3} y="170" width="6" height="36" fill="#4a3b2a" />
          <ellipse cx={x} cy="160" rx="26" ry="20" fill="#2f7a4a" />
          <ellipse cx={x + 8} cy="152" rx="12" ry="9" fill="#6e8b3d" />
        </g>
      ))}
      {[[60, 20], [120, 40], [180, 15], [90, 65], [150, 70]].map(([x, y], i) => (
        <path key={i} d={`M${x} ${y} q5 9 0 14 q-5 -5 0 -14Z`} fill="#1f4e99" />
      ))}
      <path d="M70 105 Q160 160 230 196" stroke="#1f4e99" strokeWidth="5" fill="none" strokeDasharray="10 9" strokeLinecap="round" />
      <path d="M230 222 L460 222" stroke="#1f4e99" strokeWidth="4" fill="none" opacity=".55" strokeDasharray="4 6" />
      <g fontFamily="system-ui, sans-serif" fontWeight="700" fontSize="15" fill="#1b1915">
        <text x="20" y="130">impluvium</text>
        <text x="300" y="262">terrasse (tabia)</text>
        <text x="425" y="135">digue (jessr)</text>
        <text x="95" y="185" fill="#1f4e99">ruissellement</text>
      </g>
    </svg>
  );
}
