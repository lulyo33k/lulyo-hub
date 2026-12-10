import { api, h, fmt, ico, post, put, del, safe } from "../util.js";
import { title, panelHead } from "./shared.js";

export default function vpn(root) {
  const srv = h("div"), list = h("tbody"), qr = h("div");
  root.append(title("// 0.5 · réseau", "VPN Manager (WireGuard)", h("button", { class: "btn solid", onclick: add }, ico("plus"), "Nouveau client")),
    h("div", { class: "mosaic cols-21" }, h("div", { class: "panel" }, panelHead("01", "Clients"),
      h("table", {}, h("thead", {}, h("tr", {}, ...["", "Nom", "Adresse", "Trafic", "Dernier contact", ""].map((t) => h("th", {}, t)))), list)),
      h("div", { class: "panel" }, panelHead("02", "Serveur"), srv, qr)));

  async function load() {
    const s = await api("/api/vpn/server");
    srv.replaceChildren(
      s.wg_available ? null : h("div", { class: "notice", style: "padding:10px;margin-bottom:12px" }, "WireGuard n'est pas installé ici : les configurations sont générées mais pas appliquées."),
      s.initialized ? h("div", { class: "rows" }, ...[["Endpoint", `${s.endpoint}:${s.port}`], ["Sous-réseau", s.subnet], ["DNS", s.dns], ["Interface WAN", s.wan]].map(([a, b]) => h("div", { style: "grid-template-columns:1fr auto" }, h("span", { class: "dim" }, a), h("span", {}, b))))
        : h("p", { class: "dim" }, "Serveur non initialisé."),
      h("button", { class: "btn sm", style: "margin-top:12px", onclick: () => init(s) }, ico("edit"), s.initialized ? "Modifier" : "Initialiser"));
    if (!s.initialized) return list.replaceChildren();
    const c = await api("/api/vpn/clients");
    list.replaceChildren(...c.map((x) => h("tr", { style: x.revoked ? "opacity:.45" : "" },
      h("td", {}, h("span", { class: "led" + (x.connected ? " on" : "") })), h("td", {}, x.name, x.revoked ? h("span", { class: "tag bad", style: "margin-left:8px" }, "révoqué") : null), h("td", { class: "dim" }, x.address),
      h("td", { class: "dim" }, x.rx != null ? `↓${fmt.bytes(x.rx)} ↑${fmt.bytes(x.tx)}` : "—"), h("td", { class: "dim" }, x.handshake ? fmt.ago(x.handshake) : "jamais"),
      h("td", { class: "r", style: "white-space:nowrap" }, x.revoked ? null : [
        h("button", { class: "btn sm", title: "QR code", onclick: () => qr.replaceChildren(h("div", { style: "background:#fff;padding:8px;margin-top:14px" }, h("img", { src: `/api/vpn/clients/${x.id}/qr?t=${Date.now()}`, style: "width:100%" })), h("p", { class: "dim", style: "font-size:11px;margin-top:6px" }, "Scanne avec l'app WireGuard. Ce code contient la clé privée du client.")) }, ico("qr")), " ",
        h("a", { class: "btn sm", title: "Télécharger .conf", href: `/api/vpn/clients/${x.id}/config` }, ico("download")), " ",
        h("button", { class: "btn sm", title: "Nouvelles clés", onclick: async () => { if (confirm("Régénérer les clés ? L'ancienne configuration cessera de fonctionner.")) { await safe(() => post(`/api/vpn/clients/${x.id}/rotate`), "Clés régénérées"); load(); } } }, ico("refresh")), " ",
        h("button", { class: "btn sm", title: "Révoquer", onclick: async () => { if (confirm(`Révoquer ${x.name} ?`)) { await safe(() => post(`/api/vpn/clients/${x.id}/revoke`), "Client révoqué"); load(); } } }, ico("lock"))]),
      x.revoked ? h("button", { class: "btn sm", onclick: async () => { await safe(() => del("/api/vpn/clients/" + x.id)); load(); } }, ico("trash")) : null)));
  }
  async function init(s) {
    const endpoint = prompt("Adresse publique du Hub (IP ou nom DNS, ex. monpi.duckdns.org)", s.endpoint || ""); if (!endpoint) return;
    const port = Number(prompt("Port UDP", s.port || 51820)), subnet = prompt("Sous-réseau VPN", s.subnet || "10.8.0.0/24"), wan = prompt("Interface réseau du Pi (eth0, wlan0…)", s.wan || "eth0");
    const r = await safe(() => put("/api/vpn/server", { endpoint, port, subnet, wan, dns: s.dns || "1.1.1.1" })); if (r) { import("../util.js").then((u) => u.toast(r.apply)); load(); }
  }
  async function add() {
    const name = prompt("Nom du client (ex. telephone-lulyo)"); if (!name) return;
    const r = await safe(() => post("/api/vpn/clients", { name })); if (r) { import("../util.js").then((u) => u.toast(r.apply)); load(); }
  }
  load();
  const t = setInterval(load, 10000);
  return () => clearInterval(t);
}
