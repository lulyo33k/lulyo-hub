import { api, h, fmt, ico, post, del, upload, safe, q } from "../util.js";
import { ticks } from "../charts.js";
import { title, panelHead } from "./shared.js";

export default function cloud(root) {
  let path = "/", view = "files", access = "r";
  const crumbs = h("div", { class: "up", style: "display:flex;gap:6px;flex-wrap:wrap" });
  const table = h("tbody"), usage = h("div"), side = h("div");
  const file = h("input", { type: "file", multiple: true, hidden: true });
  const panel = h("div", { class: "panel" });
  const join = (a, b) => (a === "/" ? "" : a) + "/" + b;
  const parent = () => "/" + path.split("/").filter(Boolean).slice(0, -1).join("/");
  const rootOf = () => path.split("/").filter(Boolean)[0];

  file.addEventListener("change", async () => {
    for (const f of file.files) await safe(() => upload(`/api/cloud/upload?path=${q(path)}`, f), `${f.name} envoyé`);
    file.value = ""; load();
  });

  const actions = h("div", { class: "actions" },
    h("button", { class: "btn solid", onclick: () => file.click() }, ico("upload"), "Envoyer"),
    h("button", { class: "btn", onclick: async () => { const n = prompt("Nom du dossier"); if (n) { await safe(() => post("/api/cloud/mkdir", { path: join(path, n) })); load(); } } }, ico("folder"), "Dossier"),
    h("button", { class: "btn", onclick: () => { view = view === "trash" ? "files" : "trash"; load(); } }, ico("trash"), "Corbeille"),
    h("button", { class: "btn", onclick: () => { view = view === "history" ? "files" : "history"; load(); } }, ico("logs"), "Historique"),
    h("button", { class: "btn", onclick: () => { view = view === "shares" ? "files" : "shares"; load(); } }, ico("link"), "Partages"));

  root.append(title("// 0.3 · cloud", "Lulyo Cloud", actions), file,
    h("div", { class: "mosaic cols-21" }, panel, h("div", { class: "panel" }, panelHead("02", "Espace"), usage, side)));

  function drawCrumbs() {
    const parts = path.split("/").filter(Boolean);
    crumbs.replaceChildren(h("a", { href: "#", class: "sig", onclick: (e) => { e.preventDefault(); path = "/"; view = "files"; load(); } }, "cloud"),
      ...parts.flatMap((p, i) => ["/", h("a", { href: "#", style: "color:inherit", onclick: (e) => { e.preventDefault(); path = "/" + parts.slice(0, i + 1).join("/"); view = "files"; load(); } }, p)]));
  }

  async function load() {
    drawCrumbs();
    const u = await api("/api/cloud/usage").catch(() => null);
    if (u) {
      const g = ticks(); g.set((u.used / u.quota) * 100, u.used / u.quota > .9 ? "var(--bad)" : "var(--ink)");
      usage.replaceChildren(h("div", { class: "num", style: "font-size:30px" }, fmt.bytes(u.used)), h("div", { class: "dim" }, `sur ${fmt.bytes(u.quota)} de quota`), g.el,
        h("div", { class: "dim", style: "font-size:11.5px" }, `Disque serveur : ${fmt.bytes(u.disk_free)} libres`));
    }
    if (view === "trash") return loadTrash();
    if (view === "history") return loadHistory();
    if (view === "shares") return loadShares();
    try {
      const r = await api("/api/cloud/list?path=" + q(path));
      access = r.access;
      const rows = r.items.map((it) => h("tr", {},
        h("td", {}, h("a", { href: "#", style: "color:inherit;display:flex;gap:8px;align-items:center", onclick: (e) => { e.preventDefault(); it.type === "dir" ? (path = join(path, it.name), load()) : preview(it); } },
          h("span", { class: it.type === "dir" ? "sig" : "dim" }, ico(it.type === "dir" ? "folder" : "file")), it.name)),
        h("td", { class: "dim" }, it.type === "dir" ? "" : fmt.bytes(it.size)), h("td", { class: "dim" }, it.mtime ? fmt.date(it.mtime) : ""),
        h("td", { class: "r", style: "white-space:nowrap" }, it.root ? "" : [
          it.type === "file" ? h("a", { class: "btn sm", href: `/api/cloud/download?path=${q(join(path, it.name))}` }, ico("download")) : null, " ",
          it.type === "file" ? h("button", { class: "btn sm", title: "Lien de partage", onclick: () => share(it) }, ico("link")) : null, " ",
          access === "rw" ? h("button", { class: "btn sm", title: "Renommer / déplacer", onclick: () => rename(it) }, ico("edit")) : null, " ",
          access === "rw" ? h("button", { class: "btn sm", title: "Corbeille", onclick: async () => { await safe(() => post("/api/cloud/delete", { path: join(path, it.name) }), "Envoyé à la corbeille"); load(); } }, ico("trash")) : null])));
      panel.replaceChildren(panelHead("01", "Fichiers", path === "/" ? "racines" : access === "rw" ? "lecture / écriture" : "lecture seule"), crumbs,
        h("table", { style: "margin-top:14px" }, h("thead", {}, h("tr", {}, ...["Nom", "Taille", "Modifié", ""].map((t) => h("th", {}, t)))), h("tbody", {}, ...rows)),
        r.items.length ? null : h("div", { class: "empty" }, "Dossier vide"));
    } catch (e) { panel.replaceChildren(h("div", { class: "notice" }, e.message)); }
  }

  async function rename(it) {
    const n = prompt("Nouveau nom, ou chemin complet pour déplacer (ex. /shared/doc.pdf)", it.name);
    if (!n || n === it.name) return;
    await safe(() => post("/api/cloud/move", { src: join(path, it.name), dst: n.startsWith("/") ? n : join(path, n) }), "Déplacé"); load();
  }
  async function share(it) {
    const hrs = prompt("Durée de validité en heures (vide = illimité)", "72");
    if (hrs === null) return;
    const r = await safe(() => post("/api/cloud/share", { path: join(path, it.name), expires_hours: hrs ? Number(hrs) : null }));
    if (r) prompt("Lien de partage (copie-le, il ne sera plus affiché) :", location.origin + r.url);
  }
  function preview(it) {
    const url = `/api/cloud/preview?path=${q(join(path, it.name))}`;
    const ext = it.name.split(".").pop().toLowerCase();
    let node;
    if (["png", "jpg", "jpeg", "gif", "webp"].includes(ext)) node = h("img", { src: url, style: "max-width:100%;max-height:70vh" });
    else if (["mp3", "flac", "wav", "ogg"].includes(ext)) node = h("audio", { src: url, controls: true, style: "width:100%" });
    else if (["mp4", "webm"].includes(ext)) node = h("video", { src: url, controls: true, style: "max-width:100%;max-height:70vh" });
    else if (ext === "pdf") node = h("iframe", { src: url, style: "width:100%;height:70vh;border:0", sandbox: "" });
    else if (["txt", "md", "json", "csv", "log"].includes(ext)) { node = h("pre", { class: "logbox" }, "…"); fetch(url).then((r) => r.text()).then((t) => (node.textContent = t.slice(0, 200000))); }
    else return location.assign(`/api/cloud/download?path=${q(join(path, it.name))}`);
    const ov = h("div", { style: "position:fixed;inset:0;background:rgba(0,0,0,.85);z-index:50;display:grid;place-items:center;padding:24px", onclick: (e) => e.target === ov && ov.remove() },
      h("div", { class: "panel", style: "background:var(--bg);border:1px solid var(--line);max-width:min(1000px,95vw);width:100%" }, panelHead("▶", it.name, h("button", { class: "btn sm", onclick: () => ov.remove() }, ico("x"))), node));
    document.body.append(ov);
  }

  async function loadTrash() {
    const r = rootOf();
    if (!r) { view = "files"; return load(); }
    const items = await api("/api/cloud/trash?root=" + q(r)).catch(() => []);
    panel.replaceChildren(panelHead("01", "Corbeille", r), crumbs, h("table", { style: "margin-top:14px" },
      h("tbody", {}, ...items.map((t) => h("tr", {}, h("td", {}, t.path), h("td", { class: "dim" }, fmt.bytes(t.size)), h("td", { class: "dim" }, fmt.ago(t.ts)),
        h("td", { class: "r" }, h("button", { class: "btn sm", onclick: async () => { await safe(() => post("/api/cloud/trash/restore", { root: r, id: t.id }), "Restauré"); load(); } }, "Restaurer"), " ",
          h("button", { class: "btn sm", onclick: async () => { if (confirm("Supprimer définitivement ?")) { await safe(() => post("/api/cloud/trash/purge", { root: r, id: t.id })); load(); } } }, ico("x"))))))),
      items.length ? null : h("div", { class: "empty" }, "Corbeille vide"));
  }
  async function loadHistory() {
    const ev = await api("/api/cloud/history?path=" + q(path === "/" ? "" : path));
    panel.replaceChildren(panelHead("01", "Historique des modifications", path), crumbs, h("table", { style: "margin-top:14px" },
      h("tbody", {}, ...ev.map((e) => h("tr", {}, h("td", { class: "dim" }, fmt.date(e.ts)), h("td", {}, e.username), h("td", {}, h("span", { class: "tag" }, e.action)), h("td", {}, e.path), h("td", { class: "dim" }, e.detail || ""))))));
  }
  async function loadShares() {
    const s = await api("/api/cloud/shares");
    panel.replaceChildren(panelHead("01", "Liens de partage actifs"), crumbs, h("table", { style: "margin-top:14px" },
      h("tbody", {}, ...s.map((x) => h("tr", {}, h("td", {}, x.path), h("td", { class: "dim" }, x.expires_at ? "expire " + fmt.ago(x.expires_at).replace("il y a", "") + (x.expires_at * 1000 < Date.now() ? " (expiré)" : "") : "illimité"),
        h("td", { class: "dim" }, x.downloads + " tél."), h("td", { class: "r" }, h("button", { class: "btn sm", onclick: async () => { await safe(() => del("/api/cloud/shares/" + x.id), "Lien supprimé"); load(); } }, "Révoquer")))))),
      s.length ? null : h("div", { class: "empty" }, "Aucun partage"));
  }
  load();
}
