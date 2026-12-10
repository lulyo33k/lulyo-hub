// Lecteur web persistant (barre en bas) : la musique continue quand on change de page.
import { h, ico } from "./util.js";

const audio = new Audio();
let queue = [], idx = -1, bar = null;
const els = {};
const mmss = (s) => (isFinite(s) ? `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, "0")}` : "0:00");

export function playQueue(items, i = 0) {
  queue = items; idx = i; load();
}
function load() {
  const t = queue[idx]; if (!t) return;
  audio.src = `/api/music/stream/${t.id}`;
  audio.play().catch(() => {});
  bar.hidden = false;
  els.title.textContent = t.title; els.artist.textContent = t.artist || "";
  els.cover.src = `/api/music/cover/${t.id}`; els.cover.style.visibility = "visible";
}
const next = () => { if (idx < queue.length - 1) { idx++; load(); } };
const prev = () => { if (audio.currentTime > 3) audio.currentTime = 0; else if (idx > 0) { idx--; load(); } };
audio.addEventListener("ended", next);
audio.addEventListener("timeupdate", () => { els.seek.value = audio.duration ? (audio.currentTime / audio.duration) * 1000 : 0; els.time.textContent = `${mmss(audio.currentTime)} / ${mmss(audio.duration)}`; });
audio.addEventListener("play", () => els.toggle.replaceChildren(ico("pause")));
audio.addEventListener("pause", () => els.toggle.replaceChildren(ico("play")));

export function mountPlayer(parent) {
  els.cover = h("img", { class: "cover", alt: "", onerror: () => (els.cover.style.visibility = "hidden") });
  els.title = h("div", { class: "pt" }); els.artist = h("div", { class: "dim pa" }); els.time = h("span", { class: "dim" }, "0:00 / 0:00");
  els.toggle = h("button", { class: "btn sm", onclick: () => (audio.paused ? audio.play() : audio.pause()) }, ico("play"));
  els.seek = h("input", { type: "range", min: 0, max: 1000, value: 0, oninput: (e) => { if (audio.duration) audio.currentTime = (e.target.value / 1000) * audio.duration; } });
  const vol = h("input", { type: "range", min: 0, max: 100, value: 80, style: "width:90px", oninput: (e) => (audio.volume = e.target.value / 100) });
  audio.volume = 0.8;
  bar = h("div", { class: "playerbar", hidden: true }, els.cover, h("div", { class: "pinfo" }, els.title, els.artist),
    h("button", { class: "btn sm", onclick: prev }, ico("prev")), els.toggle, h("button", { class: "btn sm", onclick: next }, ico("next")),
    els.seek, els.time, vol);
  parent.append(bar);
}
export const nowPlaying = () => queue[idx] || null;
