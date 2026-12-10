import { api, h, fmt } from "../util.js";
import { onLive } from "../live.js";
import { lineChart } from "../charts.js";
import { title, panelHead, readouts, diskRows } from "./shared.js";

const METRICS = {
  cpu: { label: "CPU", unit: "%", series: [{ key: "cpu", label: "CPU", color: "#ff5a1f" }], format: (v) => v.toFixed(0), max: 100 },
  ram: { label: "RAM", unit: "%", series: [{ key: "ram", label: "RAM", color: "#ece7da" }], format: (v) => v.toFixed(0), max: 100 },
  temp: { label: "Température", unit: "°", series: [{ key: "temp", label: "Temp", color: "#ffbe2e" }], format: (v) => v.toFixed(0) },
  net: { label: "Réseau", unit: "", series: [{ key: "rx", label: "↓", color: "#b8f13c" }, { key: "tx", label: "↑", color: "#ff5a1f" }],
    format: (v) => fmt.bytes(v).replace(" ", "") },
};

export default function system(root) {
  const reads = readouts();
  let metric = "cpu", range = "1h";
  const chart = lineChart({ height: 260 });
  const cores = h("div", { class: "cores" }), disks = h("div"), info = h("div", { class: "rows" });
  const procBody = h("tbody");
  const metricTabs = h("div", { class: "tabs" }), rangeTabs = h("div", { class: "tabs" });

  function tabs(el, items, current, onPick) {
    el.replaceChildren(...Object.entries(items).map(([k, label]) =>
      h("button", { class: k === current ? "on" : "", onclick: () => { onPick(k); } }, label)));
  }
  const drawTabs = () => {
    tabs(metricTabs, Object.fromEntries(Object.entries(METRICS).map(([k, v]) => [k, v.label])), metric, (k) => { metric = k; drawTabs(); loadChart(); });
    tabs(rangeTabs, { "1h": "1 h", "24h": "24 h", "7d": "7 j" }, range, (k) => { range = k; drawTabs(); loadChart(); });
  };
  async function loadChart() {
    const m = METRICS[metric];
    const data = await api(`/api/system/history?range=${range}`);
    chart.set(data, m.series, { unit: m.unit, format: m.format, max: m.max ?? null });
  }

  root.append(
    title("// 0.2 · serveur", "System Monitor"),
    reads.el,
    h("div", { class: "mosaic" }, h("div", { class: "panel" },
      panelHead("05", "Historique", null),
      h("div", { style: "display:flex;gap:12px;flex-wrap:wrap;margin:-4px 0 14px" }, metricTabs, rangeTabs),
      chart.el)),
    h("div", { class: "mosaic cols-21" },
      h("div", { class: "panel" }, panelHead("06", "Cœurs"), cores),
      h("div", { class: "panel" }, panelHead("07", "Stockage"), disks)),
    h("div", { class: "mosaic cols-21" },
      h("div", { class: "panel" }, panelHead("08", "Processus actifs", "top 20 · CPU"),
        h("table", {}, h("thead", {}, h("tr", {}, h("th", {}, "PID"), h("th", {}, "Nom"), h("th", {}, "Utilisateur"),
          h("th", { class: "r" }, "CPU"), h("th", { class: "r" }, "RAM"))), procBody)),
      h("div", { class: "panel" }, panelHead("09", "Machine"), info)),
  );
  drawTabs(); loadChart();

  let coreCount = 0, diskKey = "";
  const off = onLive(({ m }) => {
    reads.update(m);
    if (!m.cpu) return;
    if (coreCount !== m.cpu.cores.length) {
      coreCount = m.cpu.cores.length;
      cores.replaceChildren(...m.cpu.cores.map((_, i) => h("div", { class: "core" },
        h("div", { class: "col" }, h("b")), h("div", { class: "up dim" }, "C" + i), h("div", { class: "num v" }, "0"))));
    }
    [...cores.children].forEach((c, i) => {
      const v = m.cpu.cores[i];
      c.querySelector("b").style.height = v + "%"; c.querySelector(".v").textContent = v.toFixed(0) + "%";
    });
    const k = m.disks.map((d) => d.mount + Math.round(d.percent)).join();
    if (k !== diskKey) { diskKey = k; disks.replaceChildren(diskRows(m.disks)); }
    const row = (a, b) => h("div", { style: "grid-template-columns:1fr auto" }, h("span", { class: "dim" }, a), h("span", {}, b));
    info.replaceChildren(row("Hôte", m.hostname), row("Système", m.platform), row("Uptime", fmt.dur(m.uptime)),
      row("Processus", m.processes), row("Swap", m.ram.swap_percent.toFixed(0) + " %"),
      row("Réseau reçu (total)", fmt.bytes(m.net.rx_total)), row("Réseau émis (total)", fmt.bytes(m.net.tx_total)));
  });

  async function loadProcs() {
    const procs = await api("/api/system/processes?limit=20");
    procBody.replaceChildren(...procs.map((p) => h("tr", {},
      h("td", { class: "dim" }, p.pid), h("td", {}, p.name), h("td", { class: "dim" }, (p.user || "").split("\\").pop()),
      h("td", { class: "r num", style: "font-size:15px" }, p.cpu.toFixed(1) + "%"), h("td", { class: "r dim" }, fmt.bytes(p.mem)))));
  }
  loadProcs();
  const t1 = setInterval(loadProcs, 4000), t2 = setInterval(loadChart, 30000);
  return () => { off(); clearInterval(t1); clearInterval(t2); };
}
