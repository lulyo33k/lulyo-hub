import { h } from "../util.js";
import { title } from "./shared.js";

export default function planned(root, ctx) {
  const m = ctx.module;
  root.append(title(`// v${m.version} · prévu`, m.name),
    h("div", { class: "mosaic" }, h("div", { class: "empty" },
      h("div", { class: "big" }, "Module hors ligne"),
      `Ce module arrive avec la version ${m.version} de la feuille de route.`)));
}
