import { api, h, fmt, ico, toast } from "../util.js";
import { title, panelHead } from "./shared.js";

export default function notifications(root, ctx) {
  const list = h("div", { class: "mosaic" }), settings = h("div");
  const isAdmin = ctx.user.role === "admin";

  root.append(
    title("// 0.2 · serveur", "Notifications",
      h("button", { class: "btn", onclick: async () => { await api("/api/notifications/read", { method: "POST", body: JSON.stringify({ ids: null }) }); load(); } }, ico("check"), "Tout marquer lu"),
      isAdmin ? h("button", { class: "btn", onclick: async () => { await api("/api/notifications", { method: "DELETE" }); load(); } }, ico("x"), "Vider") : null),
    list,
    isAdmin ? h("div", { class: "mosaic" }, h("div", { class: "panel" }, panelHead("//", "Relais Discord"), settings)) : null);

  async function load() {
    const { items } = await api("/api/notifications?limit=200");
    list.replaceChildren(...(items.length ? items.map(row) : [h("div", { class: "empty" },
      h("div", { class: "big" }, "Rien à signaler"),
      "Alertes de température, disque, services et nouveaux appareils apparaîtront ici.")]));
  }

  function row(n) {
    return h("div", { class: `notif ${n.level}${n.is_read ? "" : " unread"}` },
      h("span", { class: "bar" }),
      h("div", { style: "padding-left:4px" },
        h("div", { class: "t" }, n.title),
        n.body ? h("div", { class: "dim", style: "font-size:12px" }, n.body) : null,
        h("div", { class: "faint up", style: "margin-top:4px" }, n.kind + " · " + fmt.ago(n.ts))),
      h("div", { style: "display:flex;gap:6px" },
        n.is_read ? null : h("button", { class: "btn sm", title: "Marquer lu", onclick: async () => { await api("/api/notifications/read", { method: "POST", body: JSON.stringify({ ids: [n.id] }) }); load(); } }, ico("check")),
        h("button", { class: "btn sm", title: "Supprimer", onclick: async () => { await api("/api/notifications/" + n.id, { method: "DELETE" }); load(); } }, ico("x"))));
  }

  async function loadSettings() {
    const { discord_configured } = await api("/api/notifications/settings");
    const input = h("input", { type: "password", placeholder: discord_configured ? "Webhook enregistré — saisir pour remplacer" : "https://discord.com/api/webhooks/…", autocomplete: "off" });
    const save = async (value) => {
      try { await api("/api/notifications/settings", { method: "PUT", body: JSON.stringify({ discord_webhook: value }) }); toast("Enregistré"); loadSettings(); }
      catch (e) { toast(e.message, true); }
    };
    settings.replaceChildren(
      h("p", { class: "dim", style: "margin-bottom:12px;max-width:70ch" },
        "Les alertes de niveau avertissement et erreur sont aussi envoyées sur Discord. Le webhook est stocké côté serveur et n'est jamais renvoyé au navigateur."),
      h("div", { style: "display:flex;gap:8px;flex-wrap:wrap" },
        h("div", { style: "flex:1;min-width:260px" }, input),
        h("button", { class: "btn solid", onclick: () => input.value && save(input.value) }, "Enregistrer"),
        h("button", { class: "btn", disabled: !discord_configured, onclick: async () => {
          try { await api("/api/notifications/test", { method: "POST" }); toast("Message de test envoyé"); } catch (e) { toast(e.message, true); } } }, "Tester"),
        h("button", { class: "btn", disabled: !discord_configured, onclick: () => save("") }, "Retirer")));
  }

  load(); if (isAdmin) loadSettings();
  const t = setInterval(load, 10000);
  return () => clearInterval(t);
}
