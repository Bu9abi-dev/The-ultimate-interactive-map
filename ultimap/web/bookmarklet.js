// Runs on the HoYoLAB interactive map page as a bookmark, in the user's own browser.
// Reads the points the user marked as found there and downloads them as a claims file
// (["hoyolab-<point id>", ...]) for "Restore" in the app. Nothing is sent anywhere else.
(async () => {
  const MAPS = [2, 7, 9, 34, 36, 37, 40];
  const HOSTS = ["https://sg-public-api-static.hoyolab.com", "https://sg-public-api.hoyolab.com"];
  const PATH = "/common/map_user/ys_obc/v1/map/point/mark_map_point_list?app_sn=ys_obc&lang=en-us&map_id=";
  if (!/(^|\.)hoyolab\.com$/.test(location.hostname)) {
    alert("Ultimate Map: open the HoYoLAB interactive map, sign in there, then click this bookmark again.");
    return;
  }
  // HoYoLAB sends {list: [{point_id, map_id, id, label_id, ...}]} (seen 2026-12-22), but it isn't documented, so take any point_id, the id of an object with map
  // coordinates, or a plain list of numbers under a "list" or "...point..." key; fix here if HoYoLAB differs
  const ids = new Set();
  const isId = x => /^\d+$/.test(String(x));
  const walk = (v, key = "") => {
    if (Array.isArray(v)) {
      if (v.length && v.every(isId) && (key === "list" || /point/i.test(key))) v.forEach(x => ids.add(String(x)));
      return v.forEach(x => walk(x, key));
    }
    if (!v || typeof v !== "object") return;
    if (v.point_id != null) ids.add(String(v.point_id));
    else if (v.id != null && "x_pos" in v) ids.add(String(v.id));
    for (const [k, x] of Object.entries(v)) walk(x, k);
  };
  let loggedOut = false;
  for (const map of MAPS) {
    for (const host of HOSTS) {
      try {
        const r = await (await fetch(host + PATH + map, { credentials: "include" })).json();
        if (r.retcode === 0) { walk(r.data); break; }
        if (r.retcode === -2004 || r.retcode === -100) loggedOut = true;
      } catch (e) { /* try the next host */ }
    }
  }
  if (!ids.size) {
    alert(loggedOut ? "Ultimate Map: sign in to HoYoLAB on this page first, then click the bookmark again."
                    : "Ultimate Map: no found points on your HoYoLAB map yet.");
    return;
  }
  const blob = new Blob([JSON.stringify([...ids].sort().map(i => "hoyolab-" + i))], { type: "application/json" });
  const a = Object.assign(document.createElement("a"), { href: URL.createObjectURL(blob), download: "ultimap-hoyolab.json" });
  document.body.appendChild(a); a.click(); a.remove();
  alert("Ultimate Map: saved " + ids.size + " found points to ultimap-hoyolab.json. Now go back to Ultimate Map for step 5.");
})();
