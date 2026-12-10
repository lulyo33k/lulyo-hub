import { api, h, fmt, ico, toast } from "../util.js";
import { title, panelHead } from "./shared.js";

export default function services(root, ctx) {
  const list = h("div", { class: "mosaic" });
  const isAdmin = ctx.user.role === "admin";
  const startAll = h("button", { class: "btn solid", onclick: async () => {
    try { await api("/api/services/start-all", { method: "POST" }); toast("Démarrage lancé"); load(); }
    catch (e) { toast(e.message, true); }
  } }, ico("play"), "Tout démarrer");
  root.append(
    title("// 0.2 · serveur", "Service Manager", isAdmin ? startAll : null),
    h("p", { class: "dim", style: "margin:-8px 0 20px;max-width:70ch" },
      "Les services démarrent dans l'ordre de priorité (1 = premier). « Surveiller » envoie une alerte si un service actif s'arrête."),
    list);

  const open = new Set();

  async function load() {
    const { available, services: items } = await api("/api/services");
    const nodes = [];
    if (!available) {
      nodes.push(h("div", { class: "notice" },
        "systemd n'est pas disponible sur cette machine. Sur le Raspberry Pi, cette page pilote les services réels ; ici l'état est simplement inconnu."));
    }
    for (const s of items) nodes.push(card(s, available));
    list.replaceChildren(...nodes);
  }

  function card(s, available) {
    const act = (a) => async () => {
      try { await api(`/api/services/${encodeURIComponent(s.unit)}/${a}`, { method: "POST" }); toast(`${s.unit} · ${a}`); load(); }
      catch (e) { toast(e.message, true); }
    };
    const btn = (label, icon, action, disabled) =>
      h("button", { class: "btn sm", disabled: disabled || !isAdmin || !available || !s.installed, onclick: act(action) }, ico(icon), label);
    const prio = h("input", { type: "number", min: 1, max: 999, value: s.priority, disabled: !isAdmin });
    const watch = h("input", { type: "checkbox", checked: s.watch, disabled: !isAdmin });
    const save = async () => {
      try { await api(`/api/services/${encodeURIComponent(s.unit)}/prefs`, { method: "PUT",
        body: JSON.stringify({ priority: Number(prio.value) || 100, watch: watch.checked }) }); toast("Enregistré"); }
      catch (e) { toast(e.message, true); }
    };
    prio.addEventListener("change", save); watch.addEventListener("change", save);

    const logbox = h("pre", { class: "logbox" }, "Chargement…");
    let errorsOnly = false;
    const loadLogs = async () => {
      try { logbox.textContent = (await api(`/api/services/${encodeURIComponent(s.unit)}/logs?lines=200&errors=${errorsOnly}`)).logs || "(vide)"; logbox.scrollTop = logbox.scrollHeight; }
      catch (e) { logbox.textContent = e.message; }
    };
    const logsOpen = open.has(s.unit);
    if (logsOpen) loadLogs();

    const stateWord = !s.installed ? "non installé" : s.active + (s.sub && s.sub !== s.active ? ` · ${s.sub}` : "");
    return h("div", { class: "svc" },
      h("span", { class: "state " + (s.active === "active" ? "active" : s.active === "failed" ? "failed" : "") }),
      h("div", {}, h("div", {}, s.unit, s.protected ? h("span", { class: "tag dim", style: "margin-left:8px" }, "protégé") : null),
        h("div", { class: "dim", style: "font-size:11.5px" }, s.description)),
      h("div", { class: "meta" },
        h("span", { class: "up " + (s.active === "active" ? "ok" : s.active === "failed" ? "bad" : "dim") }, stateWord),
        s.memory != null ? h("span", { class: "dim" }, fmt.bytes(s.memory)) : null,
        s.pid ? h("span", { class: "faint" }, "pid " + s.pid) : null),
      h("div", { class: "ctl" },
        h("label", { class: "up dim", style: "display:flex;align-items:center;gap:6px" }, "prio", prio),
        h("label", { class: "up dim", style: "display:flex;align-items:center;gap:6px" }, watch, "surveiller"),
        btn("Start", "play", "start", s.active === "active"),
        btn("Stop", "stop", "stop", s.active !== "active" || s.protected),
        btn("Restart", "refresh", "restart", false),
        btn(s.enabled ? "Auto : on" : "Auto : off", "check", s.enabled ? "disable" : "enable", s.protected && s.enabled),
        h("button", { class: "btn sm", disabled: !isAdmin || !available || !s.installed, onclick: () => {
          open.has(s.unit) ? open.delete(s.unit) : open.add(s.unit); load(); } }, ico("logs"), "Logs")),
      logsOpen ? h("div", { style: "grid-column:1/-1" },
        h("div", { style: "display:flex;gap:8px;margin-bottom:8px" },
          h("button", { class: "btn sm", onclick: loadLogs }, ico("refresh"), "Actualiser"),
          h("button", { class: "btn sm", onclick: () => { errorsOnly = !errorsOnly; loadLogs(); } }, "Erreurs seules")), logbox) : null);
  }

  load();
  const t = setInterval(() => { if (!open.size) load(); }, 8000);
  return () => clearInterval(t);
}
