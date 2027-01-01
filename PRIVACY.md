# Privacy policy: Catlas

Last updated: 30 December 2026

Catlas, in the Microsoft Store *Catlas Interactive Map*, has no account, no sign-in, no ads and no analytics. The
developer (Bu9abi-dev on GitHub, Bu9'dabi Dev in the Microsoft Store) receives no data from it, only what you choose to
send with *Feedback*.

**What it reads.**

- *The game's picture.* While tracking is on, it looks at the picture of the game window, to find your position on the
  map. If Windows refuses to share that window, it copies the part of the screen where the game is, and then anything
  lying over the game is in the picture too. The pictures are used in memory and thrown away. They never leave your PC.
- *The names of your open windows*, to find the game and to list them when you pick a window. The log file notes the name
  of the window you track.
- *Key presses, for its hotkeys.* While the game or this app is the window in front, it sees every key you press. It acts
  on its own hotkeys and drops the rest at once: they are not saved, logged or sent. While another app is in front it
  doesn't listen; it checks that four times a second. You can switch hotkeys off in *Settings*, and then it never
  listens to the keyboard.
- *The clipboard*, only when you press *Import what I copied* in *Import from HoYoLAB* or *Import from the AppSample map*.
  It keeps the pin numbers, or the finished kinds of pins, that it finds there and nothing else. If you pick a saved file instead, it does the same with that file. You sign in to HoYoLAB
  in your own browser, never in the app.

**What it keeps on your PC.** The pins you marked, your settings, the downloaded map, and a log file for finding
problems. If you choose a backup folder, it copies your marked pins there, and your settings when it closes. If that folder belongs to a cloud service
such as OneDrive, that service's own privacy policy covers the copy.

**What it connects to.** It downloads the map, pins, hints and pictures from HoYoLAB and HoYoverse servers. It asks for
a pin's hint and photo when you open that pin or come near it in the game. The version from GitHub (not the one from the
Microsoft Store) also asks GitHub for the number of the newest version once per start, which you can switch off under
*About & safety*, and when you press *Check for updates*. When you press *Update now*, it downloads that version from
GitHub. Like any website, those servers see your IP address. Downloads carry the app's own name, Catlas; pictures that its
window loads directly carry the name of Qt WebEngine, the browser part built into the app. Neither adds anything about you.

**The phone map.** Off unless you turn it on. Your PC then shows the map, your position and your marked pins to devices
on your home network that have its private code. Nothing about it goes over the internet, and the game's picture is never
sent. If you play on your phone and scan the PC's code for that, the phone asks you first, then tells that PC the address
and code of its own map.

**The Android app (beta).** The same holds for it, with these differences. Tracking uses Android's screen capture:
Android asks you each time you start it, and shows its own sign while it runs. Android then gives the app the picture of
the whole main screen, including other apps and notifications that show on it. The app copies only the top left corner
out of it, where the game's minimap is, uses it in memory and throws it away. The rest is never copied, saved or sent.
It has no hotkeys, so it never listens to key presses, and it doesn't read the names of your other apps. The diagnostics
file holds that corner at most, never the whole screen: the corner as it last was with another app in front of Catlas,
which is the game's unless you had left the game. Look at the picture before you send the file. What it keeps is in the app's own storage on the device, which
Android deletes when you uninstall the app. The map for a second phone works as the phone map above, from the device
in the place of the PC: off unless you turn it on, and then for devices on the Wi-Fi the device is on, or on its own
hotspot, that have its private code.

**Tips.** *Support* only opens the developer's [Ko-fi](https://ko-fi.com/bu9abidev) page in your browser. If you
tip, Ko-fi and the payment service (such as PayPal) handle it under their own privacy policies, and they tell the
developer your name, your email address and any message you write. The app never sees any of it.

**Diagnostics.** Only when you press the button, it saves a zip file where you choose, with the log, technical details
and the last minimap picture, and the game picture if its box is ticked. In *Feedback* that box is ticked from the start,
because a picture helps most, and you can untick it; the game picture may show your UID. Your Windows user name is taken out of the folder
paths in it. It is not sent anywhere. You decide who gets it.

**Feedback.** *Feedback* opens a Google form in your browser, with the app's version and your Windows version (on Android:
your device's model and Android version) filled in; the app shows you them first. The developer gets it only when you
submit it: what you write, the files you attach, how to reach you if you fill that in, and the name, email address and
photo of your Google account, which Google asks you to sign in with because the form takes files. The answers and files are
in the developer's Google account, are not published, and are used only to fix and improve Catlas and to answer you. To
have yours deleted, say so in the form. Google's own privacy policy covers the form. Without a Google account you can open
a report on GitHub from the same window, with the same details filled in. Reports on GitHub are public, and GitHub's own
privacy policy covers them.

**Deleting your data.** Uninstalling the Microsoft Store version deletes what it saved on your PC. If you use or used
the version from GitHub, also delete the folders `%APPDATA%\UltimateMap` and `%LOCALAPPDATA%\UltimateMap`, and the
settings in the registry under `HKEY_CURRENT_USER\Software\ultimap`. Copies in your backup folder stay until you delete
them.

**Contact.** Use *Feedback* in the app, the support contact on the app's Microsoft Store page, or open an issue on
[GitHub](https://github.com/Bu9abi-dev/The-ultimate-interactive-map/issues).
