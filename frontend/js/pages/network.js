import { api, h, fmt, ico, post, patch, del, safe } from "../util.js";
import { title, panelHead } from "./shared.js";

export default function network(root) {
  const devs = h("tbody"), out = h("pre", { class: "logbox" }), targets = h("div", { class: "rows" }), info = h("div", { class: "dim" });
  const host = h("input", { placeholder: "hôte ou IP (ex. 1.1.1.1)", value: "1.1.1.1" });
  const run = (label, path, body = () => ({ host: host.value })) => h("button", { class: "btn", onclick: async () => { out.textContent = "…"; const r = await safe(() => post(path, body())); if (r) out.textContent = r.output ?? JSON.stringify(r, null, 2); else out.textContent = ""; } }, label);
  const scanBtn = h("button", { class: "btn solid", onclick: async () => { scanBtn.disabled = true; await safe(() => post("/api/network/scan"), "Scan terminé"); scanBtn.disabled = false; load(); } }, ico("refresh"), "Scanner le réseau");
  root.append(title("// 0.5 · réseau", "Network Manager", scanBtn),
    h("div", { class: "mosaic" }, h("div", { class: "panel" }, panelHead("01", "Appareils du réseau", "table ARP + balayage du /24"), info,
      h("table", { style: "margin-top:12px" }, h("thead", {}, h("tr", {}, ...["", "IP", "MAC", "Nom", "Vu", ""].map((t) => h("th", {}, t)))), devs))),
    h("div", { class: "mosaic cols-21" },
      h("div", { class: "panel" }, panelHead("02", "Diagnostic"), h("div", { style: "display:flex;gap:8px;flex-wrap:wrap;margin-bottom:12px" }, h("div", { style: "flex:1;min-width:200px" }, host),
        run("Ping", "/api/network/ping"), run("Traceroute", "/api/network/traceroute"), run("DNS", "/api/network/dns"),
        run("TCP 443", "/api/network/tcp", () => ({ host: host.value, port: 443 })), run("Scan ports", "/api/network/portscan")), out),
      h("div", { class: "panel" }, panelHead("03", "Cibles autorisées", "pour le scan de ports"), targets,
        h("button", { class: "btn sm", style: "margin-top:12px", onclick: async () => { const t = prompt("Machine à autoriser (IP ou nom)"); if (t) { await safe(() => post("/api/network/targets", { host: t }), "Cible ajoutée"); load(); } } }, ico("plus"), "Ajouter"))));
  async function load() {
    const [d, t, i] = await Promise.all([api("/api/network/devices"), api("/api/network/targets"), api("/api/network/info")]);
    info.textContent = `Réseaux : ${i.networks.join(", ") || "?"} · DNS : ${i.resolvers.join(", ") || "indisponible"}`;
    devs.replaceChildren(...d.map((x) => h("tr", {}, h("td", {}, h("span", { class: "led" + (x.online ? " on" : "") })), h("td", {}, x.ip), h("td", { class: "dim" }, x.mac),
      h("td", {}, x.name || "", " ", x.known ? null : h("span", { class: "tag warn" }, "inconnu")), h("td", { class: "dim" }, fmt.ago(x.last_seen)),
      h("td", { class: "r", style: "white-space:nowrap" }, h("button", { class: "btn sm", onclick: async () => { const n = prompt("Nom de l'appareil", x.name || ""); if (n !== null) { await safe(() => patch("/api/network/devices/" + encodeURIComponent(x.mac), { name: n, known: true })); load(); } } }, ico("edit")), " ",
        x.known ? null : h("button", { class: "btn sm", onclick: async () => { await safe(() => patch("/api/network/devices/" + encodeURIComponent(x.mac), { known: true })); load(); } }, ico("check"))))));
    targets.replaceChildren(...(t.length ? t.map((x) => h("div", { style: "grid-template-columns:1fr auto" }, x.host, h("button", { class: "btn sm", onclick: async () => { await safe(() => del("/api/network/targets/" + encodeURIComponent(x.host))); load(); } }, ico("x")))) : [h("p", { class: "dim" }, "Aucune. Un scan de ports n'est possible que sur ces machines ou sur un appareil connu du réseau.")]));
  }
  load();
}
