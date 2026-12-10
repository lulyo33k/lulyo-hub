// Utilitaires : appels API, construction DOM, formats.
import { icon } from "./icons.js";

export async function api(path, options = {}) {
  const res = await fetch(path, {
    credentials: "same-origin",
    headers: options.body ? { "Content-Type": "application/json" } : {},
    ...options,
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    const detail = Array.isArray(data.detail) ? "Données invalides" : data.detail;
    throw Object.assign(new Error(detail || "Erreur"), { status: res.status });
  }
  return data;
}

// replaceChildren/append ignorent désormais null/false (sinon le DOM écrit « null » en texte).
for (const m of ["replaceChildren", "append"]) {
  const orig = Element.prototype[m];
  Element.prototype[m] = function (...c) { return orig.apply(this, c.filter((x) => x != null && x !== false)); };
}

export const post = (path, body) => api(path, { method: "POST", body: JSON.stringify(body ?? {}) });
export const put = (path, body) => api(path, { method: "PUT", body: JSON.stringify(body ?? {}) });
export const patch = (path, body) => api(path, { method: "PATCH", body: JSON.stringify(body ?? {}) });
export const del = (path) => api(path, { method: "DELETE" });
export async function upload(path, file, extra = {}) {
  const fd = new FormData();
  for (const [k, v] of Object.entries(extra)) fd.append(k, v);
  fd.append("file", file);
  const res = await fetch(path, { method: "POST", body: fd, credentials: "same-origin" });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.detail || "Échec de l'envoi");
  return data;
}
/** Appel avec toast d'erreur ; renvoie undefined en cas d'échec. */
export async function safe(fn, okMsg) {
  try { const r = await fn(); if (okMsg) toast(okMsg); return r ?? true; }
  catch (e) { toast(e.message, true); }
}
export const q = encodeURIComponent;

// DOM sûr : les données serveur passent toujours par textContent.
export function h(tag, props = {}, ...children) {
  const node = document.createElement(tag);
  for (const [k, v] of Object.entries(props || {})) {
    if (v == null || v === false) continue;
    if (k === "class") node.className = v;
    else if (k.startsWith("on")) node.addEventListener(k.slice(2), v);
    else if (k === "html") node.innerHTML = v; // uniquement du contenu statique interne (icônes)
    else if (k === "style") node.style.cssText = v;
    else if (k.includes("-")) node.setAttribute(k, v);
    else node[k] = v;
  }
  for (const c of children.flat()) if (c != null && c !== false) node.append(c);
  return node;
}

export const ico = (name) => h("span", { html: icon(name), style: "display:inline-flex" });

export const fmt = {
  bytes(n) {
    if (n == null) return "—";
    const u = ["o", "Ko", "Mo", "Go", "To"]; let i = 0;
    while (n >= 1024 && i < u.length - 1) { n /= 1024; i++; }
    return (n >= 100 || i === 0 ? n.toFixed(0) : n.toFixed(1)) + " " + u[i];
  },
  rate(n) { return n == null ? "—" : fmt.bytes(n) + "/s"; },
  dur(s) {
    const d = Math.floor(s / 86400), hh = Math.floor((s % 86400) / 3600), m = Math.floor((s % 3600) / 60);
    return d ? `${d}j ${hh}h` : hh ? `${hh}h ${String(m).padStart(2, "0")}m` : `${m}m ${String(s % 60).padStart(2, "0")}s`;
  },
  date: (ts) => new Date(ts * 1000).toLocaleString("fr-FR", { day: "2-digit", month: "short", hour: "2-digit", minute: "2-digit" }),
  ago(ts) {
    const s = Math.max(0, Date.now() / 1000 - ts);
    return s < 60 ? "à l'instant" : s < 3600 ? `il y a ${Math.floor(s / 60)} min` : s < 86400 ? `il y a ${Math.floor(s / 3600)} h` : fmt.date(ts);
  },
};

// Couleur selon seuil (pour jauges).
export const level = (v, warn = 70, bad = 90) => (v >= bad ? "var(--bad)" : v >= warn ? "var(--warn)" : "var(--ink)");

export function toast(msg, bad = false) {
  const t = h("div", { style: `position:fixed;right:20px;bottom:20px;z-index:99;padding:10px 14px;background:${bad ? "var(--bad)" : "var(--ink)"};color:#000;font-size:11px;text-transform:uppercase;letter-spacing:.08em` }, msg);
  document.body.append(t);
  setTimeout(() => t.remove(), 3200);
}
