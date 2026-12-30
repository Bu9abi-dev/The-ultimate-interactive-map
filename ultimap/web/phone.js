// This page on a phone, served by the app over the home network (ultimap/phone.py). Runs before the page's own script
// and stands in for the Qt bridge: the app's calls arrive as events, ours go back as POSTs.
// The Android app shows this layout too (window.ANDROID, see android.js): there the app is in the phone itself, so
// calls go straight to it and nothing here listens to the network.
window.PHONE = true;
window.qt = {};
let events, heard = 0;

function QWebChannel(_, done) {
  const app = window.ANDROID;
  const send = name => (...args) => { app ? CatlasHost.call(name, JSON.stringify(args)) : fetch("call/" + name, { method: "POST", body: JSON.stringify(args) }).catch(() => {}); };
  done({ objects: { bridge: new Proxy({ ready: app ? app.ready : listen }, { get: (own, name) => own[name] || send(name) }) } });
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
if (!window.ANDROID) {
  setInterval(() => {  // the app sends at least a ping every 10 s; a dropped Wi-Fi gives no error by itself
    if (Date.now() - heard > 25000 || events && events.readyState === EventSource.CLOSED) { lost(); listen(); }
  }, 5000);
  document.addEventListener("visibilitychange", () => { if (!document.hidden && Date.now() - heard > 3000) listen(); });  // unlocked
}

// ---------- layout: the map on top, a sheet with three tabs under it (beside it in landscape) ----------
{
  const $ = id => document.getElementById(id), status = $("status"), more = $("capOpen"), panel = document.querySelector(".panel"), body = document.body;
  const icon = d => `<svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="${d}"/></svg>`;
  panel.prepend(status, $("nearBox"));  // on the PC they lie on the map
  more.innerHTML = icon("M6 9l6 6 6-6");
  more.removeAttribute("aria-haspopup"); more.setAttribute("aria-expanded", "true");
  more.dataset.i18nAria = more.dataset.i18nTitle = "phone.panel";

  // three sizes: only the top row and the tabs, half, almost everything
  const SIZES = ["small", "half", "tall"], flat = matchMedia("(orientation: landscape) and (min-aspect-ratio: 3/2), (orientation: landscape) and (min-width: 700px)");  // as in phone.css
  const setSize = name => {
    for (const s of SIZES) body.classList.toggle(s, s === name);
    more.setAttribute("aria-expanded", name !== "small"); if (name === "small") panel.scrollTop = 0;
  };
  let drag = null;  // { y, h, at, v }: where it began, the height then, the last move and its speed
  status.addEventListener("pointerdown", e => { drag = flat.matches ? null : { y: e.clientY, h: panel.offsetHeight, at: e }; });
  status.addEventListener("pointermove", e => {
    if (!drag || !drag.on && Math.abs(e.clientY - drag.y) < 8) return;
    if (!drag.on) { drag.on = true; status.setPointerCapture(e.pointerId); panel.classList.add("drag"); }
    drag.v = (drag.at.clientY - e.clientY) / Math.max(1, e.timeStamp - drag.at.timeStamp); drag.at = e;
    panel.style.height = Math.max(100, Math.min(innerHeight - 72, drag.h + drag.y - e.clientY)) + "px";
  });
  const drop = () => {
    if (!drag || !drag.on) return;
    const h = panel.offsetHeight + drag.v * 200, low = innerHeight * .3, high = innerHeight * .65;  // where a flick would take it
    panel.classList.remove("drag"); panel.style.height = "";
    setSize(h < low ? "small" : h < high ? "half" : "tall");
  };
  status.addEventListener("pointerup", drop); status.addEventListener("pointercancel", drop);
  status.addEventListener("click", e => {
    if (e.target.closest(".fab, .go-top")) return;
    e.stopImmediatePropagation();  // on the PC it opens the capture details
    if (!drag || !drag.on) setSize(body.classList.contains("small") || body.classList.contains("tall") ? "half" : "small");
  }, true);
  for (const b of [$("pickSpot"), $("findMe")]) { more.before(b); b.addEventListener("click", e => e.stopPropagation()); }  // off the map

  const tabs = document.createElement("nav"); tabs.className = "ptabs"; tabs.dataset.phone = "";
  const show = name => {
    panel.dataset.page = name; panel.scrollTop = 0;
    for (const b of tabs.children) b.dataset.page === name ? b.setAttribute("aria-current", "true") : b.removeAttribute("aria-current");
  };
  for (const [name, key, d] of [["near", "nearby.label", "M12 21s-7-6.2-7-11.5a7 7 0 0 1 14 0C19 14.8 12 21 12 21zM12 7v5M9.5 9.5h5"], ["routes", "phone.routes", "M6 19a2 2 0 1 0 0-.01M18 5a2 2 0 1 0 0-.01M8 19h7a3.5 3.5 0 0 0 0-7H9a3.5 3.5 0 0 1 0-7h7"],
    ["show", "phone.filters", "M4 7h10M18 7h2M16 5v4M4 17h2M10 17h10M8 15v4"], ...(window.ANDROID ? [["more", "android.more", "M4 6h16M4 12h16M4 18h16"]] : [])]) {
    const b = document.createElement("button"); b.dataset.page = name; b.innerHTML = icon(d) + `<span data-i18n="${key}"></span>`;
    b.addEventListener("click", () => { hideNear(); show(name); if (body.classList.contains("small")) setSize("half"); });
    tabs.append(b);
  }
  panel.append(tabs); show("near"); setSize("half");
  panel.addEventListener("click", e => {  // these show something on the map: make room for it
    if (e.target.closest("#guideGo, #routeGo")) setSize("small");
    else if (body.classList.contains("tall") && e.target.closest(".go")) setSize("half");
  });

  if (document.fullscreenEnabled && !window.ANDROID) {  // not on iPhones: there it takes the home screen, see HEAD in phone.py
    const b = document.createElement("button"); b.className = "fab round full"; b.dataset.i18nAria = b.dataset.i18nTitle = "phone.full";
    b.innerHTML = icon("M4 9V4h5M20 9V4h-5M4 15v5h5M20 15v5h-5");
    b.addEventListener("click", () => document.fullscreenElement ? document.exitFullscreen() : document.documentElement.requestFullscreen().catch(() => {}));
    body.append(b);
  }

  // a tapped pin opens as a card in the sheet's place, with a ring around the pin, instead of a bubble over the map
  const card = document.createElement("section"); card.className = "near"; card.id = "pin"; body.append(card);
  L.Popup.include({ getPane: () => card, _updateLayout() {}, _updatePosition() {}, _adjustPan() {}, _animateZoom() {} });
  let ring;
  L.Map.addInitHook(function () {
    this.on("popupopen", e => {
      body.classList.toggle("ispin", !!e.popup.getContent().querySelector(".acts"));  // a farming item has only its name
      ring = L.circleMarker(e.popup.getLatLng(), { radius: 22, color: "#F2C46D", weight: 3, fill: false, interactive: false }).addTo(this);
      setTimeout(() => { if (!follow) this.panInside(e.popup.getLatLng(), { padding: [40, 60] }); }, 320);  // once the map has got smaller
    });
    this.on("popupclose", () => { body.classList.remove("ispin"); ring.remove(); });
  });

  const guide = $("guide"), resized = new ResizeObserver(() => {
    if (!map) return;
    map.invalidateSize({ pan: false });
    nearH = guide.hidden ? 0 : guide.offsetTop + guide.offsetHeight;  // a guided route's directions cover the map's top
    if (follow && map.hasLayer(player) && !cam.frame) { cam.t = performance.now(); cam.frame = requestAnimationFrame(glide); }  // back to the middle
  });
  addEventListener("DOMContentLoaded", () => { resized.observe($("map")); resized.observe(guide); });  // once the page's script has run
  $("map").addEventListener("touchstart", () => {  // following: pinch zooms around you, not the fingers
    if (map) map.options.touchZoom = follow ? "center" : true;
  }, { capture: true, passive: true });
}

// ---------- keep the screen on ----------
// The Wake Lock API needs https, which a PC on your Wi-Fi can't offer. A playing video keeps the screen on too, so a
// silent clip plays behind the map. Safari only counts one with sound switched on (the clip's is silent), started by a
// tap and not looping; the others count a muted one as long as it is big, and muted leaves your music alone.
if (!window.ANDROID) {  // there the game is on the same device, and keeps it awake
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
