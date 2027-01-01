// The same transparent silhouettes work at tab size and at the top of a rail.
// The app's inline mark follows the surrounding ink. A standalone SVG has its
// own colour scheme because the browser tab cannot inherit from the page.
export const marks = Object.freeze({
  fold: "M2 5h20l-5 5H2zm20 0h8L12 27H4zM16 27l14-17v9l-7 8Z",
  sails: "M15 2v20H2C8 17 12 10 15 2Zm3 4 12 16H18zM2 24q6 3 14 0t14 0q-4 5-11 5H9q-5 0-7-5Z",
  arch: "M2 28v-11a14 14 0 0 1 28 0v11h-5V17a9 9 0 0 0-18 0v11zm9 0V17a5 5 0 0 1 10 0v11h-4V17a1 1 0 0 0-2 0v11z",
  pulse: "M1 14h6v4H1zm8-8h5v20H9zm8-4h5v28h-5zm8 8h5v12h-5z",
  bloom: "M16 13C3-1 29-1 16 13Zm0 6C3 33 29 33 16 19ZM13 16C-1 3-1 29 13 16Zm6 0C33 3 33 29 19 16ZM14 14C-5 14 14-5 14 14Zm4 4c19 0 0 19 0 0ZM18 14C18-5 37 14 18 14ZM14 18C-5 18 14 37 14 18Z",
  compass: "M16 0l4 12 12 4-12 4-4 12-4-12L0 16l12-4zm0 10-6 6 6 6 6-6zM4 4l6 3-3 3zm24 0-3 6-3-3zM4 28l3-6 3 3zm24 0-6-3 3-3z",
  sprout: "M3 4Q17 5 15 21 3 19 3 4ZM29 2Q29 19 18 18 16 4 29 2ZM13 30Q17 18 31 21 26 31 13 30ZM1 20q10 0 10 10Q2 30 1 20Z",
  orbit: "M16 2a14 14 0 1 0 14 14h-5a9 9 0 1 1-9-9zm0 9a5 5 0 1 0 0 10 5 5 0 1 0 0-10m9-9a5 5 0 1 0 0 10 5 5 0 1 0 0-10",
  weave: "M3 3h7v16H3zm10 0h16v7H13zM3 22h16v7H3zm19-9h7v16h-7zM13 13h6v6h-6Z",
});

export function markSvg(mark) {
  if (typeof mark !== "string" || !Object.hasOwn(marks, mark)) throw new Error("Unknown brand mark");
  return `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 32 32" width="32" height="32">
  <style>
    path { fill: #31416c; }
    @media (prefers-color-scheme: dark) { path { fill: #b7c8ff; } }
  </style>
  <path fill-rule="evenodd" d="${marks[mark]}" />
</svg>\n`;
}
