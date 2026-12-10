// Briques communes aux pages.
import { h, fmt, level } from "../util.js";
import { ticks, sparkline } from "../charts.js";

export function title(kicker, text, ...actions) {
  return h("div", { class: "title" },
    h("h1", {}, h("small", {}, kicker), text),
    h("div", { class: "actions" }, ...actions));
}

export function panelHead(index, label, right) {
  return h("div", { class: "ph" },
    h("span", { class: "up" }, h("span", { class: "idx" }, index), label),
    right ? h("span", { class: "up dim" }, right) : null);
}

/** Lecture numérique avec jauge à crans et sparkline. */
function readout(index, label, unit, color) {
  const val = h("div", { class: "val" }), sub = h("div", { class: "sub" });
  const gauge = ticks(), spark = sparkline(color);
  const trail = [];
  const el = h("div", { class: "panel readout" }, panelHead(index, label), val, sub, gauge.el, spark.el);
  return {
    el,
    update({ value, text, subtext, percent, max, c }) {
      val.replaceChildren(text ?? "—", h("small", {}, unit));
      sub.textContent = subtext ?? "";
      gauge.set(percent ?? 0, c);
      if (value != null) { trail.push(value); if (trail.length > 90) trail.shift(); spark.set(trail, max); }
    },
  };
}

/** Les 4 lectures principales (CPU, RAM, température, réseau), mises à jour via .update(snapshot). */
export function readouts() {
  const cpu = readout("01", "CPU", "%", "var(--signal)");
  const ram = readout("02", "Mémoire", "%", "var(--signal)");
  const tmp = readout("03", "Température", "°C", "var(--signal)");
  const net = readout("04", "Réseau", "", "var(--signal)");
  const el = h("div", { class: "mosaic cols-4" }, cpu.el, ram.el, tmp.el, net.el);
  return {
    el,
    update(m) {
      if (!m.cpu) return;
      cpu.update({ value: m.cpu.percent, text: m.cpu.percent.toFixed(0), percent: m.cpu.percent, max: 100,
        c: level(m.cpu.percent), subtext: `${m.cpu.count} cœurs · charge ${m.cpu.load.join(" ")}` });
      ram.update({ value: m.ram.percent, text: m.ram.percent.toFixed(0), percent: m.ram.percent, max: 100,
        c: level(m.ram.percent, 75, 90), subtext: `${fmt.bytes(m.ram.used)} / ${fmt.bytes(m.ram.total)}` });
      const t = m.temp;
      tmp.update({ value: t, text: t == null ? "—" : t.toFixed(1), percent: t == null ? 0 : (t / 100) * 100, max: 100,
        c: level(t ?? 0, 70, 80), subtext: t == null ? "Capteur indisponible sur cette machine" : "Seuil d'alerte 75 °C" });
      net.update({ value: m.net.rx + m.net.tx, text: fmt.bytes(m.net.rx).split(" ")[0],
        percent: 0, subtext: `↓ ${fmt.rate(m.net.rx)}   ↑ ${fmt.rate(m.net.tx)}` });
      // Le réseau affiche son unité dynamique.
      net.el.querySelector(".val small").textContent = fmt.bytes(m.net.rx).split(" ")[1] + "/s ↓";
      net.el.querySelector(".ticks").style.display = "none";
    },
  };
}

export function diskRows(disks) {
  if (!disks?.length) return h("p", { class: "dim" }, "Aucun disque détecté.");
  const rows = disks.map((d) => {
    const g = ticks();
    g.set(d.percent, level(d.percent, 80, 90));
    return h("div", { style: "grid-template-columns:1fr" },
      h("div", { style: "display:flex;justify-content:space-between;gap:10px" },
        h("span", {}, d.mount, " ", h("span", { class: "tag dim" }, d.kind)),
        h("span", { class: "num", style: "font-size:20px" }, d.percent.toFixed(0) + "%")),
      g.el,
      h("div", { class: "dim", style: "font-size:11.5px" }, `${fmt.bytes(d.used)} utilisés sur ${fmt.bytes(d.total)}`));
  });
  return h("div", { class: "rows" }, ...rows);
}
