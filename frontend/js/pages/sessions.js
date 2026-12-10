import { api, h, fmt, toast } from "../util.js";
import { title, panelHead } from "./shared.js";

export default function sessions(root) {
  const body = h("tbody");
  root.append(title("// sécurité", "Sessions"),
    h("div", { class: "mosaic" }, h("div", { class: "panel" }, panelHead("01", "Appareils connectés", "révocation immédiate"),
      h("table", {}, h("thead", {}, h("tr", {}, ...["Créée", "IP", "Appareil", ""].map((t) => h("th", {}, t)))), body))));
  async function load() {
    const rows = await api("/api/auth/sessions");
    body.replaceChildren(...rows.map((s) => h("tr", {},
      h("td", {}, fmt.date(s.created_at)), h("td", {}, s.ip || "?"), h("td", { class: "dim" }, (s.user_agent || "").slice(0, 70)),
      h("td", { class: "r" }, s.current ? h("span", { class: "tag ok" }, "cette session")
        : h("button", { class: "btn sm", onclick: async () => { await api("/api/auth/sessions/" + s.id, { method: "DELETE" }); toast("Session révoquée"); load(); } }, "Révoquer")))));
  }
  load();
}
