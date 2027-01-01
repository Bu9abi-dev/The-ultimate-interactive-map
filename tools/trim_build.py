"""Deletes what the app never loads from the build PyInstaller made: python tools/trim_build.py [dist/UltimateMap]

PyInstaller follows Qt WebEngine to Qt Quick, and from there packs every QML plugin with the libraries behind them. With
the browser debugger's pages and Chromium's texts in 53 languages, that was a third of the download. The build starts
the packed app afterwards (--selftest), so a file that turns out to be needed fails the build, not somebody's install."""
import shutil
import sys
from pathlib import Path

root = next(Path(sys.argv[1] if len(sys.argv) > 1 else "dist/UltimateMap").glob("*/PySide6")).parent  # _internal, or catlas-<version>
qt = root / "PySide6"
# Qt libraries that the app's modules, the web engine's helper process and the plugins left in place load
KEEP = {f"Qt6{n}.dll" for n in "Core Gui Network OpenGL Positioning PrintSupport Qml QmlMeta QmlModels QmlWorkerScript Quick "
                               "QuickWidgets Svg VirtualKeyboard WebChannel WebEngineCore WebEngineWidgets Widgets".split()}
drop = [p for p in qt.glob("Qt6*.dll") if p.name not in KEEP]
drop += [qt / n for n in ("QtOpenGL.pyd", "QtPositioning.pyd", "QtQml.pyd", "QtQuick.pyd", "QtQuickWidgets.pyd",  # never imported
                          "pyside6qml.abi3.dll", "qml", "plugins/qmltooling", "plugins/imageformats/qpdf.dll",
                          "opengl32sw.dll")]  # software OpenGL: Qt draws with Direct3D, which has its own fallback
drop += [p for p in (qt / "resources").iterdir() if "devtools" in p.name or ".debug." in p.name]
drop += qt.glob("translations/*.qm")  # Qt's own texts: the app has its own
drop += [p for p in qt.glob("translations/qtwebengine_locales/*.pak") if p.stem not in ("en-US", "ar", "de", "ru")]  # others fall back to English

before = sum(p.stat().st_size for p in root.rglob("*") if p.is_file())
for p in drop:
    shutil.rmtree(p) if p.is_dir() else p.unlink(missing_ok=True)
after = sum(p.stat().st_size for p in root.rglob("*") if p.is_file())
print(f"trimmed {before / 1e6:.0f} MB to {after / 1e6:.0f} MB")
assert (qt / "Qt6WebEngineCore.dll").exists() and after < 0.75 * before, "the build's layout changed: check tools/trim_build.py"
