# The Ultimate Interactive Map

A Genshin Impact map that follows you. The app watches the game's minimap, works out where you are on the world map, and keeps the interactive map centred on you. In exploration mode, walking near an unclaimed chest or oculus pops up a small prompt over the game; press **F8** to claim it without alt-tabbing.

It only looks at the game's picture (like OBS does). It never reads or changes game memory.

## Status

Prototype. Tracking, map view, claims and hotkeys work end to end on demo data. Real map art and pins come from the HoYoLAB interactive map via `tools/import_hoyolab.py` (see *Map data*).

## Quick start (Windows)

```bat
py -3.11 -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
python tools\make_demo.py      :: fake map + markers + demo video, so you can try it now
python run.py
```

Click **Test with file…** and pick `data\demo.mp4` to watch tracking and the claim popup work without the game.

### With the game

1. Genshin settings: **Display Mode** = borderless (windowed fullscreen), **Other > Minimap Lock** = *Lock direction*.
2. Run the app as administrator (Genshin runs elevated; Windows blocks hotkeys from normal apps while the game has focus).
3. Pick the game window and press **Start tracking**. The *Minimap the app sees* box should show your minimap; if not, your UI layout differs (controller layout is not supported yet).

Capture uses Windows Graphics Capture, so it keeps working when the game is behind YouTube or a browser. It stops while the game is minimised.

### Hotkeys

| Key | Action |
|---|---|
| F8 | Claim the nearby marker shown in the popup |
| F7 | Toggle exploration mode |
| F6 | Re-centre the map on you (dragging the map turns follow off) |

## Map data

Get the real Teyvat map and pins from HoYoLAB (public data, no login needed; about 1,700 tiles, a few minutes):

```bat
python tools\import_hoyolab.py              :: chests (13) + oculi and other special items (4)
python tools\import_hoyolab.py --labels 13,4,1   :: also waypoints
```

This data belongs to HoYoverse. It stays in your `data/` folder; don't redistribute it.


`data/` holds everything game-specific and is not committed:

- `map.png`: the world map image. It must be the same art style as the minimap (the in-game map art), since tracking matches the two.
- `markers.json`: `[{"id": "...", "type": "Common Chest", "x": 1234.5, "y": 678.9, "note": "optional"}]`, with x/y in `map.png` pixels.
- `claimed.json`: ids you claimed. Kept separate so re-importing markers keeps your progress.
- `tiles/` and `map_features.npz`: generated. Run `python tools/make_tiles.py data/map.png` after changing the map; the feature cache rebuilds itself.

## How tracking works

`ultimap/tracker.py`: crop the minimap (1080p rect `59,15,218,218`, scaled by window height), mask out the player arrow, then SIFT-match it:

- **Local**: against a window of the map around your last position. Used every frame.
- **Global**: against precomputed features of the whole map. Used for the first fix and after teleports.

RANSAC fits a similarity transform; the minimap centre mapped through it is your position.

## Build the .exe

```bat
build_exe.bat
```

Output: `dist\UltimateMap\UltimateMap.exe`. Copy your `data` folder next to it.

## Tests

```
pip install opencv-python numpy pytest
python -m pytest -q
```

## Prior art

- [cvAutoTrack](https://github.com/GengGode/cvAutoTrack) (MIT): C++ DLL doing minimap tracking, used by the Kongying Tavern map client.
- Yiome Travel Guide (Overwolf): position tracking with an Alt+C collect shortcut.
