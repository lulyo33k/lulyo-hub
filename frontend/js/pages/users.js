import { api, h, fmt, ico, post, patch, del, safe } from "../util.js";
import { title, panelHead } from "./shared.js";

export default function users(root) {
  const body = h("tbody"), grants = h("tbody");
  const name = h("input", { placeholder: "nom" }), pass = h("input", { type: "password", placeholder: "mot de passe (10+)" });
  root.append(title("// 0.3 · serveur", "Utilisateurs"),
    h("div", { class: "mosaic" }, h("div", { class: "panel" }, panelHead("01", "Comptes"),
      h("table", {}, h("thead", {}, h("tr", {}, ...["Nom", "Rôle", "Utilisé", "Quota", ""].map((t) => h("th", {}, t)))), body),
      h("div", { style: "display:flex;gap:8px;margin-top:16px;flex-wrap:wrap" }, h("div", { style: "width:200px" }, name), h("div", { style: "width:240px" }, pass),
        h("button", { class: "btn solid", onclick: async () => { if (await safe(() => post("/api/users", { username: name.value, password: pass.value }), "Utilisateur créé")) { name.value = pass.value = ""; load(); } } }, ico("plus"), "Créer")))),
    h("div", { class: "mosaic" }, h("div", { class: "panel" }, panelHead("02", "Accès par dossier", "en plus du dossier perso et de /shared"),
      h("table", {}, h("thead", {}, h("tr", {}, ...["Utilisateur", "Dossier", "Accès", ""].map((t) => h("th", {}, t)))), grants),
      h("p", { class: "dim", style: "margin-top:12px" }, "Ajout : bouton « Accès » sur un utilisateur, puis le chemin (ex. /alice/Photos)."))));

  async function load() {
    const list = await api("/api/users");
    body.replaceChildren(...list.map((u) => h("tr", {},
      h("td", {}, u.username), h("td", {}, h("span", { class: "tag " + (u.role === "admin" ? "sig" : "dim") }, u.role)),
      h("td", {}, fmt.bytes(u.used)), h("td", {}, fmt.bytes(u.quota_effective)),
      h("td", { class: "r", style: "white-space:nowrap" },
        h("button", { class: "btn sm", onclick: async () => { const g = prompt("Quota en Go (0 = défaut)", Math.round(u.quota_effective / 2 ** 30)); if (g !== null) { await safe(() => patch("/api/users/" + u.id, { quota_gb: Number(g) }), "Quota mis à jour"); load(); } } }, "Quota"), " ",
        h("button", { class: "btn sm", onclick: async () => { const p = prompt("Chemin du dossier (ex. /alice/Photos)"); if (!p) return; const a = confirm("OK = lecture/écriture, Annuler = lecture seule") ? "rw" : "r"; await safe(() => post("/api/users/grants", { user_id: u.id, path: p, access: a }), "Accès accordé"); load(); } }, "Accès"), " ",
        h("button", { class: "btn sm", onclick: async () => { if (confirm(`Supprimer ${u.username} ?`)) { await safe(() => del("/api/users/" + u.id), "Supprimé"); load(); } } }, ico("trash"))))));
    const g = await api("/api/users/grants/all");
    grants.replaceChildren(...g.map((x) => h("tr", {}, h("td", {}, x.username), h("td", {}, x.path), h("td", {}, x.access),
      h("td", { class: "r" }, h("button", { class: "btn sm", onclick: async () => { await safe(() => del(`/api/users/grants/${x.user_id}?path=${encodeURIComponent(x.path)}`)); load(); } }, ico("x"))))));
  }
  load();
}
