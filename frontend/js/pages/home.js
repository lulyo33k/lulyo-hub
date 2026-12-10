import { api, h, fmt, ico } from "../util.js";
import { onLive } from "../live.js";
import { lineChart } from "../charts.js";
import { title, panelHead, readouts, diskRows } from "./shared.js";

export default async function home(root, ctx) {
  const reads = readouts();
  const chart = lineChart({ height: 220, unit: "%", format: (v) => v.toFixed(0), max: 100 });
  const disks = h("div"), svc = h("div"), notes = h("div");

  root.append(
    title("// salle de contrôle", "Vue d'ensemble"),
    reads.el,
    h("div", { class: "mosaic cols-21" },
      h("div", { class: "panel" }, panelHead("05", "CPU · Mémoire", "dernière heure"), chart.el),
      h("div", { class: "panel" }, panelHead("06", "Stockage"), disks)),
    h("div", { class: "mosaic cols-3" },
      h("div", { class: "panel" }, panelHead("07", "Services", h("a", { href: "#/services", style: "color:inherit" }, "gérer →")), svc),
      h("div", { class: "panel" }, panelHead("08", "Dernières alertes", h("a", { href: "#/notifications", style: "color:inherit" }, "tout voir →")), notes),
      h("div", { class: "panel" }, panelHead("09", "Modules"), moduleList(ctx.modules))),
  );

  let drawn = 0;
  const off = onLive(({ m }) => {
    reads.update(m);
    if (m.disks && JSON.stringify(m.disks.map((d) => d.mount + Math.round(d.percent))) !== drawn) {
      drawn = JSON.stringify(m.disks.map((d) => d.mount + Math.round(d.percent)));
      disks.replaceChildren(diskRows(m.disks));
    }
  });

  const refreshChart = async () => chart.set(await api("/api/system/history?range=1h"),
    [{ key: "cpu", label: "CPU", color: "#ff5a1f" }, { key: "ram", label: "RAM", color: "#ece7da" }]);
  // (options du graphique fixées à la création : 0-100 %)
  refreshChart();
  const timer = setInterval(refreshChart, 20000);

  api("/api/services").then(({ available, services }) => {
    if (!available) return svc.replaceChildren(h("p", { class: "dim" }, "systemd indisponible sur cette machine (mode développement)."));
    svc.replaceChildren(h("div", { class: "rows" }, ...services.map((s) =>
      h("div", { style: "grid-template-columns:12px 1fr auto" },
        h("span", { class: "led" + (s.active === "active" ? " on" : ""), style: s.active === "failed" ? "background:var(--bad)" : "" }),
        h("span", {}, s.unit), h("span", { class: "dim" }, s.installed ? s.active : "absent")))));
  }).catch(() => {});

  api("/api/notifications?limit=4").then(({ items }) => {
    notes.replaceChildren(items.length
      ? h("div", { class: "rows" }, ...items.map((n) => h("div", { style: "grid-template-columns:1fr" },
          h("span", { class: n.level === "error" ? "bad" : n.level === "warn" ? "warn" : "" }, n.title),
          h("span", { class: "dim", style: "font-size:11px" }, fmt.ago(n.ts)))))
      : h("p", { class: "dim" }, "Aucune alerte. Le Pi se tient bien."));
  }).catch(() => {});

  return () => { off(); clearInterval(timer); };
}

function moduleList(modules) {
  return h("div", { class: "rows" }, ...modules.map((m) =>
    h("div", { style: "grid-template-columns:20px 1fr auto" },
      h("span", { class: m.status === "active" ? "sig" : "faint" }, ico(m.icon)),
      m.status === "active" ? h("a", { href: "#/" + m.id, style: "color:inherit;text-decoration:none" }, m.name) : h("span", { class: "dim" }, m.name),
      h("span", { class: "up " + (m.status === "active" ? "ok" : "faint") }, m.status === "active" ? "en ligne" : "v" + m.version))));
}
