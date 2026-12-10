import { api, h, ico, post, safe } from "../util.js";
import { title, panelHead } from "./shared.js";

export default async function bluetooth(root) {
  const st = await api("/api/bluetooth/status");
  const devs = h("div", { class: "rows" }), sinks = h("div", { class: "rows" });
  const scanBtn = h("button", { class: "btn solid", disabled: !st.available, onclick: async () => { scanBtn.disabled = true; scanBtn.textContent = "Recherche (8 s)…"; const r = await safe(() => post("/api/bluetooth/scan")); scanBtn.disabled = false; scanBtn.replaceChildren(ico("refresh"), "Rechercher"); if (r) draw(r); } }, ico("refresh"), "Rechercher");
  root.append(title("// 0.6 · multimédia", "Bluetooth Manager", scanBtn),
    st.available ? null : h("div", { class: "notice" }, "BlueZ (bluetoothctl) n'est pas disponible sur cette machine — cette page fonctionne sur le Raspberry Pi."),
    h("div", { class: "mosaic cols-2" }, h("div", { class: "panel" }, panelHead("01", "Appareils", st.powered ? "adaptateur actif" : "adaptateur éteint"), devs),
      h("div", { class: "panel" }, panelHead("02", "Sortie audio"), sinks)));

  const act = (verb, mac, msg) => async () => { await safe(() => post("/api/bluetooth/" + verb, { mac }), msg); load(); };
  function draw(list) {
    devs.replaceChildren(...(list.length ? list.map((d) => h("div", { style: "grid-template-columns:12px 1fr auto" }, h("span", { class: "led" + (d.connected ? " on" : "") }),
      h("div", {}, d.name, h("div", { class: "dim", style: "font-size:11px" }, `${d.mac} · ${d.paired ? "appairé" : "non appairé"}${d.battery ? " · batterie " + d.battery + "%" : ""}`)),
      h("div", { style: "display:flex;gap:6px" }, d.paired ? null : h("button", { class: "btn sm", onclick: act("pair", d.mac, "Appairé") }, "Appairer"),
        d.paired ? h("button", { class: "btn sm", onclick: act(d.connected ? "disconnect" : "connect", d.mac) }, d.connected ? "Déconnecter" : "Connecter") : null,
        d.paired ? h("button", { class: "btn sm", onclick: async () => { if (confirm("Désappairer ?")) act("remove", d.mac, "Désappairé")(); } }, ico("x")) : null)))
      : [h("p", { class: "dim" }, "Aucun appareil. Lance une recherche.")]));
  }
  async function load() {
    if (st.available) draw(await api("/api/bluetooth/devices").catch(() => []));
    if (!st.audio_available) return sinks.replaceChildren(h("p", { class: "dim" }, "PipeWire (wpctl) indisponible."));
    const s = await api("/api/bluetooth/audio/sinks").catch(() => []);
    sinks.replaceChildren(...s.map((x) => h("div", { style: "grid-template-columns:12px 1fr auto" }, h("span", { class: "led" + (x.default ? " on" : "") }), x.name,
      h("button", { class: "btn sm", disabled: x.default, onclick: async () => { await safe(() => post("/api/bluetooth/audio/default", { id: x.id }), "Sortie changée"); load(); } }, x.default ? "active" : "Utiliser"))),
      h("div", { style: "padding-top:14px" }, h("div", { class: "up dim" }, "Volume"), h("input", { type: "range", min: 0, max: 100, value: s.find((x) => x.default)?.volume ?? 50, style: "width:100%;accent-color:var(--signal)", onchange: (e) => safe(() => post("/api/bluetooth/audio/volume", { percent: Number(e.target.value) })) })));
  }
  load();
}
