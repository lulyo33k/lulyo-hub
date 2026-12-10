// Flux temps réel (WebSocket) partagé par toutes les pages.
const subs = new Set();
const statusSubs = new Set();
let last = null, ws = null, delay = 1000, stopped = false;

export const lastSnapshot = () => last;
export function onLive(fn) { subs.add(fn); if (last) fn(last); return () => subs.delete(fn); }
export function onStatus(fn) { statusSubs.add(fn); return () => statusSubs.delete(fn); }
const setStatus = (ok) => statusSubs.forEach((f) => f(ok));

export function connectLive() {
  stopped = false;
  ws = new WebSocket(`${location.protocol === "https:" ? "wss" : "ws"}://${location.host}/api/system/ws`);
  ws.onopen = () => { delay = 1000; setStatus(true); };
  ws.onmessage = (e) => { last = JSON.parse(e.data); subs.forEach((f) => f(last)); };
  ws.onclose = (e) => {
    setStatus(false);
    if (e.code === 4401) return location.reload(); // session révoquée
    if (!stopped) setTimeout(connectLive, (delay = Math.min(delay * 1.6, 10000)));
  };
}
export function disconnectLive() { stopped = true; ws?.close(); }
