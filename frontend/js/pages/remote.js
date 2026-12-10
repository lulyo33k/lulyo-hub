// Appareils (appairage) + Remote Control + Second écran (mode miroir).
import { api, h, ico, post, del, safe } from "../util.js";
import { title, panelHead } from "./shared.js";

export default function remote(root) {
  const list = h("div", { class: "rows" }), stage = h("div");
  let ws = null, viewing = null, lastUrl = null;
  root.append(title("// 0.8 · appareils", "Appareils & Remote",
    h("button", { class: "btn solid", onclick: () => pair("pc") }, ico("monitor"), "Appairer un PC"),
    h("button", { class: "btn", onclick: () => pair("phone") }, "Appairer un téléphone")),
    h("div", { class: "mosaic cols-21" }, h("div", { class: "panel" }, panelHead("01", "Contrôle à distance"), stage),
      h("div", { class: "panel" }, panelHead("02", "Appareils"), list)));

  async function pair(kind) {
    const r = await safe(() => post("/api/devices/pair-code", { kind }));
    if (r) alert(`Code d'appairage : ${r.code}\n(valable 10 minutes)\n\nSur le PC :\npython agent.py pair --hub ${location.origin} --code ${r.code}`);
  }
  async function load() {
    const d = await api("/api/devices");
    list.replaceChildren(...(d.length ? d.map((x) => h("div", { style: "grid-template-columns:12px 1fr auto" },
      h("span", { class: "led" + (x.online ? " on" : "") }),
      h("div", {}, x.name, h("div", { class: "dim", style: "font-size:11px" }, `${x.kind} · ${x.platform || "?"}${x.online ? " · écran " + (x.caps.screen ? "ok" : "off") + " · contrôle " + (x.caps.remote ? "ok" : "off") : ""}`)),
      h("div", { style: "display:flex;gap:6px" },
        x.kind === "pc" ? h("button", { class: "btn sm", disabled: !x.online, onclick: () => view(x) }, "Ouvrir") : null,
        h("button", { class: "btn sm", onclick: async () => { if (confirm(`Révoquer ${x.name} ?`)) { await safe(() => del("/api/devices/" + x.id), "Appareil révoqué"); load(); } } }, ico("x")))))
      : [h("p", { class: "dim" }, "Aucun appareil.")]));
  }

  function view(dev) {
    close();
    viewing = dev;
    const img = h("img", { style: "width:100%;background:#000;display:block;cursor:crosshair;user-select:none", draggable: false });
    const status = h("span", { class: "dim" }, "connexion…");
    const opts = { fps: 8, quality: 55, scale: 0.6, monitor: 1 };
    const send = (m) => ws?.readyState === 1 && ws.send(JSON.stringify(m));
    const stream = () => send({ t: "stream", on: true, ...opts });
    const num = (k, min, max, label) => h("label", { class: "up dim", style: "display:flex;gap:6px;align-items:center" }, label,
      h("input", { type: "number", min, max, step: k === "scale" ? 0.1 : 1, value: opts[k], style: "width:64px;height:26px", onchange: (e) => { opts[k] = Number(e.target.value); stream(); } }));
    const ev = (e) => { const r = img.getBoundingClientRect(); return { x: (e.clientX - r.left) / r.width, y: (e.clientY - r.top) / r.height }; };
    const inp = (e) => send({ t: "input", e });
    let last = 0;
    img.addEventListener("mousemove", (e) => { if (Date.now() - last > 40) { last = Date.now(); inp({ k: "move", ...ev(e) }); } });
    img.addEventListener("mousedown", (e) => { inp({ k: "move", ...ev(e) }); inp({ k: "down", b: ["left", "middle", "right"][e.button] }); });
    img.addEventListener("mouseup", (e) => inp({ k: "up", b: ["left", "middle", "right"][e.button] }));
    img.addEventListener("contextmenu", (e) => e.preventDefault());
    img.addEventListener("wheel", (e) => { e.preventDefault(); inp({ k: "scroll", dy: Math.sign(-e.deltaY) * 3 }); }, { passive: false });
    const typing = h("input", { placeholder: "Taper du texte sur le PC puis Entrée…", onkeydown: (e) => { if (e.key === "Enter") { inp({ k: "text", text: e.target.value }); e.target.value = ""; } } });
    const hot = (label, keys) => h("button", { class: "btn sm", onclick: () => inp({ k: "hotkey", keys }) }, label);

    stage.replaceChildren(
      h("div", { style: "display:flex;gap:12px;align-items:center;flex-wrap:wrap;margin-bottom:12px" }, h("b", {}, dev.name), status,
        num("fps", 1, 15, "fps"), num("quality", 20, 85, "qualité"), num("scale", 0.2, 1, "échelle"), num("monitor", 1, 8, "écran"),
        h("button", { class: "btn sm", onclick: () => send({ t: "lock" }) }, ico("lock"), "Verrouiller"), h("button", { class: "btn sm", onclick: close }, ico("x"), "Fermer")),
      img,
      h("div", { style: "display:flex;gap:6px;flex-wrap:wrap;margin-top:10px" }, hot("Win", ["win"]), hot("Alt+Tab", ["alt", "tab"]), hot("Ctrl+C", ["ctrl", "c"]), hot("Ctrl+V", ["ctrl", "v"]),
        hot("⏯", ["playpause"]), hot("⏭", ["next"]), hot("Vol+", ["volup"]), hot("Vol−", ["voldown"]), hot("Mute", ["mute"])),
      h("div", { style: "margin-top:10px" }, typing),
      h("p", { class: "dim", style: "margin-top:10px;font-size:11.5px" }, "Mode miroir (relais JPEG). Le bureau étendu exige un pilote d'affichage virtuel : voir docs/second-screen.md."));

    ws = new WebSocket(`${location.protocol === "https:" ? "wss" : "ws"}://${location.host}/api/remote/${dev.id}/ws`);
    ws.binaryType = "blob";
    ws.onopen = () => { status.textContent = "connecté"; stream(); };
    ws.onclose = () => { status.textContent = "déconnecté"; };
    ws.onmessage = (e) => {
      if (typeof e.data === "string") { const m = JSON.parse(e.data); if (m.t === "error") status.textContent = m.error; else if (m.t === "status" && !m.online) status.textContent = "PC hors ligne"; return; }
      const url = URL.createObjectURL(e.data); img.src = url; if (lastUrl) URL.revokeObjectURL(lastUrl); lastUrl = url;
    };
  }
  function close() { try { ws?.send(JSON.stringify({ t: "stream", on: false })); ws?.close(); } catch {} ws = null; viewing = null; stage.replaceChildren(h("div", { class: "empty" }, h("div", { class: "big" }, "Aucun écran"), "Ouvre un PC en ligne. L'écran et le contrôle doivent être activés sur le PC (agent.py config --screen on --remote on).")); }

  close(); load();
  const t = setInterval(() => { if (!viewing) load(); }, 5000);
  return () => { clearInterval(t); close(); };
}
