// Lulyo Hub : authentification, coquille (rail + barre d'état), routeur par hash.
import { api, h, fmt, ico } from "./util.js";
import { connectLive, disconnectLive, onLive, onStatus } from "./live.js";
import home from "./pages/home.js";
import system from "./pages/system.js";
import services from "./pages/services.js";
import notifications from "./pages/notifications.js";
import sessions from "./pages/sessions.js";
import planned from "./pages/planned.js";
import users from "./pages/users.js";
import cloud from "./pages/cloud.js";
import pcstorage from "./pages/pcstorage.js";
import remote from "./pages/remote.js";
import apps from "./pages/apps.js";
import terminal from "./pages/terminal.js";
import network from "./pages/network.js";
import vpn from "./pages/vpn.js";
import bluetooth from "./pages/bluetooth.js";
import music from "./pages/music.js";
import { mountPlayer } from "./player.js";

const $ = (id) => document.getElementById(id);
const PAGES = { system, services, notifications, users, cloud, pcstorage, remote, applications: apps, terminal, network, vpn, bluetooth, music };
let setupMode = false, ctx = null, cleanup = null;

async function boot() {
  try { return await start(await api("/api/auth/me")); } catch { /* non connecté */ }
  const { setup_required } = await api("/api/auth/status");
  setupMode = setup_required;
  $("auth-title").textContent = setupMode ? "Premier démarrage" : "Accès";
  $("auth-intro").textContent = setupMode
    ? "Crée le compte administrateur. Mot de passe : 10 caractères minimum."
    : "Identifie-toi pour accéder au serveur.";
  $("auth-submit").textContent = setupMode ? "Créer le compte" : "Connexion";
  $("password").autocomplete = setupMode ? "new-password" : "current-password";
  $("auth-view").hidden = false;
}

$("auth-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  $("auth-error").textContent = "";
  try {
    const user = await api(setupMode ? "/api/auth/setup" : "/api/auth/login", {
      method: "POST", body: JSON.stringify({ username: $("username").value, password: $("password").value }) });
    $("password").value = "";
    $("auth-view").hidden = true;
    await start(user);
  } catch (err) { $("auth-error").textContent = err.message; }
});

async function start(user) {
  const { modules, version } = await api("/api/modules");
  ctx = { user, modules, version };
  $("auth-view").hidden = true;
  const app = $("app");
  app.hidden = false;

  const link = (href, name, label, cls = "") => h("a", { href, "data-label": label, "data-route": name, class: cls }, ico(name === "home" ? "home" : ctx.modules.find((m) => m.id === name)?.icon ?? name));
  const nav = h("nav", {});
  nav.append(link("#/", "home", "Accueil"));
  let group = null;
  for (const m of modules.filter((x) => !x.admin || user.role === "admin")) {
    if (m.group !== group) { group = m.group; nav.append(h("div", { class: "sep" })); }
    nav.append(link("#/" + m.id, m.id, m.name + (m.status === "planned" ? ` · v${m.version}` : ""), m.status === "planned" ? "planned" : ""));
  }
  nav.append(h("div", { class: "sep" }), h("a", { href: "#/sessions", "data-route": "sessions", "data-label": "Sessions" }, ico("lock")));

  const led = h("span", { class: "led" }), clock = h("span", {}), up = h("span", { class: "dim" }), host = h("span", { class: "up" }, "—");
  const pip = h("span", { class: "pip", hidden: true });
  const bell = h("a", { class: "cell bell", href: "#/notifications", title: "Notifications" }, ico("bell"), h("span", { class: "up" }, "alertes"), pip);
  bell.style.position = "relative";
  const top = h("header", { class: "topbar" },
    h("div", { class: "cell" }, led, host),
    h("div", { class: "cell hide-s" }, h("span", { class: "up dim" }, "uptime"), up),
    h("div", { class: "cell grow" }),
    h("div", { class: "cell hide-s" }, clock),
    h("div", { class: "cell hide-s up dim" }, "v" + version),
    bell);
  const page = h("div", { class: "page", id: "page" });

  app.replaceChildren(
    h("aside", { class: "rail" }, h("div", { class: "logo" }, "L"), nav,
      h("div", { class: "foot" }, h("button", { "data-label": "Déconnexion", onclick: async () => {
        await api("/api/auth/logout", { method: "POST" }); disconnectLive(); location.hash = ""; location.reload(); } }, ico("logout")))),
    h("div", { class: "main" }, top, page));
  mountPlayer(app);

  const tick = () => { clock.textContent = new Date().toLocaleTimeString("fr-FR"); };
  tick(); setInterval(tick, 1000);
  onStatus((ok) => led.classList.toggle("on", ok));
  onLive(({ m, unread }) => {
    if (m.hostname) host.textContent = m.hostname;
    if (m.uptime != null) up.textContent = fmt.dur(m.uptime);
    pip.hidden = !unread;
  });
  connectLive();
  addEventListener("hashchange", route);
  route();
}

async function route() {
  const id = (location.hash.replace(/^#\//, "") || "home").split("?")[0];
  cleanup?.(); cleanup = null;
  document.querySelectorAll(".rail a[data-route]").forEach((a) => a.classList.toggle("active", a.dataset.route === id));
  const page = $("page");
  page.replaceChildren();
  const mod = ctx.modules.find((m) => m.id === id);
  let render;
  if (id === "home") render = home;
  else if (id === "sessions") render = sessions;
  else if (mod && mod.status === "active" && PAGES[id]) render = PAGES[id];
  else if (mod) render = planned;
  else { location.hash = "#/"; return; }
  try { cleanup = (await render(page, { ...ctx, module: mod })) || null; }
  catch (e) { page.replaceChildren(h("div", { class: "notice" }, "Erreur : " + e.message)); }
  scrollTo(0, 0);
}

boot();
