// This page on a phone, served by the app over the home network (ultimap/phone.py). Runs before the page's own script
// and stands in for the Qt bridge: the app's calls arrive as events, ours go back as POSTs.
window.PHONE = true;
window.qt = {};
let events, heard = 0;

function QWebChannel(_, done) {
  const send = name => (...args) => { fetch("call/" + name, { method: "POST", body: JSON.stringify(args) }).catch(() => {}); };
  done({ objects: { bridge: new Proxy({ ready: listen }, { get: (own, name) => own[name] || send(name) }) } });
}

const mapKey = m => [m.tileUrl, m.width, m.height, m.maxZoom].join();
function listen() {
  if (events) events.close();
  heard = Date.now();
  events = new EventSource("events");
  events.addEventListener("ping", () => { heard = Date.now(); });
  events.onerror = lost;
  events.onmessage = e => {
    heard = Date.now();
    const [fn, ...args] = JSON.parse(e.data);
    if (fn !== "init" || !map) window[fn](...args);
    else if (mapKey(args[0]) !== mapKey(cfg)) location.reload();  // another map
    else setOpts(args[0].opts);  // back after a pause: keep the view, the rest follows
  };
}
const lost = () => setStatus("error", { k: "phone.lost" });
setInterval(() => {  // the app sends at least a ping every 10 s; a dropped Wi-Fi gives no error by itself
  if (Date.now() - heard > 25000 || events && events.readyState === EventSource.CLOSED) { lost(); listen(); }
}, 5000);
document.addEventListener("visibilitychange", () => { if (!document.hidden && Date.now() - heard > 3000) listen(); });  // unlocked

// ---------- layout: the map on top, the panel under it (beside it in landscape); the status row makes the panel smaller ----------
{
  const status = document.getElementById("status"), more = document.getElementById("capOpen");
  more.innerHTML = '<svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M6 9l6 6 6-6"/></svg>';
  more.removeAttribute("aria-haspopup"); more.setAttribute("aria-expanded", "true");
  more.dataset.i18nAria = more.dataset.i18nTitle = "phone.panel";
  status.addEventListener("click", e => {
    e.stopImmediatePropagation();  // on the PC it opens the capture details
    more.setAttribute("aria-expanded", !document.body.classList.toggle("small"));
  }, true);
  const resized = new ResizeObserver(() => {
    if (!map) return;
    map.invalidateSize({ pan: false });
    if (follow && map.hasLayer(player) && !cam.frame) { cam.t = performance.now(); cam.frame = requestAnimationFrame(glide); }  // back to the middle
  });
  addEventListener("DOMContentLoaded", () => resized.observe(document.getElementById("map")));  // once the page's script has run
  document.getElementById("map").addEventListener("touchstart", () => {  // following: pinch zooms around you, not the fingers
    if (map) map.options.touchZoom = follow ? "center" : true;
  }, { capture: true, passive: true });
}

// ---------- keep the screen on ----------
// The Wake Lock API needs https, which a PC on your Wi-Fi can't offer. A playing video keeps the screen on too, so a
// silent clip plays behind the map. Safari only counts one with sound switched on (the clip's is silent), started by a
// tap and not looping; the others count a muted one as long as it is big, and muted leaves your music alone.
{
  const clip = document.createElement("video"), hint = document.createElement("button"), apple = /Apple/.test(navigator.vendor);
  clip.className = "awake"; clip.playsInline = true; clip.muted = !apple; clip.setAttribute("aria-hidden", "true");
  if (navigator.audioSession) navigator.audioSession.type = "ambient";  // Safari: don't stop your music either
  clip.addEventListener("timeupdate", () => { if (clip.currentTime > 4) clip.currentTime = 0; });
  hint.className = "awake-hint"; hint.dataset.i18n = "phone.awake"; hint.hidden = true;
  document.body.append(clip, hint);
  const play = () => { if (clip.src && clip.paused && !document.hidden) clip.play().then(() => { hint.hidden = true; }, () => { hint.hidden = false; }); };
  fetch("wake.mp4").then(r => r.blob()).then(b => { clip.src = URL.createObjectURL(b); play(); });  // blob: Safari wants range requests otherwise
  document.addEventListener("click", play, true);
  document.addEventListener("visibilitychange", play);
}
