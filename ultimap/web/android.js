// Catlas as an Android app: this page in the app's own WebView (ultimap/droid.py makes it from index.html). Runs after
// phone.js, which lays the page out for a phone, and before the page's own script, which wires up what is added here.
// Nothing the page's script looks up by id is ever removed: what Android has no use for gets the class no-droid.
{
  const $ = id => document.getElementById(id), all = q => [...document.querySelectorAll(q)], body = document.body, panel = document.querySelector(".panel"), app = window.ANDROID;
  const make = html => { const t = document.createElement("template"); t.innerHTML = html; return t.content.firstElementChild; };
  const flip = (key, opt) => `<label class="switch"><span data-i18n="${key}"></span><input type="checkbox" role="switch" data-opt="${opt}"></label>`;
  const row = (attrs, icon, title, sub) => `<button class="nav-row" ${attrs}><span class="ico"><svg class="i" aria-hidden="true"><use href="#i-${icon}"/></svg></span>` +
    `<span class="what"><b data-i18n="${title}"></b>${sub ? `<small data-i18n="${sub}"></small>` : ""}</span></button>`;
  body.classList.add("android");

  // ---------- what only a PC has: windows, hotkeys, a backup folder, the phone as its second screen ----------
  for (const e of [...all(".nav-row[data-go=keys], #phoneBtn, #runTour, #backup, [data-i18n='size.popout'], [data-i18n='hoyo.s2v'], #hoyo .guide img, [data-i18n='hoyo.h3'], [data-i18n='hoyo.h3'] + dd"),
    $("win").closest("section"), $("autoStart").closest("label"), $("software").closest("section"), $("overlay").closest("label"), $("path").closest("label"),
    ...["panelW", "cardW", "iconSize"].map(id => $(id).closest(".field")), document.querySelector("[data-i18n='about.adminTitle']").closest("section")]) e.classList.add("no-droid");
  const backup = document.querySelector("#setup section[data-title='setup.backup.title']");
  backup.classList.add("no-droid"); $("setup").append(backup);  // no page of the wizard any more

  // ---------- the fourth tab: the PC's settings and "My progress", a page at a time ----------
  for (const s of panel.children) if ((s.dataset.in || s.classList.contains("page-head")) && s.dataset.phone === undefined) s.dataset.phone = "more";
  const root = document.querySelector("section[data-in=settings]");
  root.prepend(make(row('data-go="progress"', "chart", "page.progress", "row.bring")));
  const maps = make('<section data-in="settings" data-phone="more"><p class="label" data-i18n="mapSel.label"></p></section>');
  maps.append($("mapSel")); root.before(maps);  // on the PC it's on the map
  root.after(make(`<section data-in="settings" data-phone="more">${row('id="updRow"', "update", "tools.check")}${row('data-link="tip"', "heart", "rail.support", "tools.tipHint")}${row('id="reportRow"', "flag", "tools.report")}</section>`));
  $("updRow").addEventListener("click", () => $("updTop").click()); $("reportRow").addEventListener("click", () => $("reportBtn").click());
  document.querySelector(".ptabs [data-page=more]").addEventListener("click", () => showPage("settings"));
  document.querySelector(".nav-row[data-go=sizes]").dataset.modes = "nearby full custom";  // only the badge has a size here

  // ---------- how you see the map while you play, and tracking itself ----------
  const float = $("popout").closest("label"); float.removeAttribute("data-modes");  // no overlay mode here: the page itself floats
  const play = make(`<section data-in="over" data-phone="more"><p class="label" data-i18n="android.play"></p><p class="hint" data-i18n="opt.popoutHint"></p>${flip("android.twoScreens", "twoScreens")}<p class="hint" data-i18n="android.twoScreensHint"></p></section>`);
  play.firstElementChild.after(float); document.querySelector("section[data-in=over]").before(play);
  document.querySelector("section[data-in=track]").before(make(`<section data-in="track" data-phone="more">${flip("android.track", "track")}<p class="hint" data-i18n="android.trackHint"></p></section>`));
  document.querySelector("#setup section[data-title='setup.options.title']").prepend(make(
    `<div class="card"><p class="label" data-i18n="android.play"></p>${flip("opt.popout", "popout")}${flip("android.twoScreens", "twoScreens")}<p class="hint" data-i18n="android.twoScreensHint"></p>${flip("android.track", "track")}</div>`));

  // ---------- once the page's script has run: its functions are there to build on. Then the app is told ----------
  app.ready = () => {
    PARENT.progress = "settings";
    const show = showPage, opts = setOpts, sub = setStatusSub;
    window.showPage = name => { show(name); panel.dataset.sub = name; };
    const idle = () => { if (cfg && (last.status || ["idle"])[0] === "idle") $("statusSub").textContent = t(cfg.opts.track ? "status.pickWindow" : "android.trackOff"); };
    window.setStatusSub = () => { sub(); idle(); };
    window.setOpts = o => { opts(o); body.classList.toggle("no-track", !o.track); idle(); };
    CatlasHost.call("ready", "[]");
  };
  // Android made the app a small window over the game, or full again. There it's only the map around you, and it can't
  // be touched: far enough out to show more than the game's own minimap does
  let zoomed = null;
  app.pip = on => {
    body.classList.toggle("pip", on);
    if (!map || on === (zoomed !== null)) return;
    const zoom = on ? maxZoom - 1 : zoomed;
    zoomed = on ? map.getZoom() : null;
    if (on) setFollow(true);
    follow && map.hasLayer(player) ? centerOn(player.getLatLng(), zoom, { animate: false }) : map.setZoom(zoom, { animate: false });
  };
  // Android's back button. false: nothing here to go back from, so the app steps aside
  app.back = () => {
    const first = document.querySelector(".ptabs button");
    if (picking || all(".setup").some(d => !d.hidden)) document.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape" }));  // as on the PC
    else if (body.classList.contains("ispin")) map.closePopup();
    else if (panel.dataset.page === "more") PARENT[page] ? goBack() : first.click();
    else if (!$("near").hidden) hideNear();
    else if (panel.dataset.page !== "near") first.click();
    else return false;
    return true;
  };
}
