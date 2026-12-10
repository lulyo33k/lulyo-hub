import { api, h, fmt, ico, post, del, safe, q } from "../util.js";
import { title, panelHead } from "./shared.js";

export default function pcstorage(root) {
  let dev = null, path = "";
  const devs = h("div", { class: "rows" }), browser = h("div"), transfers = h("tbody"), syncs = h("tbody");
  root.append(title("// 0.3 · cloud", "PC Storage"),
    h("p", { class: "dim", style: "margin:-8px 0 20px;max-width:75ch" }, "Les fichiers restent sur le PC. Seuls les dossiers autorisés dans l'agent sont visibles ; rien n'est copié sans ton ordre (transfert ou synchronisation)."),
    h("div", { class: "mosaic cols-21" },
      h("div", { class: "panel" }, panelHead("01", "Explorateur"), browser),
      h("div", { class: "panel" }, panelHead("02", "Mes PC"), devs)),
    h("div", { class: "mosaic cols-2" },
      h("div", { class: "panel" }, panelHead("03", "Transferts"), h("table", {}, transfers)),
      h("div", { class: "panel" }, panelHead("04", "Synchronisations PC → Pi", h("button", { class: "btn sm", onclick: addSync }, ico("plus"), "Ajouter")), h("table", {}, syncs))));

  async function loadDevs() {
    const list = (await api("/api/devices")).filter((d) => d.kind === "pc");
    devs.replaceChildren(...(list.length ? list.map((d) => h("div", { style: "grid-template-columns:12px 1fr auto" },
      h("span", { class: "led" + (d.online ? " on" : "") }), h("span", {}, d.name), h("button", { class: "btn sm", disabled: !d.online, onclick: () => { dev = d; path = ""; browse(); } }, "Parcourir")))
      : [h("p", { class: "dim" }, "Aucun PC appairé. Va dans « Appareils & Remote » pour en ajouter un.")]));
    if (!dev && list.find((d) => d.online)) { dev = list.find((d) => d.online); browse(); }
    if (!dev) browser.replaceChildren(h("div", { class: "empty" }, "Aucun PC en ligne"));
  }
  const join = (a, b) => (a ? a + "/" : "") + b;
  async function browse() {
    try {
      const r = await api(`/api/pcstorage/${dev.id}/list?path=${q(path)}`);
      const up = path.includes("/") ? path.split("/").slice(0, -1).join("/") : "";
      browser.replaceChildren(h("div", { class: "up dim", style: "margin-bottom:12px" }, dev.name + " : /" + path),
        h("table", {}, h("tbody", {}, path ? h("tr", {}, h("td", { colSpan: 3 }, h("a", { href: "#", style: "color:inherit", onclick: (e) => { e.preventDefault(); path = up; browse(); } }, "↑ dossier parent"))) : null,
          ...r.items.map((it) => h("tr", {},
            h("td", {}, h("a", { href: "#", style: "color:inherit;display:flex;gap:8px", onclick: (e) => { e.preventDefault(); if (it.type === "dir") { path = join(path, it.name); browse(); } } },
              h("span", { class: it.type === "dir" ? "sig" : "dim" }, ico(it.type === "dir" ? "folder" : "file")), it.name)),
            h("td", { class: "dim" }, it.type === "file" ? fmt.bytes(it.size) : ""),
            h("td", { class: "r", style: "white-space:nowrap" }, it.type === "file" ? [
              h("a", { class: "btn sm", title: "Télécharger", href: `/api/pcstorage/${dev.id}/download?path=${q(join(path, it.name))}` }, ico("download")), " ",
              h("button", { class: "btn sm", title: "Copier vers le cloud", onclick: async () => { const d = prompt("Dossier cloud de destination", "/" + (location.hash, "shared")); if (d) { await safe(() => post(`/api/pcstorage/${dev.id}/pull`, { path: join(path, it.name), dest: d }), "Transfert lancé"); loadTransfers(); } } }, ico("upload"))] : null))))));
    } catch (e) { browser.replaceChildren(h("div", { class: "notice" }, e.message)); }
  }
  async function loadTransfers() {
    const t = await api("/api/pcstorage/transfers");
    transfers.replaceChildren(...t.slice(0, 12).map((x) => h("tr", {}, h("td", { class: "dim" }, x.direction), h("td", {}, x.path.split(/[\\/]/).pop()), h("td", { class: "dim" }, x.device),
      h("td", { class: x.status === "error" ? "bad" : x.status === "done" ? "ok" : "warn" }, x.status === "running" && x.size ? Math.round((x.done / x.size) * 100) + " %" : x.status))));
    const s = await api("/api/pcstorage/sync");
    syncs.replaceChildren(...s.map((x) => h("tr", {}, h("td", {}, x.device + " : " + x.device_path), h("td", { class: "dim" }, "→ " + x.cloud_path), h("td", { class: "dim" }, x.last_result || "jamais lancée"),
      h("td", { class: "r", style: "white-space:nowrap" }, h("button", { class: "btn sm", onclick: async () => { const r = await safe(() => post(`/api/pcstorage/sync/${x.id}/run`)); if (r) toastDone(r.result); loadTransfers(); } }, ico("refresh")), " ",
        h("button", { class: "btn sm", onclick: async () => { await safe(() => del("/api/pcstorage/sync/" + x.id)); loadTransfers(); } }, ico("x"))))));
  }
  const toastDone = (m) => import("../util.js").then((u) => u.toast(m));
  async function addSync() {
    if (!dev) return;
    const dp = prompt("Dossier du PC à synchroniser (ex. Documents/Photos)", path);
    const cp = dp && prompt("Dossier cloud de destination", "/shared/sauvegarde-pc");
    if (cp) { await safe(() => post("/api/pcstorage/sync", { device_id: dev.id, device_path: dp, cloud_path: cp, interval_min: 30 }), "Synchronisation créée"); loadTransfers(); }
  }
  loadDevs(); loadTransfers();
  const t = setInterval(() => { loadTransfers(); loadDevs(); }, 4000);
  return () => clearInterval(t);
}
