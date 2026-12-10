// Composants graphiques : jauge à crans, sparkline, courbe interactive. SVG maison, zéro dépendance.
import { h } from "./util.js";

/** Jauge à crans : .set(valeur 0-100, couleur) */
export function ticks() {
  const fill = h("b");
  const el = h("div", { class: "ticks" }, fill);
  return { el, set(v, color) { fill.style.width = Math.max(0, Math.min(100, v ?? 0)) + "%"; if (color) fill.style.setProperty("--c", color); } };
}

/** Mini courbe : .set(tableau de nombres) */
export function sparkline(color = "var(--signal)") {
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  svg.setAttribute("class", "spark");
  svg.setAttribute("viewBox", "0 0 200 34");
  svg.setAttribute("preserveAspectRatio", "none");
  return {
    el: svg,
    set(values, max) {
      const v = values.filter((x) => x != null);
      if (v.length < 2) return;
      const top = max ?? Math.max(...v, 1);
      const pts = v.map((y, i) => `${((i / (v.length - 1)) * 200).toFixed(1)},${(32 - (y / top) * 30).toFixed(1)}`);
      svg.innerHTML = `<polyline points="${pts.join(" ")}" fill="none" stroke="${color}" stroke-width="1.4" vector-effect="non-scaling-stroke"/>` +
        `<polygon points="0,34 ${pts.join(" ")} 200,34" fill="${color}" opacity=".08"/>`;
    },
  };
}

/** Courbe à survol. series: [{key,label,color}], points: [{ts,...}] */
export function lineChart(initial = {}) {
  const opts = { height: 240, unit: "", format: (v) => v.toFixed(1), max: null, ...initial };
  const box = h("div", { class: "chart" });
  const tip = h("div", { class: "tip" });
  box.append(tip);
  let data = [], series = [], svg = null;

  function draw() {
    box.querySelector("svg")?.remove();
    const { unit, format, max } = opts;
    const W = box.clientWidth || 600, H = opts.height, L = 44, B = 22, T = 8, R = 8;
    const vals = data.flatMap((p) => series.map((s) => p[s.key])).filter((v) => v != null);
    if (data.length < 2 || !vals.length) {
      box.insertAdjacentHTML("afterbegin", `<svg viewBox="0 0 ${W} ${H}" height="${H}"><text font-family="monospace" x="${W / 2}" y="${H / 2}" fill="#8a867b" font-size="11" text-anchor="middle" letter-spacing="2">PAS ENCORE DE DONNÉES</text></svg>`);
      return;
    }
    const top = max ?? niceCeil(Math.max(...vals));
    const t0 = data[0].ts, t1 = data[data.length - 1].ts || t0 + 1;
    const X = (ts) => L + ((ts - t0) / Math.max(t1 - t0, 1)) * (W - L - R);
    const Y = (v) => T + (1 - v / top) * (H - T - B);
    let g = "";
    for (let i = 0; i <= 4; i++) {
      const v = (top / 4) * i, y = Y(v);
      g += `<line x1="${L}" x2="${W - R}" y1="${y}" y2="${y}" stroke="#26251f" stroke-dasharray="${i ? "2 4" : "0"}"/>` +
           `<text x="${L - 8}" y="${y + 3}" fill="#55524a" font-size="10" text-anchor="end">${format(v)}</text>`;
    }
    for (let i = 0; i <= 4; i++) {
      const ts = t0 + ((t1 - t0) / 4) * i;
      g += `<text x="${X(ts)}" y="${H - 5}" fill="#55524a" font-size="10" text-anchor="${i === 0 ? "start" : i === 4 ? "end" : "middle"}">${new Date(ts * 1000).toLocaleTimeString("fr-FR", { hour: "2-digit", minute: "2-digit" })}</text>`;
    }
    for (const s of series) {
      const pts = data.filter((p) => p[s.key] != null).map((p) => `${X(p.ts).toFixed(1)},${Y(p[s.key]).toFixed(1)}`);
      if (pts.length < 2) continue;
      g += `<polygon points="${L},${H - B} ${pts.join(" ")} ${W - R},${H - B}" fill="${s.color}" opacity=".07"/>` +
           `<polyline points="${pts.join(" ")}" fill="none" stroke="${s.color}" stroke-width="1.5"/>`;
    }
    g += `<line id="cur" y1="${T}" y2="${H - B}" stroke="#ece7da" opacity="0"/>`;
    box.insertAdjacentHTML("afterbegin", `<svg viewBox="0 0 ${W} ${H}" height="${H}" font-family="Cascadia Mono, Consolas, monospace">${g}</svg>`);
    svg = box.querySelector("svg");
    const cur = svg.querySelector("#cur");
    svg.onmousemove = (e) => {
      const r = svg.getBoundingClientRect(), x = e.clientX - r.left;
      const ts = t0 + ((x - L) / (W - L - R)) * (t1 - t0);
      const p = data.reduce((a, b) => (Math.abs(b.ts - ts) < Math.abs(a.ts - ts) ? b : a));
      cur.setAttribute("x1", X(p.ts)); cur.setAttribute("x2", X(p.ts)); cur.setAttribute("opacity", ".35");
      tip.style.display = "block"; tip.style.left = Math.min(Math.max(X(p.ts), 70), W - 70) + "px";
      tip.textContent = new Date(p.ts * 1000).toLocaleTimeString("fr-FR") + "  " +
        series.map((s) => `${s.label} ${p[s.key] == null ? "—" : format(p[s.key]) + unit}`).join("  ");
    };
    svg.onmouseleave = () => { cur.setAttribute("opacity", "0"); tip.style.display = "none"; };
  }
  new ResizeObserver(() => data.length && draw()).observe(box);
  return { el: box, set(d, s, o) { data = d; series = s; if (o) Object.assign(opts, { max: null, ...o }); draw(); } };
}

function niceCeil(v) {
  if (v <= 0) return 1;
  const p = 10 ** Math.floor(Math.log10(v)), n = v / p;
  return (n <= 1 ? 1 : n <= 2 ? 2 : n <= 5 ? 5 : 10) * p;
}
