# Catlas

<img src="tools/logo.svg" width="96" alt="The Catlas logo: a cat folded out of a paper map">

**A Genshin Impact map that follows you: it reads your minimap and shows the chests, oculi and puzzles around you, so you can tick them off without alt-tabbing.**

![The map following a short run past chests in Starfell Valley, with auto-collect ticking them off](docs/demo.gif)

<sub>The app itself, fed positions along a planned path past five chests (chests only, auto-collect on). Not game footage.</sub>

## What this app touches

- **The screen, read only.** It captures the game window's picture the way OBS or Discord screen share do (Windows Graphics Capture), in every overlay mode. If Windows refuses that, it copies the part of the screen where the game is, and then anything lying over the game is in the picture too. It uses the pictures in memory and throws them away. To find the game it reads the names of your open windows.
- **Over the game:** in the default mode, *Safest*, it draws nothing there; the other modes draw in the app's own separate windows on top.
- **The keyboard, for its hotkeys.** While the game or this app is the window in front, it sees every key you press, acts on its own hotkeys and drops the rest: nothing is saved, logged or sent. While you type in any other app it doesn't listen (it checks which window is in front four times a second). *Settings > Hotkeys* switches it off completely; every hotkey has a button too. The code is `HotkeyRelay` and `keys_on` in [`ultimap/app.py`](ultimap/app.py).
- **The clipboard, only when you press *Import what I copied*** in *Import from HoYoLAB* or *Import from the AppSample map*.
- **Never the game itself.** It never reads or writes game memory, never injects anything into the game, and never sends key presses or clicks to it.
- **Network:** only HoYoLAB's public map data (`sg-public-api-static.hoyolab.com`, `act-webstatic.hoyoverse.com`) and the HoYoverse image hosts those pins link to (icons, location photos). Downloads go out under the app's own name, Catlas; pictures its window loads directly carry the name of Qt WebEngine, the browser part built into it. Once per start, and when you press *Check for updates*, it also asks `api.github.com` for the latest release tag, so it can tell you a new version is out; it sends nothing about you, and *About & safety > Updates* turns the check at the start off. It downloads the new version from GitHub only when you press *Update now*. No account, no sign-in, no analytics. New versions are on [Releases](https://github.com/Bu9abi-dev/The-ultimate-interactive-map/releases).
- **Your home network, only if you turn on the phone map:** the PC then shows this map to devices on your network that have its private code (see *Phone as a second screen*). Off by default, and nothing goes over the internet.
- **Your data:** claims stay on your PC (`%APPDATA%\UltimateMap`), plus a copy in the backup folder you choose, if you choose one.
- **Administrator: optional, only for hotkeys.** Genshin runs as administrator, and Windows hides key presses in such a window from normal apps. So hotkeys only reach the app in game when it runs as administrator too. Reading the game's picture doesn't need it (tested on Windows Server 2025 with a window that runs as administrator). So the app asks Windows for it each time it starts. Say No, or switch off *Start as administrator* in *Settings*, and it runs as a normal user: everything else works, and every hotkey also has a button in the app. It asks only on an administrator's account, and the Microsoft Store version never does: there, right-click Catlas in the Start menu and pick *Run as administrator*.
- **Why SmartScreen warns:** the app isn't code-signed yet and the publisher is new, so Windows calls it unrecognised. Every release lists SHA256 checksums (also in `SHA256SUMS.txt`). Check your download in PowerShell with `Get-FileHash .\UltimateMap-Setup.exe` and compare. The [Microsoft Store version](https://apps.microsoft.com/detail/9NC3BT4N55H5) is signed by Microsoft and never gets that warning. For signing the direct download too, see [Code signing policy](#code-signing-policy).
- **Is it allowed?** This is a third-party tool, not made or endorsed by HoYoverse. It doesn't touch the game itself, so the risk is low, but it isn't zero in any mode, *Safest* included: use it at your own risk under HoYoverse's terms.

The app says the same under *About & safety* (*Settings*, then *Help and safety*), and its very first page has the short version. Privacy policy: [PRIVACY.md](PRIVACY.md).

## What it does

The app watches the game's minimap, works out where you are on the world map, zooms in on you and follows you as you move, with a photo card of the nearest chest, oculus or puzzle on the map. In every mode but *Safest*, walking up to an unclaimed chest or oculus shows a small round badge with its icon next to your minimap, or wherever you drag it; press **F8** (or *Claim* on the card) to claim it.

### Overlay modes

Pick one in *Settings* or in setup. All of them read the screen the same way; they differ in what is drawn over the game.

| Mode | Over the game | For |
|---|---|---|
| **Safest** (default) | Nothing | The map on a second screen |
| **Medium** (recommended) | Only the exploration badge, when something is close | One screen, as little as possible on it |
| **Experimental** | Badge, location photo, minimap icons and route path | The full overlay |
| **Custom** | Only what you switch on: badge, location photo, minimap icons, route path, pop-out map | For example the route path without the icons |

Each overlay has its own switch under the modes, in every mode; changing one turns the mode into *Custom*. To see the way without leaving the game, switch on the route path or the pop-out map and start a route.

*Experimental* and *Custom* work like the Discord or Xbox Game Bar overlay: the app's own window on top of the game, which doesn't change the game's files or memory. But the more it draws, the higher the chance that it's wrongly flagged as a cheat, and the risk is never zero.

### Phone as a second screen

No second monitor? Press *Map on phone* at the side, switch it on and scan the QR code. The map opens in the phone's browser, follows you live and claims with a tap; nothing to install. The app sends your position, the pins and the map art, never the game's picture.

- The phone and the PC must be on the same home network. The first time, Windows may ask whether to allow the app: allow it on *private* networks.
- The link holds a private code, so other people on your Wi-Fi can't open the map without it. *Make a new code* locks out phones that have the old link. The connection is plain `http`, so use it on a network you trust.
- The phone's screen stays on while the map is open (on an iPhone, after your first tap). Scan once: the open tab reconnects by itself when the app restarts.
- Drag the sheet under the map up or down for more list or more map. Tap a pin to see its photo and instructions.
- To get rid of the browser's bars: on Android tap the full-screen button, on an iPhone add the page to the home screen (*Share* > *Add to Home Screen*) and open it from there.

**The other way round:** you play on your phone and want the map on the PC. Press *Map on phone*, pick *I play on my phone* and scan that QR code with the phone. Catlas for Android opens, asks you, and the map shows in the PC's browser. The phone needs the [Android app](#catlas-for-android-beta), and both have to be on the same network.

### Features

- **Follows you**: the map zooms in on you and follows as you walk. Drag to look around, then press F6 or click *Follow me*.
- **Icons on the in-game minimap** (F10, *Experimental* or *Custom*): chest and oculus icons drawn right on top of Genshin's minimap, plus small arrows on its rim pointing to the nearest things just off it.
- **Put each overlay where you want it**: *Place them on the screen* (*Settings*, then *Over the game*) dims the game, and you drag the badge, its photo and the pop-out map to where they should be, or move them with the arrow keys. Each one stays there, at the same distance from its side of the screen on any screen size. Only the game's minimap stays free, because the app reads it. *Back to the original places* undoes it all.
- **Pop-out map** (*Custom*): a small always-on-top map around you, north up, with the same icons and route stops, for windowed play or a second screen. Drag to move it, drag its corner to resize, scroll to zoom. It stays up when you alt-tab and keeps your last position after you stop tracking.
- **One thing at a time**: five buttons on the left, *Near me*, *Follow a route*, *Farm an item*, *My progress* and *Settings*, plus *Map on phone*. The map fills the window, each button opens one page over its side, and *Back* or Esc closes it. What the map shows and the *Start* and *Stop* button are at the top of the map. *Settings* is a list with a page for each topic: language and look, overlays, tracking, hotkeys, phone, sizes, profiles, help.
- **Resizable**: drag the edge of an open page to make it wider or narrower, and click the photo on the card to make it large. *Sizes* in *Settings* has sliders for both, for the badge, its photo and the minimap icons, and one click back to the original sizes. Sizes are kept between runs. Windows like *Capture status* resize from their lower corner; those sizes last until you close the app.
- **Exploration badge** (F7, every mode but *Safest*): when you're next to something unclaimed, a small round icon appears near the minimap (or where you put it). F8 claims it. In *Experimental* and *Custom* its photo and instructions show under it too. A claimed one turns green, blinks four times and fades.
- **Near me**: in every mode, a card in the corner of the map shows the nearest unclaimed thing: its photo, how to get it, *Claim* and *Skip*. When two things overlap it shows both. *Show all* lists what else is near. Esc or ✕ hides it: then it only comes up when you reach something, until you press *Near me*.
- **Auto-collect** (on by default, a switch in *Settings*): stand at a chest, oculus or puzzle for six seconds, or stop at it and walk on (or teleport away), and it's claimed, with an Undo button for a few seconds. An oculus needs no stop. Running past a chest claims nothing. It goes by where you stand and can't see whether you opened it.
- **Two in one spot**: both show, each with its own key: F8 for the first, F9 for the second. Auto-collect takes the one closer to you and leaves the other.
- **Undo** (~, the key left of 1): take back the last claim or skip. Auto-collect never claims a pin again that you unclaimed: it stays until you claim or skip it yourself.
- **Starts by itself**: tracking begins when Genshin is open, and again after you reopen it. Press Stop and it stays stopped until then.
- **Nearby list**: the 4 closest unclaimed things. Click one to jump to it, or its ✓ to claim it.
- **Skip for now** (F11): quest not done yet, or too hard? Skip a pin from its popup or the card. It stays unclaimed, but the app stops leading you to it until you bring it back.
- **Guided route**: pick a region, a whole nation or the whole map, then everything or any mix of chests, oculi, puzzles and other. The app plans a route with little walking and leads you like a GPS: a card over the map says when to teleport and to which waypoint, then which way to walk, with a traced line and a list of steps. Until it ends, only its stops are offered to claim and drawn on the in-game minimap; the map itself still shows everything. Auto-collect claims only its stops too, even next to other things. With *Stay on a stop until I claim or skip it*, for puzzles that send you around, auto-collect is off on the route and the directions don't move on by themselves. Claimed and skipped pins drop off as you go, and if you end up far off the route it sends you back by waypoint. Stop it any time with *Stop route*, next to *Start route*. It works on your phone too. In *Experimental* the path and the teleport cue are also on the in-game minimap; in *Custom* they have their own switch, so you can have the path without the icons, and the pop-out map shows them too. The line is a soft curve that bends around water and cliffs, follows roads and stays in a cave's halls, and the plan teleports rather than swims when that's quicker. All that is read from the map's picture, so it can miss a wall or a height, and it doesn't know which waypoints you have unlocked. The rarity, difficulty and surface or underground filters count here too.
- **Underground**: the app finds you in caves, palaces and tunnels too. The surface goes dim, like in the game, and the floor you're on stands out with its name. Nearby and auto-collect then only count things on your floor, and routes go through the cave's entrance or the passage to the right level first. Entrances come from HoYoLAB; where it lists none, the line goes straight.
- **Filters**: the map starts with chests, oculi and puzzles. Everything else is up to you: enemies, flowers, ores, wood, fish, animals, waypoints and more, each picked from a list of pictures and shown on the map as its picture. Puzzles and devices only one region has (robots, barriers, Monetoo...) and one-time enemies (Local Legends, first-time victories) are under *Other*, and Remarkable Chests start switched off under *Rarity and difficulty*. A button on the map says what you've added and takes it off again, and every pin says which filter shows it. Hide what you've already claimed, and narrow it down to chest kinds (Common to Remarkable) or HoYoLAB's difficulty rating. Show only the pins on the surface, only the ones underground, or all: what's next to you, auto-collect and new routes follow that too.
- **Progress**: claimed count and bar. *See and mark regions* claims everything in a region, a nation or the whole map at once, or only one kind, such as every oculus or one kind of puzzle; *Undo* takes it back. Under *My progress*, **Save a copy** puts everything in one file: every profile with its claimed and skipped pins, your settings and your hotkeys. **From a Catlas file** brings it back, also on another PC or a phone: pins are added to the ones you have, and *Undo* takes it all out again. Between a PC and a phone, hotkeys and what shows over the game stay as they are. A backup folder gets the same file (`catlas-backup.json`) each time Catlas closes.
- **Import from HoYoLAB** without signing in to this app: HoYoLAB shows the list of points you marked as found in your own browser, you copy it, and the app reads the clipboard. It shows what it found before it claims anything, and *Take them out again* undoes the import later without touching your own claims.
- **Import from the AppSample map** (genshin-impact-map.appsample.com), on the PC: its page only shows how many of each kind you found, so Catlas takes over the kinds you finished there. You copy the page, and the app reads the clipboard.
- **Profiles**: separate claims per account (e.g. one per Genshin UID), switched in *Settings*.
- **Back up by itself** (*My progress*): pick a folder (a OneDrive folder is best) and every claim is copied there instantly. On a new or reinstalled PC, pick the same folder and your claims come back.
- **Facing arrow and route line**: your dot shows which way you face, with a dashed line to the nearest unclaimed thing.
- **Farm an item**: pick anything that grows back (crystal cores, a local specialty, a material, an ore or an enemy) and a nation or the whole map. It works like the guided route, through every spot of that item, and the places with the most for the time come first, so stop when you have enough. There's nothing to claim: a spot is ticked off once you've been there and walk on. Stop whenever you like: the app remembers what you farmed, per profile, and the next route leaves it out until it's back (enemies after 12 hours or at the daily reset, local specialties after 46 hours, crystal ore after 3 days...). *Put them back on the route*, under the item, does that right away. No waypoint there yet? Skip that place. Click the item again to unselect it; that ends its route too.
- **Filter by character**: pick a character and the map, the in-game minimap icons and the route list show only the local specialties, enemies and bosses they need for ascension and talents. The button at the bottom of the map switches it off.
- **All maps**: Teyvat, Enkanomiya, The Chasm: Underground Mines, Sea of Bygone Eras, Ancient Sacred Mountain, Temple of Space and Frost Moon. Pick one at the top of the map; it downloads the first time. While tracking, the app switches by itself when your minimap matches another map you've downloaded.
- **Full-detail map**: the art is shown at HoYoLAB's full size, twice the detail of the copy tracking uses. It downloads in the background the first time (about 80 MB for Teyvat) and resumes if you quit; the map works meanwhile.
- Overlays hide automatically when you alt-tab away from the game.
- **Feedback** (bottom left, and in *Settings*): a bug, an idea or a question, in a short [Google form](https://docs.google.com/forms/d/e/1FAIpQLSfV1tBf-uGQ7eTzvzh8I-YIdXBeynb10k56GwN7F0LMvjBQYQ/viewform). For a bug, press *Save the full log* there first and attach the .zip with a screenshot. Google asks you to sign in because the form takes files. No Google account? Open an [issue](https://github.com/Bu9abi-dev/The-ultimate-interactive-map/issues) here instead. The app shows what it fills in (its version and your Windows version), and nothing reaches us until you send it.
- **FAQ** (*Settings*): bans, what the app knows about your progress, the HoYoLAB import, hotkeys, other devices.
- **Languages**: English, Arabic, German and Russian, picked next to the flag at the bottom left, in *Settings* or on the first page (defaults to your Windows language when it is one of these). The names of pins, regions and floors switch with it, without a new download. Names and hints come from HoYoLAB in German and Russian too; it has no Arabic, so names stay English there. Hints HoYoLAB only has in English come from `ultimap/web/hints/<code>.json`. Arabic is laid out right to left; a switch in *Settings* lays it out left to right like English. To add a language, copy `ultimap/web/i18n/en.json` to `<code>.json` and translate the values, do the same in `ultimap/web/i18n-android`, and give it a flag (`f-<code>`) in `index.html`; `pytest` says what is still missing, down to each key and `{placeholder}`.

## Support the app

The app is free, with no ads and nothing locked. If it helped you, you can [leave a tip on Ko-fi](https://ko-fi.com/bu9abidev). A tip unlocks nothing: everyone gets the same app.

## Status

Prototype. Tracking works on real game screenshots (8/8 found). Real map art and pins come from the HoYoLAB interactive map via `tools/import_hoyolab.py` (see *Map data*).

## Install (Windows)

**From the Microsoft Store:** [Catlas Interactive Map](https://apps.microsoft.com/detail/9NC3BT4N55H5). No SmartScreen warning, and Windows keeps it up to date. Two differences: it starts without administrator rights, so for hotkeys in the game right-click Catlas in the Start menu and pick *Run as administrator* each time you play (every hotkey has a button too), and new versions arrive there later, because Microsoft checks each one.

**From GitHub:**

1. Open [Releases](https://github.com/Bu9abi-dev/The-ultimate-interactive-map/releases/latest) and download **UltimateMap-Setup.exe** (or **UltimateMap-portable.zip** if you don't want to install).
2. Optional but recommended: check it. In PowerShell, `Get-FileHash .\UltimateMap-Setup.exe` must print the SHA256 listed in the release notes.
3. Run it and pick a language. Windows SmartScreen may say the app is unrecognised (it isn't code-signed): click *More info*, then *Run anyway*. It installs for your user only (`%LOCALAPPDATA%\Programs\Catlas`), no administrator needed. Have an older version that installed to Program Files for all users? Uninstall it first so you don't end up with two.
4. Start **Catlas** from the Start menu (until December 2026 it was called Ultimate Map). First you pick your language, which setup and the tour are then in too. The next page says what the app reads and what it never does; meanwhile the HoYoLAB map downloads by itself (a few minutes, with a progress bar), then the app indexes it once. After setup, a short tour shows what each part does; *Show me around* under *Settings*, *Help and safety* starts it again.

**Updates:** when a new version is out, the app says so at the next start, or when you press *Updates* at the bottom left. *Update now* downloads the installer, checks its SHA256 against the one GitHub lists, installs it in the background while you keep using the map, and opens the new version, which shows what's new. No setup window, no questions; your claims and settings stay. The portable zip updates itself the same way, in the folder it is in. (Up to v0.1.191 the setup window still showed during an update, and the zip had to be downloaded again.)

The map data goes to `%LOCALAPPDATA%\UltimateMap\data` (maps other than Teyvat in `data\maps\<id>`); your claims to `%APPDATA%\UltimateMap\claimed.json` (skipped pins next to it in `skipped.json`). Uninstalling keeps both. *Update map* under *Settings*, *Help and safety* re-downloads the map.

## Catlas Beta: very experimental

New things are tried in **Catlas Beta** first. Expect bugs, and now and then a version that doesn't work at all. If you just want a map that works, use Catlas.

- Download **Catlas-Beta-Setup.exe** from the [beta page](https://github.com/Bu9abi-dev/The-ultimate-interactive-map/releases/tag/catlas-beta), which always has the newest one.
- It's an app of its own with a violet cat. Catlas stays installed and keeps working, and never offers you a beta as an update.
- It starts with a copy of your Catlas settings, claims and map, and never changes the ones in Catlas. What you claim in the beta isn't added there either; to bring it over, press *Save a copy* in the beta and *From a Catlas file* in Catlas (both under *My progress*).
- Its data is in `%APPDATA%\CatlasBeta` and `%LOCALAPPDATA%\CatlasBeta`.

## Catlas for Android (beta)

Catlas as an Android app, for playing Genshin on the same device. It runs the PC app's own code, and it has been tried on very few devices: expect bugs.

- Download it from the [Android beta page](https://github.com/Bu9abi-dev/The-ultimate-interactive-map/releases/tag/catlas-android-beta), which always has the newest build. It needs a 64-bit ARM device with Android 8 or newer, as the game itself does.
- **Catlas-Android-Beta.apk** is the full app. **Catlas-Android-Lite-Beta.apk** is for weaker devices: it looks for you half as often and on a smaller picture, and leaves out the full-size map art. In both, a switch turns tracking off, which leaves the map and your checklist. Both can be installed side by side.
- **On a phone** the map floats over the game as a small window (Android's picture-in-picture) once you press *Start* and switch to the game. What's next to you shows as a badge over the game, with *Claim* and *Skip* on it. Drag the badge to where you want it, and tap its round icon to fold it away or open it. Keep the floating map off the game's minimap: Catlas reads that, and waits while the window covers it.
- **Pins on the game's own minimap** (*Experimental*, or *Custom* with its switches): the nearest things and the route's line are drawn right on Genshin's minimap, with arrows on its rim for what is just off it. Android's screen capture sees what is drawn there, unlike the PC's, so Catlas draws at most six pins and takes them off for a moment whenever it loses you. If it loses you often, use *Medium*.
- **On a device with two screens** (an AYN Thor, for one) Catlas sits on the second screen and follows you there. The game has to be on the device's main screen, the only one Android lets an app read. After you touch the map, tap the game's screen once so your controls go back to it.
- **With a second phone**, which Catlas recommends if you have one: the device with the game reads the minimap, and the map opens in the other phone's browser, as the PC's [phone map](#phone-as-a-second-screen) does. Nothing shows over the game. Both have to be on the same Wi-Fi, or the second phone on the first one's hotspot. Pick *Second phone* in setup, or *More* > *Second phone or computer as the map*, press *Start*, open the game and scan the QR code with the other phone. It reads the screen as the other two ways do.
- Not in it yet: hotkeys, the tour, a backup folder (there is *Save a copy*), and updating by itself (it tells you and opens the download page).

What it touches on Android:

- **The screen, read only, and only while you track.** Android asks you each time you press *Start*, and shows its own sign while it runs. Android then gives the app the picture of the whole main screen, other apps and notifications included. The app copies only the top left corner out of it, where the game's minimap is, finds you with it and throws it away. Nothing is saved or sent. *Stop*, in the app or on its notification, ends it (Android 13 and newer ask you first whether Catlas may show notifications), and it ends by itself when the game hasn't been found for 30 minutes.
- **Over the game:** the floating map is the app's own page, made small by Android. The badge is a window over other apps, and so are the pins on the game's minimap in *Experimental*, a window your touches pass through. You allow them in Android's settings, or not: tracking works without them.
- **The clipboard, only when you press *Import what I copied***. Android 12 and newer tell you when an app does that.
- **Never the game itself.** It never reads or writes game memory, and never sends touches or key presses to it.
- **Network:** as on the PC, HoYoLAB's map data and pictures, and `api.github.com` for the number of the newest version.
- **Your Wi-Fi or hotspot, only if you turn on the map for a second phone:** the device then shows the map, your position and your marked pins to devices on that network that have its private code. Off by default. The game's picture is never sent, and nothing about it goes over the internet. The connection is plain `http`, so use it on a network you trust.
- **Your data** stays in the app's own storage. Uninstalling the app deletes it: save a copy of your claims first, under *More*.
- **Is it allowed?** As on the PC: a third-party tool, not made or endorsed by HoYoverse. The risk is low, but it isn't zero: use it at your own risk under HoYoverse's terms.

It is built by `.github/workflows/android.yml` from `android/` (Kotlin) and `ultimap/` (the Python code and the page, the same files the PC app uses; `ultimap/droid.py` is Android's side of it). Each build is tried on an emulator with a made-up map and pictures in the place of the game: `tests/android_e2e.py`.

## Run from source

```bat
py -3.12 -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
python tools\make_demo.py      :: fake map + markers + demo video, so you can try it now
python run.py
```

Click **Test with a screenshot or recording** under *Settings*, *Tracking* and pick `data\demo.mp4` to watch tracking work without the game.

### With the game

1. Genshin settings: **Display Mode** = borderless (windowed fullscreen), **Other > Minimap Lock** = *Lock direction*.
2. Hotkeys: Genshin runs elevated, and Windows blocks hotkeys from normal apps while the game has focus. So say Yes when Windows asks at the start (or click *Restart as administrator* in the app); otherwise use the app's buttons (*Claim* and *Skip* on the card, *Undo last change* under *My progress*, *Follow me*).
3. Tracking starts by itself once the game is open (a switch under *Settings*, *Tracking*); or press **Start** at the top of the map. The *Minimap the app sees* box should show your minimap; it follows when you switch between the keyboard and the controller layout.

**The window stays black?** The app notices this and restarts itself without the graphics card, about 10 seconds after it opened. If it doesn't, open *Catlas (black window fix)* from the Start menu (or `UltimateMap.exe --software`). *Draw without the graphics card* in *Settings* turns it off again.

**The window flickers or shows torn squares?** Turn on *Draw without the graphics card* under *Settings*, *Language and look*, and restart the app. NVIDIA cards did this while they were busy with the game.

Capture uses Windows Graphics Capture, so it keeps working when the game is behind YouTube or a browser. It stops while the game is minimised. Windows 10 draws a yellow frame around the game meanwhile; only Windows 11 lets an app leave it out.

### Hotkeys

They work while the game or the app is in front, and in game only when the app runs as administrator (see above); each one has a button in the app too. *Hotkeys* in *Settings* switches them all off. Change them in *Settings* under *Change hotkeys*: letters, numbers, ~, F1 to F24 and combinations with Ctrl, Alt or Shift. The defaults:

| Key | Action | Button in the app |
|---|---|---|
| F8 | Claim the marker next to you | *Claim* on its card |
| F9 | Claim the second one, when two are close | *Claim* on its card |
| F7 | Toggle the exploration badge (the mode becomes *Custom*) | *Exploration badge* switch in *Custom* |
| F6 | Re-centre the map on you (dragging the map turns follow off) | *Follow me* (bottom corner of the map, shows once you drag away) |
| F11 | Skip the nearby marker for now | *Skip* on its card |
| ~ (left of 1) | Undo the last claim or skip | *Undo last change* (*My progress*) |
| F10 | Toggle icons on the in-game minimap, not the route path (the mode becomes *Custom*) | *Icons on in-game minimap* switch in *Custom* |

## Map data

Get the real Teyvat map and pins from HoYoLAB (public data, no login needed; about 1,700 tiles, a few minutes):

```bat
python tools\import_hoyolab.py              :: chests (13) + oculi and other special items (4)
python tools\import_hoyolab.py --labels 13,4,1   :: also waypoints
python tools\import_hoyolab.py --map 7      :: another map: 7 Enkanomiya, 9 The Chasm: Underground Mines, 34 Sea of Bygone Eras,
                                            :: 36 Ancient Sacred Mountain, 37 Temple of Space, 40 Frost Moon (goes to data\maps\<id>)
```

This data belongs to HoYoverse. It stays in your `data/` folder; don't redistribute it.


`data/` holds everything game-specific and is not committed:

- `map.png`: the world map image. It must be the same art style as the minimap (the in-game map art), since tracking matches the two.
- `markers.json`: `[{"id": "...", "type": "Common Chest", "x": 1234.5, "y": 678.9, "note": "optional"}]`, with x/y in `map.png` pixels.
- Your claims are saved on your PC in `%APPDATA%\UltimateMap\claimed.json`, so re-cloning or re-importing never loses them.
- `hd.json` and `hd-<version>/`: HoYoLAB's own tiles up to full size, for display only (`ensure_hd` in `ultimap/importer.py`). Tracking and pins use `map.png`.
- `tiles/`, `map_features.npz` and the big `map_features.npz.*` next to it (left on the disk and read piece by piece): generated. Run `python tools/make_tiles.py data/map.png` after changing the map; the feature cache rebuilds itself.

Which items each character needs is in `ultimap/web/characters.json`, built from [genshin-db](https://github.com/theBowja/genshin-db) (MIT). After a game update with new characters, run `python tools\make_characters.py` to rebuild it.

## How tracking works

`ultimap/tracker.py`: crop the minimap (1080p rect `59,15,218,218`, scaled by window height) and mask out the player arrow.

- **While you walk**: the minimap is laid over the map art around your last position, and the best fitting place is where you are now. This compares the whole picture, so it also works where there is little to recognise.
- **Lost**: SIFT features against the indexed ones around your last position, then a wider look at each of the minimap's zooms (the game shows a half of the usual area in some palaces and a third of it in Mondstadt's city), then features against the whole map. A match only counts if the minimap also looks like that place.
- **Icons and pins** on the minimap (white lines and what they enclose) are painted over and left out of the comparison.
- **Still lost**, with the player arrow visible: the picture is laid over the whole surface, one zoom at a time. That finds you in a city or under many pins, where features don't match. It takes 1 to 3 seconds per zoom on one core, so it runs less and less often while nothing is found. It expects the minimap to point north (*Lock direction*).
- **Underground**: the game draws your floor's own art over a dimmed surface. The app builds the same picture for every floor around you from HoYoLAB's floor images, and the one that looks most like your minimap is the floor you're on. With no last position it searches small pictures of all floors.

`ultimap/gate.py` notices menus over the minimap (its "N" is gone) and only believes a jump across the map once it repeats.

## How the phone map works

`ultimap/phone.py` is a small web server (Python's own, port 47830) that serves the app's page, `ultimap/web/index.html`, under `/<code>/`. On the phone, `phone.js` stands in for the Qt bridge: what the app calls on its page arrives as server-sent events, and taps come back as POSTs that only reach the calls listed in `CALLS`. A new `self.js("…")` function has to be put in `STATE`, `EVENTS` or `PC_ONLY` there; a test checks it.

## Build the .exe

GitHub Actions (`.github/workflows/build.yml`) builds the exe, the zip and the installer on every push to `main` and publishes them as a Release, with `SHA256SUMS.txt` and the hashes (plus VirusTotal links) in the release notes. A push to `beta` builds Catlas Beta from the same code (`BETA` in `ultimap/version.py`) and replaces the one `catlas-beta` pre-release. Locally: `build_exe.bat` gives `dist\UltimateMap\UltimateMap.exe`. The installer installs per user, without administrator. The exe has no administrator manifest either: it asks for it itself when it starts (`start_as_admin`), so saying No still opens the app.

Something players will notice? Add it to the end of `ultimap/web/whatsnew.json` in every language: a title and a sentence. The first launch after an update shows what was added since the version before. Never remove or reorder items, because the app remembers how many you have seen. `"store": false` keeps an item out of the Microsoft Store version, for example one about hotkeys in the game.

`installer/store/pack.ps1` packs the same build for the Microsoft Store (`UltimateMap-Store.msix`, under *Artifacts* of each `main` run): [docs/STORE.md](docs/STORE.md).

## Code signing policy

Releases on GitHub are **not signed yet**. The plan is free signing through [SignPath Foundation](https://signpath.org/): [docs/SIGNING.md](docs/SIGNING.md).

- **What gets signed:** only files that GitHub Actions built from this repository's `main` branch, with the product name *Catlas* and the release's version in them.
- **Author, reviewer and approver:** [Bu9abi-dev](https://github.com/Bu9abi-dev). Every signing is approved by hand.
- **Privacy:** [PRIVACY.md](PRIVACY.md).

## Tests

```
pip install opencv-python numpy pytest
python -m pytest -q
```

## Prior art

- [cvAutoTrack](https://github.com/GengGode/cvAutoTrack) (MIT): C++ DLL doing minimap tracking, used by the Kongying Tavern map client.
- Yiome Travel Guide (Overwolf): position tracking with an Alt+C collect shortcut.

## Inspiration and prior art

Credit to the projects that showed this was possible and shaped the idea:

- [Teyvat GPS](https://teyvatgps.com) for the "map that follows you" experience.
- [cvAutoTrack](https://github.com/GengGode/cvAutoTrack) (MIT) and the Kongying Tavern map, for minimap-based position tracking.
- Yiome Travel Guide, for the in-game exploration companion idea.
- [HoYoLAB Interactive Map](https://act.hoyolab.com/ys/app/interactive-map/) by HoYoverse, the source of the map art, pins, hints and photos this app downloads.

Credit only: this project isn't affiliated with or endorsed by any of them.

## License

[MIT](LICENSE) for this project's code. The map art, pins, icons, hints and photos the app downloads belong to HoYoverse and aren't covered by it. Leaflet, in `ultimap/web/vendor`, has [its own license](ultimap/web/vendor/LEAFLET_LICENSE).
