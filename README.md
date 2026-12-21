# The Ultimate Interactive Map

A Genshin Impact map that follows you. The app watches the game's minimap, works out where you are on the world map, zooms in on you and follows you as you move, with nearby chests and oculi listed in the panel. In exploration mode, walking up to an unclaimed chest or oculus shows a small round badge with its icon next to your minimap (5 positions to choose from); press **F8** to claim it without alt-tabbing.

It only looks at the game's picture (like OBS does) and draws in its own separate, click-through windows. It never reads or writes game memory, injects into the game, or sends input to it. That is the same approach other screen-reading tools use. Using any third-party tool is still at your own risk under HoYoverse's terms.

### Features

- **Follows you**: the map zooms in on you and follows as you walk. Drag to look around, then press F6 or click *Follow me*.
- **Icons on the in-game minimap** (F10): chest and oculus icons drawn right on top of Genshin's minimap, plus small arrows on its rim pointing to the nearest things just off it.
- **Exploration badge** (F7): when you're next to something unclaimed, a small round icon appears near the minimap (5 positions). F8 claims it.
- **Undo** (F9): unclaim the last thing you claimed.
- **Nearby list**: the 4 closest unclaimed things. Click one to jump to it.
- **Filters**: show or hide chests, oculi and everything else, and hide what you've already claimed.
- **Progress**: claimed count and bar. **Back up / Restore** your claims to a file.
- **Profiles**: separate claims per account (e.g. one per Genshin UID), switched from the panel.
- **Backup folder**: pick a folder (a OneDrive folder is best) and every claim is copied there instantly. On a new or reinstalled PC, pick the same folder and your claims come back.
- **Where is it?**: the panel shows HoYoLAB's photo and hint for the nearest chest or oculus (optionally under the in-game badge too).
- **Facing arrow and route line**: your dot shows which way you face, with a dashed line to the nearest unclaimed thing.
- **All maps**: Teyvat, Enkanomiya, The Chasm: Underground Mines, Sea of Bygone Eras, Ancient Sacred Mountain, Temple of Space and Frost Moon. Pick one under *Map* in the panel; it downloads the first time. While tracking, the app switches by itself when your minimap matches another map you've downloaded.
- Overlays hide automatically when you alt-tab away from the game.
- **Languages**: English, Arabic (right-to-left) and German, picked at the top of the panel or in setup (defaults to your Windows language when it is one of these). Pin names and hints come from HoYoLAB in German too; after switching, *Update map* re-downloads the pins in it (Arabic uses HoYoLAB's English names). To add a language, copy `ultimap/web/i18n/en.json` to `<code>.json` and translate the values; `pytest` checks every key and `{placeholder}` is there.

## Status

Prototype. Tracking works on real game screenshots (8/8 found). Real map art and pins come from the HoYoLAB interactive map via `tools/import_hoyolab.py` (see *Map data*).

## Install (Windows)

1. Open [Releases](https://github.com/Bu9abi-dev/The-ultimate-interactive-map/releases/latest) and download **UltimateMap-Setup.exe** (or **UltimateMap-portable.zip** if you don't want to install).
2. Run it. Windows SmartScreen may say the app is unrecognised (it isn't code-signed): click *More info*, then *Run anyway*.
3. Start **Ultimate Map** from the Start menu. On first launch it downloads the HoYoLAB map by itself (a few minutes, with a progress bar), then indexes it once.

The map data goes to `%LOCALAPPDATA%\UltimateMap\data` (maps other than Teyvat in `data\maps\<id>`); your claims to `%APPDATA%\UltimateMap\claimed.json`. Uninstalling keeps both. *Update map* in the panel footer re-downloads the map.

## Run from source

```bat
py -3.11 -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
python tools\make_demo.py      :: fake map + markers + demo video, so you can try it now
python run.py
```

Click **Test with a screenshot or recording** and pick `data\demo.mp4` to watch tracking work without the game.

### With the game

1. Genshin settings: **Display Mode** = borderless (windowed fullscreen), **Other > Minimap Lock** = *Lock direction*.
2. Run the app as administrator (Genshin runs elevated; Windows blocks hotkeys from normal apps while the game has focus).
3. Pick the game window and press **Start tracking**. The *Minimap the app sees* box should show your minimap; if not, your UI layout differs (controller layout is not supported yet).

Capture uses Windows Graphics Capture, so it keeps working when the game is behind YouTube or a browser. It stops while the game is minimised.

### Hotkeys

| Key | Action |
|---|---|
| F8 | Claim the nearby marker shown in the popup |
| F7 | Toggle the exploration badge |
| F6 | Re-centre the map on you (dragging the map turns follow off) |
| F9 | Undo the last claim |
| F10 | Toggle icons on the in-game minimap |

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
- `tiles/` and `map_features.npz`: generated. Run `python tools/make_tiles.py data/map.png` after changing the map; the feature cache rebuilds itself.

## How tracking works

`ultimap/tracker.py`: crop the minimap (1080p rect `59,15,218,218`, scaled by window height), mask out the player arrow, then SIFT-match it:

- **Local**: against a window of the map around your last position. Used every frame.
- **Global**: against precomputed features of the whole map. Used for the first fix and after teleports.

RANSAC fits a similarity transform; the minimap centre mapped through it is your position.

## Build the .exe

GitHub Actions (`.github/workflows/build.yml`) builds the exe, the zip and the installer on every push to `main` and publishes them as a Release. Locally: `build_exe.bat` gives `dist\UltimateMap\UltimateMap.exe`.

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

