import { api, h, ico, post, del, safe } from "../util.js";
import { title, panelHead } from "./shared.js";

export default async function terminal(root) {
  const st = await api("/api/terminal/status");
  const box = h("div", { style: "height:480px;background:#000;padding:6px" }), hostsEl = h("div", { class: "rows" }), hist = h("div", { class: "rows" });
  root.append(title("// 0.5 · réseau", "Cyber Terminal"),
    st.supported ? null : h("div", { class: "notice" }, "Le terminal n'est disponible que sur le serveur Linux (Raspberry Pi). Ici : indisponible."),
    h("div", { class: "mosaic cols-21" },
      h("div", { class: "panel" }, panelHead("01", "Session", h("span", { class: "dim" }, "accès admin · mot de passe requis")), box),
      h("div", { class: "panel" }, panelHead("02", "Connexions"),
        h("button", { class: "btn solid sm", disabled: !st.supported, onclick: () => open(null) }, ico("terminal"), "Shell local"), h("div", { style: "height:14px" }), hostsEl,
        h("button", { class: "btn sm", style: "margin-top:12px", onclick: addHost }, ico("plus"), "Hôte SSH"))),
    h("div", { class: "mosaic" }, h("div", { class: "panel" }, panelHead("03", "Historique des commandes", h("button", { class: "btn sm", onclick: async () => { await safe(() => del("/api/terminal/history")); loadHist(); } }, "Vider")), hist)));

  let ws = null, term = null, line = "";
  async function open(hostId) {
    const password = prompt("Confirme ton mot de passe administrateur"); if (!password) return;
    const t = await safe(() => post("/api/terminal/ticket", { password, ssh_host: hostId })); if (!t) return;
    ws?.close(); term?.dispose(); box.replaceChildren();
    term = new window.Terminal({ cursorBlink: true, fontFamily: "Cascadia Mono, Consolas, monospace", fontSize: 13, theme: { background: "#000000", foreground: "#ece7da", cursor: "#ff5a1f", selectionBackground: "#ff5a1f55" } });
    const fit = new window.FitAddon.FitAddon(); term.loadAddon(fit); term.open(box); fit.fit();
    ws = new WebSocket(`${location.protocol === "https:" ? "wss" : "ws"}://${location.host}/api/terminal/ws?ticket=${t.ticket}`);
    const send = (m) => ws.readyState === 1 && ws.send(JSON.stringify(m));
    ws.onopen = () => { send({ t: "resize", cols: term.cols, rows: term.rows }); term.focus(); };
    ws.onmessage = (e) => term.write(e.data);
    ws.onclose = () => term?.write("\r\n\x1b[31m[session terminée]\x1b[0m\r\n");
    term.onData((d) => {
      send({ t: "in", d });
      for (const c of d) { if (c === "\r") { if (line.trim()) post("/api/terminal/history", { cmd: line.slice(0, 500) }).then(loadHist).catch(() => {}); line = ""; } else if (c === "\x7f") line = line.slice(0, -1); else if (c >= " ") line += c; }
    });
    term.onResize(({ cols, rows }) => send({ t: "resize", cols, rows }));
    addEventListener("resize", () => fit.fit());
  }
  async function loadHosts() {
    const hs = await api("/api/terminal/hosts");
    hostsEl.replaceChildren(...hs.map((x) => h("div", { style: "grid-template-columns:1fr auto auto" }, h("span", {}, x.name, h("div", { class: "dim", style: "font-size:11px" }, `${x.username}@${x.host}:${x.port}`)),
      h("button", { class: "btn sm", disabled: !st.supported, onclick: () => open(x.id) }, "SSH"), h("button", { class: "btn sm", onclick: async () => { await safe(() => del("/api/terminal/hosts/" + x.id)); loadHosts(); } }, ico("x")))));
  }
  async function addHost() {
    const name = prompt("Nom affiché"), host = name && prompt("Adresse (IP ou nom)"), username = host && prompt("Utilisateur SSH");
    if (username) { await safe(() => post("/api/terminal/hosts", { name, host, username, port: Number(prompt("Port", "22")) || 22 }), "Hôte ajouté"); loadHosts(); }
  }
  async function loadHist() {
    const r = await api("/api/terminal/history");
    hist.replaceChildren(...(r.length ? r.slice(0, 30).map((x) => h("div", { style: "grid-template-columns:1fr" }, h("code", {}, x.cmd))) : [h("p", { class: "dim" }, "Aucune commande enregistrée.")]));
  }
  loadHosts(); loadHist();
  return () => { ws?.close(); term?.dispose(); };
}
