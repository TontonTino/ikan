import { useEffect, useRef } from 'react';
import './LoginBrandAnimation.css';

const QR_SIZE = 21;
// Le QR doit se lire au premier regard : on le place à droite du symbole, assez grand pour être reconnu.
const QR_X = 392;
const QR_Y = 100;
const QR_SCALE = 3.4; // 25 unités de plaque → 85 px dans le viewBox
const DUREE = '10s'; // cycle complet : assez lent pour suivre « scan → avis → information »
const QR_TRACKS = [
  { rowMin: 0, rowMax: 6, sourceX: 380, sourceY: 70, fraction: 0.28, tail: 'C336 72 301 105 268 128 C245 144 225 150 211 153' },
  { rowMin: 7, rowMax: 13, sourceX: 384, sourceY: 151, fraction: 0.045, tail: 'C330 138 286 169 254 163 C236 159 222 155 211 153' },
  { rowMin: 14, rowMax: 20, sourceX: 380, sourceY: 238, fraction: 0.3, tail: 'C336 220 298 190 264 174 C242 164 224 158 211 153' },
] as const;

function createIllustrativeQr() {
  const matrix: boolean[][] = Array.from({ length: QR_SIZE }, () => Array(QR_SIZE).fill(false));
  const reserved: boolean[][] = Array.from({ length: QR_SIZE }, () => Array(QR_SIZE).fill(false));

  const addFinder = (top: number, left: number) => {
    for (let row = -1; row <= 7; row += 1) {
      for (let column = -1; column <= 7; column += 1) {
        const y = top + row;
        const x = left + column;
        if (y < 0 || y >= QR_SIZE || x < 0 || x >= QR_SIZE) continue;
        reserved[y][x] = true;
        if (row < 0 || row > 6 || column < 0 || column > 6) continue;
        matrix[y][x] = row === 0 || row === 6 || column === 0 || column === 6 ||
          (row >= 2 && row <= 4 && column >= 2 && column <= 4);
      }
    }
  };

  addFinder(0, 0);
  addFinder(0, 14);
  addFinder(14, 0);
  for (let index = 8; index <= 12; index += 1) {
    reserved[6][index] = reserved[index][6] = true;
    matrix[6][index] = matrix[index][6] = index % 2 === 0;
  }

  let seed = 0x494b414e;
  const nextBit = () => {
    seed ^= seed << 13;
    seed ^= seed >>> 17;
    seed ^= seed << 5;
    return (seed >>> 0) & 1;
  };
  let upward = true;
  for (let right = QR_SIZE - 1; right > 0; right -= 2) {
    if (right === 6) right = 5;
    for (let step = 0; step < QR_SIZE; step += 1) {
      const row = upward ? QR_SIZE - 1 - step : step;
      for (let offset = 0; offset < 2; offset += 1) {
        const column = right - offset;
        if (!reserved[row][column]) matrix[row][column] = (nextBit() === 1) !== ((row + column) % 2 === 0);
      }
    }
    upward = !upward;
  }

  return matrix;
}

const ILLUSTRATIVE_QR = createIllustrativeQr();
const DATA_PACKETS = QR_TRACKS.flatMap((track, trackIndex) => {
  const cells = ILLUSTRATIVE_QR.flatMap((row, y) => row.flatMap((active, x) =>
    active && y >= track.rowMin && y <= track.rowMax ? [{ row: y, column: x }] : []));
  return Array.from({ length: 5 }, (_, packetIndex) => {
    const cell = cells[Math.floor(((packetIndex + 0.5) / 5) * cells.length)];
    if (!cell) return null;
    const x = QR_X + ((cell.column + 2.43) * QR_SCALE);
    const y = QR_Y + ((cell.row + 2.43) * QR_SCALE);
    const path = `M${x.toFixed(2)} ${y.toFixed(2)} C${(x - 20).toFixed(2)} ${y.toFixed(2)} ${(track.sourceX + 16).toFixed(2)} ${y.toFixed(2)} ${track.sourceX} ${track.sourceY} ${track.tail}`;
    return { id: `${trackIndex}-${packetIndex}`, path, fraction: track.fraction };
  }).filter((packet): packet is NonNullable<typeof packet> => packet !== null);
});

// Ponts entre le bord gauche du QR et le départ des trois flux.
const QR_MILIEU = QR_Y + 12.5 * QR_SCALE;
const BRIDGES = [
  `M${QR_X} ${QR_MILIEU - 20} C${QR_X - 15} ${QR_MILIEU - 40} ${QR_X - 6} 90 380 70`,
  `M${QR_X} ${QR_MILIEU} C${QR_X - 3} ${QR_MILIEU} ${QR_X - 5} 151 384 151`,
  `M${QR_X} ${QR_MILIEU + 20} C${QR_X - 15} ${QR_MILIEU + 40} ${QR_X - 6} 212 380 238`,
];

/** Animation signature construite à partir de la matrice QR illustrative et des tracés originaux du logo. */
export default function LoginBrandAnimation() {
  const sceneRef = useRef<SVGSVGElement>(null);

  useEffect(() => {
    const scene = sceneRef.current;
    const reducedMotion = window.matchMedia('(prefers-reduced-motion: reduce)');
    if (!scene) return;

    const syncMotionPreference = () => {
      if (reducedMotion.matches) {
        scene.pauseAnimations();
        scene.setCurrentTime(1.5);
      } else {
        scene.unpauseAnimations();
      }
    };

    syncMotionPreference();
    reducedMotion.addEventListener('change', syncMotionPreference);
    return () => reducedMotion.removeEventListener('change', syncMotionPreference);
  }, []);

  return (
    <div className="login-brand-scene" role="img" aria-label="Un QR code est scanné, puis les avis qu’il recueille rejoignent le symbole IKAN AI et deviennent de l’information">
      <svg ref={sceneRef} className="login-brand-svg" viewBox="0 0 520 300" aria-hidden="true" focusable="false">
        <defs>
          <linearGradient id="login-ikan-lime" x1="0" y1="0" x2="1" y2="1">
            <stop offset="0" stopColor="#c4d600" />
            <stop offset="1" stopColor="#a8c900" />
          </linearGradient>
          <linearGradient id="login-ikan-deep" x1="0" y1="0" x2="0.9" y2="1">
            <stop offset="0" stopColor="#438736" />
            <stop offset="1" stopColor="#286b34" />
          </linearGradient>
        </defs>

        <g className="login-brand-signature" transform="translate(60 0)">
          <g className="login-brand-module login-brand-module--lime">
            <path className="login-brand-extrusion" d="M157 12 282 84v150l-115 66V154L41 83 150 12Z" transform="translate(0 8)" />
            <path fill="url(#login-ikan-lime)" fillRule="evenodd" d="M150 4 275 76v150l-115 66V146L34 74Zm0 53-22 13 78 46v97l23-14v-96Z" />
          </g>
          <g className="login-brand-module login-brand-module--green">
            <path className="login-brand-extrusion" d="m30 99 115 66v134L30 233Z" transform="translate(0 8)" />
            <path fill="url(#login-ikan-deep)" d="m23 91 115 66v134L23 225Z" />
          </g>
          <g className="login-brand-flows" aria-hidden="true">
            <path className="login-brand-trail login-brand-trail--one" pathLength="100" d="M320 70 C276 72 241 105 208 128 C185 144 165 150 151 153">
              <animate attributeName="stroke-dashoffset" dur={DUREE} repeatCount="indefinite" values="14;14;-86;-86" keyTimes="0;.32;.6;1" />
              <animate attributeName="opacity" dur={DUREE} repeatCount="indefinite" values="0;0;.62;.62;0;0" keyTimes="0;.32;.36;.54;.6;1" />
            </path>
            <circle className="login-brand-head login-brand-head--one" r="2.8">
              <animateMotion dur={DUREE} repeatCount="indefinite" calcMode="linear" keyPoints="0;0;1;1" keyTimes="0;.32;.6;1" path="M320 70 C276 72 241 105 208 128 C185 144 165 150 151 153" />
              <animate attributeName="opacity" dur={DUREE} repeatCount="indefinite" values="0;0;.95;.95;0;0" keyTimes="0;.32;.36;.54;.6;1" />
            </circle>
            <path className="login-brand-trail login-brand-trail--two" pathLength="100" d="M324 151 C270 138 226 169 194 163 C176 159 162 155 151 153">
              <animate attributeName="stroke-dashoffset" dur={DUREE} repeatCount="indefinite" values="14;14;-86;-86" keyTimes="0;.36;.64;1" />
              <animate attributeName="opacity" dur={DUREE} repeatCount="indefinite" values="0;0;.6;.6;0;0" keyTimes="0;.36;.4;.58;.64;1" />
            </path>
            <circle className="login-brand-head login-brand-head--two" r="2.5">
              <animateMotion dur={DUREE} repeatCount="indefinite" calcMode="linear" keyPoints="0;0;1;1" keyTimes="0;.36;.64;1" path="M324 151 C270 138 226 169 194 163 C176 159 162 155 151 153" />
              <animate attributeName="opacity" dur={DUREE} repeatCount="indefinite" values="0;0;.9;.9;0;0" keyTimes="0;.36;.4;.58;.64;1" />
            </circle>
            <path className="login-brand-trail login-brand-trail--three" pathLength="100" d="M320 238 C276 220 238 190 204 174 C182 164 164 158 151 153">
              <animate attributeName="stroke-dashoffset" dur={DUREE} repeatCount="indefinite" values="14;14;-86;-86" keyTimes="0;.4;.68;1" />
              <animate attributeName="opacity" dur={DUREE} repeatCount="indefinite" values="0;0;.62;.62;0;0" keyTimes="0;.4;.44;.62;.68;1" />
            </path>
            <circle className="login-brand-head login-brand-head--three" r="2.8">
              <animateMotion dur={DUREE} repeatCount="indefinite" calcMode="linear" keyPoints="0;0;1;1" keyTimes="0;.4;.68;1" path="M320 238 C276 220 238 190 204 174 C182 164 164 158 151 153" />
              <animate attributeName="opacity" dur={DUREE} repeatCount="indefinite" values="0;0;.95;.95;0;0" keyTimes="0;.4;.44;.62;.68;1" />
            </circle>
          </g>
        </g>

        <g className="login-brand-bridges" aria-hidden="true">
          {BRIDGES.map((path) => (
            <path className="login-brand-bridge" pathLength="100" d={path} key={path}>
              <animate attributeName="opacity" dur={DUREE} repeatCount="indefinite" values="0;0;.55;.55;0;0" keyTimes="0;.25;.29;.43;.48;1" />
              <animate attributeName="stroke-dashoffset" dur={DUREE} repeatCount="indefinite" values="100;100;0;0;100;100" keyTimes="0;.25;.31;.43;.48;1" />
            </path>
          ))}
        </g>

        <g className="login-brand-qr" transform={`translate(${QR_X} ${QR_Y}) scale(${QR_SCALE})`} aria-hidden="true">
          <rect className="login-brand-qr-plate" width="25" height="25" rx="1.15">
            <animate attributeName="opacity" dur={DUREE} repeatCount="indefinite" values="0;0;.94;.94;0;0" keyTimes="0;.01;.035;.255;.43;1" />
          </rect>
          {ILLUSTRATIVE_QR.map((row, index) => {
            const progress = index / (QR_SIZE - 1);
            const start = 0.005 + progress * 0.145;
            const end = start + 0.012;
            const times = `0;${start.toFixed(4)};${end.toFixed(4)};.255;.275;.43;1`;
            const activeColumn = row.findIndex(Boolean);
            const pulseTime = 0.194 + progress * 0.038;
            return (
              <g className="login-brand-qr-row" key={index}>
                {row.flatMap((active, column) => active ? [
                  <rect key={column} x={column + 2} y={index + 2} width=".86" height=".86" rx=".045" />,
                ] : [])}
                {activeColumn >= 0 && index % 2 === 0 && (
                  <rect className="login-brand-qr-response" x={activeColumn + 2} y={index + 2} width=".86" height=".86" rx=".045">
                    <animate attributeName="opacity" dur={DUREE} repeatCount="indefinite" values="0;0;.52;0;0" keyTimes={`0;${(pulseTime - .006).toFixed(4)};${pulseTime.toFixed(4)};${(pulseTime + .009).toFixed(4)};1`} />
                  </rect>
                )}
                <animate attributeName="opacity" dur={DUREE} repeatCount="indefinite" values="0;0;1;1;1;0;0" keyTimes={times} />
                <animateTransform attributeName="transform" type="translate" dur={DUREE} repeatCount="indefinite" values={`7 0;7 0;0 0;0 0;-3 0;-7 0;-7 0`} keyTimes={times} />
              </g>
            );
          })}
          <g className="login-brand-qr-scan">
            <rect x="1.5" y="2.3" width="22" height=".42" rx=".21" />
            <animateMotion dur={DUREE} repeatCount="indefinite" calcMode="linear" keyPoints="0;0;1;1;1" keyTimes="0;.1875;.245;.265;1" path="M0 0 L0 20" />
            <animate attributeName="opacity" dur={DUREE} repeatCount="indefinite" values="0;0;.82;.82;0;0" keyTimes="0;.1875;.194;.235;.25;1" />
          </g>
        </g>

        <g className="login-brand-data-packets" aria-hidden="true">
          {DATA_PACKETS.map(({ id, path, fraction }) => (
            <rect className="login-brand-data-packet" x="-1" y="-1" width="2" height="2" rx=".18" key={id}>
              <animateMotion dur={DUREE} repeatCount="indefinite" calcMode="linear" keyPoints={`0;0;${fraction};1;1;1`} keyTimes="0;.255;.45;.66;.685;1" path={path} />
              <animate attributeName="opacity" dur={DUREE} repeatCount="indefinite" values="0;0;.95;.7;0;0" keyTimes="0;.25;.29;.45;.66;1" />
            </rect>
          ))}
        </g>
      </svg>
    </div>
  );
}
