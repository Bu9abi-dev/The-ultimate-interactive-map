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

  // ---------- what only a PC has: windows, hotkeys, a backup folder ----------
  for (const e of [...all(".nav-row[data-go=keys], #runTour, #backup, #apsBtn, #faqKeys, #faqTorn, [data-i18n='size.popout'], [data-i18n='hoyo.s2v'], #hoyo .guide img, [data-i18n='hoyo.h3'], [data-i18n='hoyo.h3'] + dd"),
    $("phoneWay"), $("win").closest("section"), $("autoStart").closest("label"), $("software").closest("section"),
    ...["panelW", "cardW", "iconSize"].map(id => $(id).closest(".field")), document.querySelector("[data-i18n='about.adminTitle']").closest("section")]) e.classList.add("no-droid");
  const backup = document.querySelector("#setup section[data-title='setup.backup.title']");
  backup.classList.add("no-droid"); $("setup").append(backup);  // no page of the wizard any more

  // ---------- the fourth tab: the PC's settings and "My progress", a page at a time ----------
  for (const s of panel.children) if ((s.dataset.in || s.classList.contains("page-head")) && s.dataset.phone === undefined) s.dataset.phone = "more";
  const root = document.querySelector("section[data-in=settings]");
  root.prepend(make(row('data-go="progress"', "chart", "page.progress", "row.bring")));
  const maps = make('<section data-in="settings" data-phone="more"><p class="label" data-i18n="mapSel.label"></p></section>');
  maps.append($("mapSel")); root.before(maps);  // on the PC it's on the map
  root.after(make(`<section data-in="settings" data-phone="more">${row('id="updRow"', "update", "tools.check")}</section>`));
  $("updRow").addEventListener("click", () => $("updTop").click());
  const asks = make('<div class="asks"></div>'); asks.append(...all(".extras .hi")); body.append(asks);  // Feedback and Support: on the map, not only in the fourth tab
  $("reportFaq").addEventListener("click", () => document.querySelector(".ptabs [data-page=more]").click());  // the FAQ is a page of that tab
  document.querySelector(".ptabs [data-page=more]").addEventListener("click", () => showPage("settings"));
  for (const b of all(".way")) b.addEventListener("click", () => document.querySelector(".ptabs [data-page=more]").click());  // so is "Over the game"
  document.querySelector(".nav-row[data-go=sizes]").dataset.modes = "nearby full custom";  // only the badge has a size here
  $("spot").closest(".field").after(make('<p class="hint" data-i18n="android.badgeHelp"></p>'));  // a finger moves and folds it

  // ---------- how you see the map while you play, and tracking itself ----------
  const float = $("popout").closest("label"); float.removeAttribute("data-modes");  // no overlay mode here: the page itself floats
  const play = make(`<section data-in="over" data-phone="more"><p class="label" data-i18n="android.play"></p><p class="hint" data-i18n="opt.popoutHint"></p>${flip("android.twoScreens", "twoScreens")}<p class="hint" data-i18n="android.twoScreensHint"></p></section>`);
  play.firstElementChild.after(float); document.querySelector("section[data-in=over]").before(play);
  document.querySelector("section[data-in=track]").before(make(`<section data-in="track" data-phone="more">${flip("android.track", "track")}<p class="hint" data-i18n="android.trackHint"></p></section>`));
  document.querySelector("#setup section[data-title='setup.options.title']").prepend(make(
    `<div class="card">${flip("android.track", "track")}<p class="hint" data-i18n="android.trackHint"></p></div>`));

  // ---------- setup asks it first: where the map is while you play. Which of two screens the game is on is not ours to offer ----------
  const pic = d => `<svg width="28" height="28" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linejoin="round" aria-hidden="true"><path d="${d}"/></svg>`;
  const how = make(`<section data-title="android.how.title" hidden><p data-i18n="android.how.text"></p>
    <div class="seg how" role="radiogroup" data-i18n-aria="android.how.title">
      <label><input type="radio" name="how" value="phone">${pic("M3 4.5h7.5v15H3zM13.5 4.5H21v15h-7.5zM5.5 16.5h2.5M16 16.5h2.5")}<span><span data-i18n="android.how.phone"></span> <small data-i18n="mode.recommended"></small></span></label>
      <label><input type="radio" name="how" value="one">${pic("M3 6h18v12H3zM13 8.5h6v4h-6z")}<span data-i18n="android.how.one"></span></label>
      <label><input type="radio" name="how" value="two">${pic("M5 2.5h14v8.5H5zM7 13h10v8.5H7z")}<span data-i18n="android.twoScreens"></span></label>
    </div>
    <div class="card" data-how="phone"><p data-i18n="android.how.phoneHelp"></p><button class="ghost" id="howPhone" data-i18n="android.how.phoneGo"></button></div>
    <div class="card" data-how="one"><p data-i18n="android.how.oneHelp"></p>${flip("opt.popout", "popout")}<p class="hint" data-i18n="opt.popoutHint"></p></div>
    <div class="card" data-how="two"><p data-i18n="android.twoScreensHint"></p></div></section>`);
  document.querySelector("#setup section[data-title='setup.welcome.title']").after(how);
  // each choice is a few of the settings under More, set together. A second phone: nothing floats, no badge, the map is served
  const set = (k, v) => CatlasHost.call("setOption", JSON.stringify([k, v]));
  for (const r of how.querySelectorAll("[name=how]")) r.addEventListener("change", () => {
    set("twoScreens", String(r.value === "two"));
    if (r.value === "phone") { set("popout", "false"); set("mode", "safe"); }
    CatlasHost.call("setPhone", JSON.stringify([r.value === "phone"]));
  });

  // ---------- what Catlas reads, on the map while it tracks: the game's minimap, a picture a second. Tap it for the rest ----------
  const seen = make('<button class="seen" id="seen" hidden data-i18n-aria="preview.label"><img alt=""></button>');
  body.append(seen);

  // ---------- the on-screen keyboard: it takes half the screen, more on a handheld's small one ----------
  let wide = innerWidth, high = innerHeight;  // the page's height without it
  addEventListener("resize", () => {
    if (innerWidth !== wide) [wide, high] = [innerWidth, innerHeight];  // turned, floating, on the other screen
    high = Math.max(high, innerHeight);
    const field = (document.activeElement || body).closest(".search, .txt");
    if (body.classList.toggle("typing", !!field && high - innerHeight > 120)) field.scrollIntoView({ block: "start" });
  });

  // ---------- once the page's script has run: its functions are there to build on. Then the app is told ----------
  app.ready = () => {
    PARENT.progress = "settings";
    const show = showPage, opts = setOpts, sub = setStatusSub;
    window.showPage = name => { show(name); panel.dataset.sub = name; };
    const idle = () => { if (cfg && (last.status || ["idle"])[0] === "idle") $("statusSub").textContent = t(cfg.opts.track ? "status.pickWindow" : "android.trackOff"); };
    window.setStatusSub = () => { sub(); idle(); };
    let two = false;
    const phone = setPhone, picked = () => {  // setup's page shows what the settings say
      const v = (last.phone || {}).on ? "phone" : two ? "two" : "one";
      for (const r of how.querySelectorAll("[name=how]")) r.checked = r.value === v;
      for (const c of how.querySelectorAll("[data-how]")) c.hidden = c.dataset.how !== v;
    };
    window.setOpts = o => { opts(o); body.classList.toggle("no-track", !o.track); idle(); two = o.twoScreens; picked(); };
    window.setPhone = p => { phone(p); picked(); };
    $("howPhone").addEventListener("click", openPhone);
    const status = setStatus, preview = setPreview, stepTo = setupStep;
    window.setStatus = (state, sub) => { status(state, sub); seen.dataset.s = state; if (!tracking) seen.hidden = true; };
    window.setPreview = url => { preview(url); seen.firstChild.src = url; seen.hidden = !tracking; };
    seen.addEventListener("click", openCap);
    window.setupStep = i => { stepTo(i); if (document.activeElement.matches(".txt")) $("setupNext").focus(); };  // no keyboard nobody asked for
    CatlasHost.call("ready", "[]");
  };
  // Android made the app a small window over the game, or full again. There it's only the map around you, and it can't
  // be touched: far enough out to show more than the game's own minimap does
  let zoomed = null;
  body.append(make('<p class="over-note" role="status" data-i18n="android.overMinimap"></p>'));
  app.over = on => body.classList.toggle("over", on);  // it lies on the game's minimap, which the app reads: droid.on_float
  app.pip = on => {
    body.classList.toggle("pip", on);
    if (!map || on === (zoomed !== null)) return;
    drawFloors();  // there it shows the ground you walk on, see drawFloors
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
