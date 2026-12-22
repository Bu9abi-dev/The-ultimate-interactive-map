# Publishing in the Microsoft Store

The way to get rid of *Windows protected your PC*. Microsoft signs Store apps itself, for free, and
[never shows that warning for them](https://learn.microsoft.com/windows/apps/package-and-deploy/smartscreen-reputation).
The installer on GitHub Releases is a separate matter: [SIGNING.md](SIGNING.md) is the plan for that one.

Every push to `main` builds `UltimateMap-Store.msix` (*Actions* > the run > *Artifacts* > **UltimateMap-Store**, kept 14
days). It is the same app as the installer. `installer/store/pack.ps1` makes it.

## First time

1. **Account.** Start at <https://storedeveloper.microsoft.com> (only this entrance is free) and choose *Individual*. It
   asks for a Microsoft account, a government ID and a selfie. Pick the publisher name `Bu9abi-dev`: customers see it.
   If a form asks for a phone number or address "shown to customers", an individual account shouldn't need one; don't
   enter your home address before checking with Store support.
2. **Name.** In [Partner Center](https://partner.microsoft.com/dashboard): *Apps and games* > *New product* > *MSIX or PWA
   app*, *Check availability* for `Ultimate Map`, *Reserve product name*. If it's taken, try `Ultimate Map Companion`.
   No "Genshin" in the name: it's a trademark, and the Store wants a name that can't be taken for the game.
3. **Identity.** Open *Product identity* and copy *Package/Identity/Name*, *Package/Identity/Publisher* (`CN=...`) and
   *PublisherDisplayName* into `installer/store/AppxManifest.xml`; if the name changed, `DisplayName` (twice) too. They
   aren't secret. Merge, and take the package from that run: Partner Center refuses one with any other identity.
4. **Privacy policy.** The Store wants a public link:
   `https://github.com/Bu9abi-dev/The-ultimate-interactive-map/blob/main/PRIVACY.md`
5. **Submission.** Upload the package and fill in the texts below. Price: free. Category: *Utilities & tools*. Answer the
   age rating questions as asked. At least one PNG screenshot of the app's own window, 1366 x 768 or
   larger (Microsoft suggests four). *App tile icon*, 300 x 300: `installer/store/listing-logo.png`. Where it asks about
   purchases, say the app uses a secure third-party purchase API: that's the *Support the app* link to Ko-fi. Policy
   10.8.2 allows voluntary tips that way as long as they unlock nothing, so never give anything in return for one.
6. Submit. Certification takes up to three business days.

## Later versions

New submission, upload the `UltimateMap-Store.msix` of the newest `main` run, submit. Windows updates people by itself.

## Texts

**Description**

> Needs Genshin Impact for Windows, which is not included.
>
> A map that follows you while you explore. Ultimate Map looks at the minimap on your screen, works out where you are and
> shows the chests, oculi and puzzles around you. Tick them off as you go and see what's left in each region.
>
> - Follows your position on the full map, on a second screen or beside the game
> - Lists the closest things you haven't found yet, with a photo and a hint
> - Plans a walk through everything left in a region
> - Farming routes for materials, filtered by character
> - No second screen? Open the map on your phone over your home Wi-Fi
> - Your progress stays on your PC, with an optional backup folder
> - English, Arabic and German
>
> Every action has a button in the app. Keyboard shortcuts don't reach it while the game is the active window.
>
> It looks at the screen and doesn't touch the game: it never reads or changes the game's memory and never sends key
> presses or clicks to it.
>
> This is an unofficial fan-made tool. It is not made, endorsed or supported by HoYoverse. Map art, pins, hints and photos
> belong to HoYoverse and are downloaded from the public HoYoLAB map. Third-party tools are used at your own risk under
> the game's terms.

**Search terms** (no other product's name allowed): interactive map, minimap, exploration, collectibles, route planner,
map companion, second screen

**Why it needs `runFullTrust`**

> This is a desktop (Win32) app written in Python with Qt, packaged as MSIX. It finds the game's window, reads that
> window's picture with Windows Graphics Capture, and shows a map in its own window. It needs full trust because it is a
> desktop app. It installs no driver or service, does not elevate, and does not read or change other processes.

**Notes for certification**

> No account is needed. The first start downloads the map from HoYoLAB, which takes a few minutes. Without the game
> installed you can still open the map, search and filter, tick pins off and plan routes. Position tracking needs Genshin
> Impact running in a window or borderless.
>
> "Support the app" opens the developer's Ko-fi page in the browser for a voluntary tip. Ko-fi and its payment
> provider handle the payment. It gives nothing in return: no features, no digital goods.

## How it differs from the installer version

`from_store()` in `ultimap/app.py` tells them apart. The Store build:

- doesn't check GitHub for updates, and hides the *Check for updates* button, that part of *About & safety* and the SmartScreen part;
- can't restart as administrator: that needs the `allowElevation` capability, which Microsoft
  [approves in advance and rarely](https://learn.microsoft.com/windows/apps/package-and-deploy/app-capability-declarations).
  So its hotkeys don't work while the game has focus (Genshin runs as administrator); the panel says so and has a button
  for each. `RegisterHotKey` is no way around it: tested on Windows Server 2025, a normal app gets neither that nor
  keyboard hook events while an elevated window has focus. People who want hotkeys in game need the installer version;
- keeps its files in a private copy of AppData, which Windows deletes when the app is uninstalled, so a backup folder
  matters more here. After the installer version, it goes on using that version's claims, where they are.

Tested on 22 December 2026 on GitHub's Windows Server 2025 machine: installs, starts, downloads the map, finds old claims
and captures a window without the yellow frame. Microsoft's Windows App Certification Kit passes every required test,
with one warning (no DPI entry in the exe's manifest; Qt sets that when it starts) and one optional failure ("Blocked
executables": Python and Qt can start other programs, which only matters for Windows in S mode).

## What could still stop it

- **HoYoverse's art.** The Store requires content you made, licensed or may otherwise use (policy 11.2). The package
  itself has no HoYoverse art, but the app shows it and so do screenshots. A reviewer can refuse it, or HoYoverse can ask
  for removal. Another fan tool for the game, [Snap Hutao](https://apps.microsoft.com/detail/9ph4nxj2jn52), has a Store
  page, which is a good sign but no promise.
- **`runFullTrust`** is checked by a person. Ordinary for desktop apps, but still a review.
