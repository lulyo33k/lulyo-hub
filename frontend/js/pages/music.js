import { api, h, fmt, ico, post, del, upload, safe, q } from "../util.js";
import { playQueue } from "../player.js";
import { title, panelHead } from "./shared.js";

export default function music(root, ctx) {
  const admin = ctx.user.role === "admin";
  let tab = "titres", query = "", artist = "", album = "", pl = null, piOk = false;
  const body = h("div"), tabs = h("div", { class: "tabs" }), search = h("input", { placeholder: "Rechercher titre, artiste, album…", oninput: (e) => { query = e.target.value; clearTimeout(search._t); search._t = setTimeout(draw, 250); } });
  const TABS = { titres: "Titres", artistes: "Artistes", albums: "Albums", favoris: "Favoris", playlists: "Playlists", ...(admin ? { gérer: "Media Manager", serveur: "Lecture Pi" } : {}) };
  root.append(title("// 0.6 · multimédia", "Lulyo Music"), h("div", { class: "mosaic" }, h("div", { class: "panel" },
    h("div", { style: "display:flex;gap:12px;flex-wrap:wrap;margin-bottom:16px" }, tabs, h("div", { style: "flex:1;min-width:220px" }, search)), body)));

  function drawTabs() { tabs.replaceChildren(...Object.entries(TABS).map(([k, l]) => h("button", { class: k === tab ? "on" : "", onclick: () => { tab = k; artist = album = ""; pl = null; drawTabs(); draw(); } }, l))); }

  function trackTable(items, extra) {
    const play = (i) => playQueue(items, i);
    return h("table", {}, h("tbody", {}, ...items.map((t, i) => h("tr", {},
      h("td", { style: "width:36px" }, h("button", { class: "btn sm", onclick: () => play(i) }, ico("play"))),
      h("td", {}, h("div", {}, t.title), h("div", { class: "dim", style: "font-size:11.5px" }, `${t.artist} · ${t.album}`)),
      h("td", { class: "dim" }, t.duration ? `${Math.floor(t.duration / 60)}:${String(Math.floor(t.duration % 60)).padStart(2, "0")}` : ""),
      h("td", { class: "r", style: "white-space:nowrap" },
        h("button", { class: "btn sm", title: "Favori", style: t.fav ? "color:var(--signal)" : "", onclick: async () => { t.fav ? await del("/api/music/favorites/" + t.id) : await post("/api/music/favorites/" + t.id); t.fav = !t.fav; draw(); } }, ico("star")), " ",
        h("button", { class: "btn sm", title: "Ajouter à une playlist", onclick: () => addToPlaylist(t) }, ico("plus")),
        admin && piOk ? [" ", h("button", { class: "btn sm", title: "Jouer sur le Pi", onclick: () => safe(() => post("/api/music/player/play", { track_ids: items.map((x) => x.id), index: i }), "Lecture sur le Pi") }, ico("music"))] : null,
        extra ? [" ", extra(t, i)] : null)))));
  }
  async function addToPlaylist(t) {
    const pls = await api("/api/music/playlists");
    const name = prompt("Playlist (existante ou nouvelle) :\n" + pls.map((p) => "• " + p.name).join("\n")); if (!name) return;
    let p = pls.find((x) => x.name.toLowerCase() === name.toLowerCase());
    const id = p ? p.id : (await post("/api/music/playlists", { name })).id;
    await safe(() => post(`/api/music/playlists/${id}/tracks`, { track_ids: [t.id] }), "Ajouté");
  }

  async function draw() {
    try {
      if (tab === "titres" || tab === "favoris" || artist || album) {
        const r = await api(`/api/music/tracks?q=${q(query)}&artist=${q(artist)}&album=${q(album)}&fav=${tab === "favoris"}`);
        body.replaceChildren(artist || album ? h("p", { class: "up dim", style: "margin-bottom:10px" }, `${artist} ${album ? "· " + album : ""} — `, h("a", { href: "#", class: "sig", onclick: (e) => { e.preventDefault(); artist = album = ""; draw(); } }, "retour")) : null,
          h("p", { class: "dim", style: "margin-bottom:10px" }, `${r.total} titre(s)`), r.items.length ? trackTable(r.items) : h("div", { class: "empty" }, "Aucun titre. Importe de la musique dans « Media Manager »."));
      } else if (tab === "artistes") {
        const a = await api("/api/music/artists");
        body.replaceChildren(h("div", { class: "rows" }, ...a.filter((x) => x.artist.toLowerCase().includes(query.toLowerCase())).map((x) => h("div", { style: "grid-template-columns:1fr auto;cursor:pointer", onclick: () => { artist = x.artist; draw(); } }, x.artist, h("span", { class: "dim" }, `${x.albums} album(s) · ${x.tracks} titres`)))));
      } else if (tab === "albums") {
        const a = await api("/api/music/albums");
        body.replaceChildren(h("div", { style: "display:grid;grid-template-columns:repeat(auto-fill,minmax(150px,1fr));gap:16px" }, ...a.filter((x) => (x.album + x.artist).toLowerCase().includes(query.toLowerCase())).map((x) =>
          h("div", { style: "cursor:pointer", onclick: () => { artist = x.artist; album = x.album; draw(); } },
            h("img", { src: `/api/music/cover/${x.cover_id}`, style: "width:100%;aspect-ratio:1;object-fit:cover;background:var(--bg3);display:block", onerror: (e) => (e.target.style.visibility = "hidden") }),
            h("div", { style: "margin-top:6px" }, x.album), h("div", { class: "dim", style: "font-size:11.5px" }, x.artist)))));
      } else if (tab === "playlists") {
        if (pl) { const p = await api("/api/music/playlists/" + pl); body.replaceChildren(h("p", { class: "up dim", style: "margin-bottom:10px" }, p.name, " — ", h("a", { href: "#", class: "sig", onclick: (e) => { e.preventDefault(); pl = null; draw(); } }, "retour")), p.items.length ? trackTable(p.items, (t) => h("button", { class: "btn sm", onclick: async () => { await del(`/api/music/playlists/${pl}/tracks/${t.pos}`); draw(); } }, ico("x"))) : h("div", { class: "empty" }, "Playlist vide")); return; }
        const p = await api("/api/music/playlists");
        body.replaceChildren(h("button", { class: "btn sm", style: "margin-bottom:12px", onclick: async () => { const n = prompt("Nom"); if (n) { await post("/api/music/playlists", { name: n }); draw(); } } }, ico("plus"), "Nouvelle"),
          h("div", { class: "rows" }, ...p.map((x) => h("div", { style: "grid-template-columns:1fr auto auto;cursor:pointer", onclick: () => { pl = x.id; draw(); } }, x.name, h("span", { class: "dim" }, x.tracks + " titres"),
            h("button", { class: "btn sm", onclick: async (e) => { e.stopPropagation(); if (confirm("Supprimer la playlist ?")) { await del("/api/music/playlists/" + x.id); draw(); } } }, ico("trash"))))));
      } else if (tab === "gérer") {
        const sc = await api("/api/music/scan"); const f = h("input", { type: "file", multiple: true, accept: "audio/*", hidden: true });
        f.addEventListener("change", async () => { const fd = new FormData(); [...f.files].forEach((x) => fd.append("files", x)); const r = await fetch("/api/music/import", { method: "POST", body: fd }); const j = await r.json(); (await import("../util.js")).toast(r.ok ? `${j.imported} fichier(s) importé(s)` : j.detail, !r.ok); });
        body.replaceChildren(h("div", { class: "actions" }, h("button", { class: "btn solid", onclick: () => f.click() }, ico("upload"), "Importer des musiques"), f,
          h("button", { class: "btn", onclick: async () => { await safe(() => post("/api/music/scan"), "Scan lancé"); setTimeout(draw, 1500); } }, ico("refresh"), "Rescanner"),
          h("button", { class: "btn", onclick: async () => { if (confirm("Réorganiser les fichiers en Artiste/Album/NN - Titre ?")) { const r = await safe(() => post("/api/music/organize")); if (r) (await import("../util.js")).toast(`${r.moved} fichier(s) rangé(s)`); } } }, "Organiser par artiste / album")),
          h("p", { class: "dim", style: "margin:14px 0" }, sc.running ? `Scan en cours… ${sc.scanned} fichiers` : `Dernier scan : ${sc.finished ? fmt.ago(sc.finished) : "jamais"} · ${sc.added} ajoutés, ${sc.removed} retirés`),
          h("p", { class: "dim" }, "Pour éditer les métadonnées ou supprimer un titre, utilise l'onglet Titres : clic sur un titre → boutons ci-dessous."), await manageList());
      } else if (tab === "serveur") {
        const s = await api("/api/music/player");
        if (!s.available) return body.replaceChildren(h("div", { class: "notice" }, "mpv n'est pas installé sur cette machine : la lecture depuis le Raspberry Pi est indisponible ici."));
        const c = (verb, label) => h("button", { class: "btn sm", onclick: async () => { await safe(() => post("/api/music/player/" + verb)); draw(); } }, label);
        body.replaceChildren(h("p", {}, s.current ? `${s.current.title} — ${s.current.artist}` : "Rien en lecture"), h("div", { class: "actions", style: "margin:12px 0" }, c("prev", ico("prev")), c("pause", s.paused ? "▶ Reprendre" : "⏸ Pause"), c("next", ico("next")), c("stop", ico("stop"))),
          h("div", { class: "up dim" }, "Volume lecteur"), h("input", { type: "range", min: 0, max: 130, value: s.volume ?? 80, style: "width:260px;accent-color:var(--signal)", onchange: (e) => safe(() => post("/api/music/player/volume/set", { percent: Number(e.target.value) })) }),
          h("p", { class: "dim", style: "margin-top:12px" }, "La sortie (enceinte Bluetooth…) se choisit dans Bluetooth Manager."));
      }
    } catch (e) { body.replaceChildren(h("div", { class: "notice" }, e.message)); }
  }
  async function manageList() {
    const r = await api(`/api/music/tracks?q=${q(query)}&limit=100`);
    return h("table", { style: "margin-top:12px" }, h("tbody", {}, ...r.items.map((t) => h("tr", {}, h("td", {}, t.title, h("div", { class: "dim", style: "font-size:11.5px" }, `${t.artist} · ${t.album}`)),
      h("td", { class: "r", style: "white-space:nowrap" }, h("button", { class: "btn sm", onclick: async () => { const title = prompt("Titre", t.title); if (title === null) return; const artist = prompt("Artiste", t.artist); const album = prompt("Album", t.album); await safe(() => api("/api/music/tracks/" + t.id, { method: "PATCH", body: JSON.stringify({ title, artist, album }) }), "Métadonnées modifiées"); setTimeout(draw, 1200); } }, ico("edit")), " ",
        h("button", { class: "btn sm", onclick: async () => { if (confirm("Supprimer le fichier ?")) { await safe(() => del("/api/music/tracks/" + t.id)); draw(); } } }, ico("trash")))))));
  }
  if (admin) api("/api/music/player").then((s) => { piOk = s.available; });
  drawTabs(); draw();
}
