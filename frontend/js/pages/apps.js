import { api, h, fmt, ico, post, put, patch, del, upload, safe, q } from "../util.js";
import { title, panelHead } from "./shared.js";

export default function apps(root) {
  let sel = null, tab = "logs", logOffset = -1, filePath = "";
  const list = h("div", { class: "rows" }), detail = h("div");
  const zip = h("input", { type: "file", accept: ".zip", hidden: true });
  root.append(title("// 0.4 · applications", "Application Manager",
    h("button", { class: "btn solid", onclick: create }, ico("plus"), "Nouveau projet"),
    h("button", { class: "btn", onclick: () => zip.click() }, ico("upload"), "Importer (.zip)")), zip,
    h("div", { class: "mosaic cols-21" }, h("div", { class: "panel" }, panelHead("01", "Projet"), detail), h("div", { class: "panel" }, panelHead("02", "Applications"), list)));

  zip.addEventListener("change", async () => {
    const f = zip.files[0]; if (!f) return;
    const name = prompt("Nom du projet (a-z, 0-9, - _)", f.name.replace(/\.zip$/i, "").toLowerCase().replace(/[^a-z0-9_-]/g, "-"));
    const runtime = name && (confirm("OK = Python, Annuler = Node.js") ? "python" : "node");
    const entry = name && prompt("Commande de démarrage (fichier + arguments)", runtime === "python" ? "main.py" : "index.js  (ou npm:start)");
    if (entry) await safe(() => upload("/api/apps/import", f, { name, runtime, entry: entry.split("  ")[0] }), "Projet importé");
    zip.value = ""; load();
  });
  async function create() {
    const name = prompt("Nom du projet (a-z, 0-9, - _)"); if (!name) return;
    const runtime = confirm("OK = Python, Annuler = Node.js") ? "python" : "node";
    if (await safe(() => post("/api/apps", { name, runtime }), "Projet créé (installation en cours)")) { sel = name; load(); }
  }

  let current = [];
  async function load() {
    current = await api("/api/apps");
    list.replaceChildren(...(current.length ? current.map((a) => h("div", { style: "grid-template-columns:12px 1fr auto;cursor:pointer", onclick: () => { sel = a.name; logOffset = -1; draw(); } },
      h("span", { class: "led" + (a.running ? " on" : "") }), h("div", {}, a.name, h("div", { class: "dim", style: "font-size:11px" }, a.runtime + (a.installing ? " · installation…" : ""))),
      h("span", { class: "dim" }, a.running ? `${a.cpu}% · ${fmt.bytes(a.rss)}` : "arrêtée"))) : [h("p", { class: "dim" }, "Aucun projet.")]));
    draw();
  }
  const logbox = h("pre", { class: "logbox", style: "max-height:380px" });
  async function pollLogs() {
    if (!sel || tab !== "logs") return;
    try { const r = await api(`/api/apps/${sel}/logs?offset=${logOffset}`); if (logOffset < 0) logbox.textContent = ""; logOffset = r.offset;
      if (r.text) { const stick = logbox.scrollHeight - logbox.scrollTop - logbox.clientHeight < 40; logbox.textContent += r.text; if (logbox.textContent.length > 300000) logbox.textContent = logbox.textContent.slice(-200000); if (stick || r.text) logbox.scrollTop = logbox.scrollHeight; } } catch {}
  }

  function draw() {
    const a = current.find((x) => x.name === sel);
    if (!a) return detail.replaceChildren(h("div", { class: "empty" }, "Sélectionne ou crée un projet"));
    const act = (verb, msg) => async () => { await safe(() => post(`/api/apps/${a.name}/${verb}`), msg); setTimeout(load, 600); };
    const tabs = h("div", { class: "tabs", style: "margin:14px 0" }, ...["logs", "fichiers", "env", "réglages"].map((t) =>
      h("button", { class: t === tab ? "on" : "", onclick: () => { tab = t; logOffset = -1; draw(); } }, t)));
    const body = h("div");
    detail.replaceChildren(
      h("div", { style: "display:flex;gap:8px;flex-wrap:wrap;align-items:center" }, h("b", { style: "font-size:18px" }, a.name), h("span", { class: "tag " + (a.running ? "ok" : "dim") }, a.running ? "en marche" : "arrêtée"),
        a.running ? h("span", { class: "dim" }, `pid ${a.pid} · CPU ${a.cpu}% · RAM ${fmt.bytes(a.rss)} / ${a.mem_limit_mb} Mo · ${fmt.dur(a.uptime)}`) : null),
      h("div", { class: "actions", style: "margin-top:12px" },
        h("button", { class: "btn solid sm", disabled: a.running, onclick: act("start", "Démarrée") }, ico("play"), "Start"),
        h("button", { class: "btn sm", disabled: !a.running, onclick: act("stop", "Arrêtée") }, ico("stop"), "Stop"),
        h("button", { class: "btn sm", onclick: act("restart", "Redémarrée") }, ico("refresh"), "Restart"),
        h("button", { class: "btn sm", onclick: act("install", "Installation lancée") }, ico("download"), "Installer deps"),
        h("button", { class: "btn sm", onclick: async () => { const r = await safe(() => post(`/api/apps/${a.name}/backup`)); if (r) import("../util.js").then((u) => u.toast("Sauvegarde : " + r.file)); } }, "Sauvegarder"),
        h("button", { class: "btn sm", onclick: async () => { if (confirm(`Supprimer ${a.name} et ses fichiers ?`)) { await safe(() => del("/api/apps/" + a.name)); sel = null; load(); } } }, ico("trash"))),
      tabs, body);
    if (tab === "logs") { body.append(logbox); pollLogs(); }
    if (tab === "fichiers") files(body, a);
    if (tab === "env") env(body, a);
    if (tab === "réglages") settings(body, a);
  }

  async function files(body, a) {
    const r = await api(`/api/apps/${a.name}/files?path=${q(filePath)}`);
    const join = (n) => (filePath ? filePath + "/" : "") + n;
    const editor = h("textarea", { style: "width:100%;min-height:260px;background:var(--bg);color:var(--ink);border:1px solid var(--line);font:12px var(--mono);padding:10px", hidden: true });
    let editing = null;
    const save = h("button", { class: "btn sm solid", hidden: true, onclick: async () => { await safe(() => put(`/api/apps/${a.name}/file`, { path: editing, content: editor.value }), "Enregistré"); } }, "Enregistrer");
    body.replaceChildren(h("div", { class: "up dim", style: "margin-bottom:8px" }, "/" + filePath, " ",
      filePath ? h("a", { href: "#", class: "sig", onclick: (e) => { e.preventDefault(); filePath = filePath.split("/").slice(0, -1).join("/"); files(body, a); } }, "↑") : null),
      h("table", {}, h("tbody", {}, ...r.map((it) => h("tr", {}, h("td", {}, h("a", { href: "#", style: "color:inherit", onclick: async (e) => { e.preventDefault();
        if (it.type === "dir") { filePath = join(it.name); return files(body, a); }
        const f = await safe(() => api(`/api/apps/${a.name}/file?path=${q(join(it.name))}`)); if (f?.content !== undefined) { editing = join(it.name); editor.value = f.content; editor.hidden = save.hidden = false; } } }, (it.type === "dir" ? "📁 " : "") + it.name)),
        h("td", { class: "dim" }, it.type === "file" ? fmt.bytes(it.size) : ""), h("td", { class: "r" }, h("button", { class: "btn sm", onclick: async () => { if (confirm("Supprimer ?")) { await safe(() => del(`/api/apps/${a.name}/file?path=${q(join(it.name))}`)); files(body, a); } } }, ico("x"))))))),
      h("div", { style: "display:flex;gap:8px;margin:12px 0" }, h("button", { class: "btn sm", onclick: async () => { const n = prompt("Nouveau fichier"); if (n) { await safe(() => put(`/api/apps/${a.name}/file`, { path: join(n), content: "" })); files(body, a); } } }, ico("plus"), "Fichier"), save), editor);
  }
  async function env(body, a) {
    const e = await api(`/api/apps/${a.name}/env`);
    const ta = h("textarea", { style: "width:100%;min-height:180px;background:var(--bg);color:var(--ink);border:1px solid var(--line);font:12px var(--mono);padding:10px", placeholder: "CLE=valeur (une par ligne)" });
    ta.value = Object.entries(e).map(([k, v]) => `${k}=${v}`).join("\n");
    body.replaceChildren(h("p", { class: "dim", style: "margin-bottom:8px" }, "Seules ces variables sont transmises au processus (les secrets du Hub ne le sont jamais). Redémarre l'application après modification."), ta,
      h("button", { class: "btn solid sm", style: "margin-top:10px", onclick: async () => { const o = {}; for (const l of ta.value.split("\n")) { const i = l.indexOf("="); if (i > 0) o[l.slice(0, i).trim()] = l.slice(i + 1); } await safe(() => put(`/api/apps/${a.name}/env`, o), "Variables enregistrées"); } }, "Enregistrer"));
  }
  function settings(body, a) {
    const entry = h("input", { value: a.entry }), mem = h("input", { type: "number", value: a.mem_limit_mb });
    const cb = (k, label) => h("label", { style: "display:flex;gap:8px;align-items:center;margin:10px 0" }, h("input", { type: "checkbox", checked: !!a[k], onchange: async (e) => { await safe(() => patch("/api/apps/" + a.name, { [k]: e.target.checked }), "Enregistré"); load(); } }), label);
    body.replaceChildren(h("label", { class: "field" }, h("span", { class: "up dim" }, a.runtime === "node" ? "Commande (fichier ou npm:start)" : "Commande (fichier + arguments)"), entry),
      h("label", { class: "field" }, h("span", { class: "up dim" }, "Limite mémoire (Mo) — arrêt si dépassée"), mem),
      h("button", { class: "btn solid sm", onclick: async () => { await safe(() => patch("/api/apps/" + a.name, { entry: entry.value, mem_limit_mb: Number(mem.value) }), "Enregistré"); load(); } }, "Enregistrer"),
      cb("autostart", "Démarrer avec le Hub"), cb("autorestart", "Redémarrer automatiquement en cas d'arrêt"));
  }
  load();
  const t1 = setInterval(() => { if (tab !== "fichiers" && tab !== "env" && tab !== "réglages") load(); }, 4000), t2 = setInterval(pollLogs, 1500);
  return () => { clearInterval(t1); clearInterval(t2); };
}
