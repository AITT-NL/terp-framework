import type { LookAppearance } from "@terpjs/contract/looks";

// Original, decorative shapes. The containing surface supplies both colours.
// No text, external assets, identifiers or motion. Several previews can coexist.
type Scene = Exclude<LookAppearance["signIn"], "card">;
const series = (length: number) => Array.from({ length }, (_, i) => i);

function Drawing({ scene }: { scene: Scene }) {
  switch (scene) {
    case "coast":
      return (
        <>
          <circle cx="421" cy="182" r="70" opacity=".76" />
          <path opacity=".13" d="M0 320 Q130 130 310 300T600 250V600H0Z" />
          <path opacity=".28" d="M0 355 Q130 320 280 351 Q430 388 600 272V600H0Z" />
          <path d="M301 125L168 322Q226 310 301 338Z M315 190V337Q364 315 428 326Z M159 344Q300 366 443 344L393 381H202Z" />
          <g fill="none" stroke="currentColor" strokeLinecap="round">
            {series(15).map(i => <path key={i} strokeWidth={2 + i * .28} opacity={.9 - .05 * i}
              d={`M-20 ${381 + i * 18} q80 -22 160 0t160 0t160 0t160 0`} />)}
            <path strokeWidth="4" d="M150 154q12 -6 22 4q5 -13 18 -15 M178 182q9 -5 16 3q5 -10 14 -11" />
          </g>
        </>
      );
    case "masthead":
      return (
        <g fill="none" stroke="currentColor" strokeWidth="2">
          {series(7).map(i => <path key={i} opacity={i === 3 ? 1 : .45}
            d={`M${i * 90 - 12} 425V310a42 42 0 0 1 84 0v115m-90 -157h96m-91 -7h86`} />)}
          <path d="M249 260L300 231L351 260ZM0 255H242L300 222L358 255H600M0 420H600" />
          <circle cx="300" cy="302" r="15" />
        </g>
      );
    case "signal":
      return (
        <>
          <g opacity=".17" stroke="currentColor">
            {series(31).map(i => <path key={i} d={`M${20*i} 0v600 M0 ${20*i}h600`} />)}
          </g>
          <g fill="none" stroke="currentColor">
            {series(7).map(i => <path key={i} opacity={.75 - i * .095} strokeWidth="1.6"
              transform={`translate(0 ${i*10})`}
              d="M0 275H35L50 256L64 302L84 214L102 340L120 275H455L470 246L484 321L515 205L532 345L554 275H600" />)}
          </g>
        </>
      );
    case "petals":
      return (
        <g transform="translate(195 300)">
          {series(12).map(i => <path key={i} transform={`rotate(${i * 30})`}
            opacity={.12 + (i % 3) * .17} d="M0 0C-8 -123 -166 -265 -66 -362C95 -489 211 -231 0 0" />)}
          <circle r="49" />
        </g>
      );
    case "compass":
      return (
        <g transform="translate(300 300)">
          <g fill="none" stroke="currentColor">
            {series(7).map(i => <circle key={i} r={58 + i * 44} opacity={i === 3 ? .85 : .2} />)}
            {series(72).map(i => <path key={i} d={i % 6 ? "M0 -199v8" : "M0 -214v25"}
              transform={`rotate(${i * 5})`} strokeWidth={i % 6 ? 1 : 3} />)}
          </g>
          <g transform="rotate(32)">
            <path d="M0 -167L44 0L0 -20L-44 0Z" />
            <path opacity=".5" d="M0 167L44 0L0 20L-44 0Z" />
            <circle r="10" />
          </g>
        </g>
      );
    case "leaves":
      return (
        <>
          {[0, 180].map(a => (
            <g key={a} transform={`rotate(${a} 300 300)`}>
              <path d="M-25 555Q125 365 86 83" fill="none" stroke="currentColor" strokeWidth="3" />
              {series(6).map(i => (
                <g key={i} transform={`translate(${94 - i*i*2.35} ${165 + i*58}) rotate(${i*6})`}>
                  <path opacity=".65" d="M0 0Q-72 -12 -88 -87Q-15 -85 0 0" />
                  <path opacity=".38" d="M0 30Q65 15 79 -56Q12 -44 0 30" />
                </g>
              ))}
            </g>
          ))}
        </>
      );
    case "orbit":
      return (
        <g transform="translate(300 300) rotate(-35)">
          <circle r="94" opacity=".22" />
          <circle r="76" />
          {series(9).map(i => <ellipse key={i} rx={155 + i * 32} ry={62 + i * 21}
            stroke="currentColor" strokeWidth="1.5" opacity={.85 - i*.085} fill="none" />)}
          <circle cx="-219" r="23" />
          <circle cy="-146" r="13" />
          <circle cx="283" r="31" opacity=".72" />
          <path d="M-80 -186l6 17 17 6-17 6-6 17-6-17-17-6 17-6ZM140 130l4 10 10 4-10 4-4 10-4-10-10-4 10-4Z" />
        </g>
      );
    case "weave":
      return (
        <g transform="rotate(-25 300 300)">
          {series(16).map(i => <path key={i} opacity={i % 3 === 0 ? .8 : .3}
            d={`M${i*60 - 160} -200v1000h35V-200Z`} />)}
          {series(16).map(i => <path key={i} opacity={i % 2 ? .4 : .8} stroke="currentColor"
            strokeWidth="30" strokeDasharray="84 36" strokeDashoffset={i % 2 ? 0 : 60}
            d={`M-180 ${i*60 - 160}h1000`} />)}
        </g>
      );
  }
}

export function LoginArt({ scene }: { scene: Scene }) {
  return (
    <div data-part="login-art" aria-hidden="true">
      <svg viewBox={scene === "masthead" ? "0 206 600 165" : "0 0 600 600"} fill="currentColor" focusable="false"
        preserveAspectRatio={scene === "leaves" ? "none" : scene === "masthead" ? "xMidYMid meet" : "xMidYMid slice"}>
        <Drawing scene={scene} />
      </svg>
    </div>
  );
}
