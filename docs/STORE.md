# Publishing in the Microsoft Store

The way to get rid of *Windows protected your PC*. Microsoft signs Store apps itself, for free, and
[never shows that warning for them](https://learn.microsoft.com/windows/apps/package-and-deploy/smartscreen-reputation).
The installer on GitHub Releases is a separate matter: [SIGNING.md](SIGNING.md) is the plan for that one.

Every push to `main` builds `UltimateMap-Store.msix` (*Actions* > the run > *Artifacts* > **UltimateMap-Store**, kept 14
days). It is the same app as the installer. `installer/store/pack.ps1` makes it.

To get it from the beta's code without making a release: point another branch at `beta` and start *Build Windows app* on it
by hand (*Actions* > *Run workflow*). A branch with any name but `beta` builds Catlas itself: the installer and the zip are
in the artifact **UltimateMap**, the package in **UltimateMap-Store**.

## Why an MSIX and not an MSI

The Store takes both, but as different kinds of product, and [an MSI or EXE](https://learn.microsoft.com/windows/apps/publish/publish-your-app/msi/app-package-requirements)
needs what the MSIX doesn't:

- **A paid certificate.** Microsoft signs an MSIX for free. It doesn't sign an MSI: the installer and every program file in
  it need [a certificate of our own](https://learn.microsoft.com/windows/apps/package-and-deploy/code-signing-options), about
  150 to 300 dollars a year. Microsoft's cheaper signing service takes individuals from the USA and Canada only.
- **A new product.** The type is chosen once, so the listing, its link and its reviews would start again, and people who have
  the Store version now wouldn't be moved over.
- **Our own updates.** The Store only links to a file we host. Its address needs the version in it, and the file may never
  change.

## First time

1. **Account.** Start at <https://storedeveloper.microsoft.com> (only this entrance is free) and choose *Individual*. It
   asks for a Microsoft account, a government ID and a selfie. Publisher name: `Bu9'dabi Dev`, which customers see.
   If a form asks for a phone number or address "shown to customers", an individual account shouldn't need one; don't
   enter your home address before checking with Store support.
2. **Name.** In [Partner Center](https://partner.microsoft.com/dashboard): *Apps and games* > *New product* > *MSIX or PWA
   app*, *Check availability*, *Reserve product name*. Reserved on 23 December 2026: `Catlas Interactive Map`, because
   another app already has `Catlas`. The app itself stays Catlas; the package and the listing use the reserved name.
   No "Genshin" in the name: it's a trademark, and the Store wants a name that can't be taken for the game.
3. **Identity.** `installer/store/AppxManifest.xml` has the values from *Product identity* in Partner Center:
   *Package/Identity/Name*, *Package/Identity/Publisher* (`CN=...`) and *PublisherDisplayName*, and the reserved name as
   `DisplayName` (twice). They aren't secret. Partner Center refuses a package with any other identity.
4. **Privacy policy.** The Store wants a public link:
   `https://github.com/Bu9abi-dev/The-ultimate-interactive-map/blob/main/PRIVACY.md`
5. **Submission.** Upload the package. Price: free. Category: *Utilities & tools*. Website:
   `https://github.com/Bu9abi-dev/The-ultimate-interactive-map`. Support contact: the same address with `/issues` at the
   end, not your own email address, because customers see it. Answer the age rating questions as asked. Add a Store
   listing for English, Arabic, German and Russian with the texts below: the app is in all four, and policy 10.7 wants a
   description in each. *App tile icon*, 300 x 300: `installer/store/listing-logo.png`. Screenshots: at least one PNG of
   the app's own window in each listing, 1366 x 768 or larger (Microsoft suggests four); no photos with a player's UID
   or the game's logo in them. Where it asks about purchases, say the app uses a secure third-party purchase API: that's
   the *Support* button, which opens Ko-fi. Policy 10.8.2 allows voluntary tips that way as long as they unlock nothing, so
   never give anything in return for one.
6. Submit. Certification takes up to three business days.

## Later versions

Live since 29 December 2026: <https://apps.microsoft.com/detail/9NC3BT4N55H5>. Main releases don't get there by themselves.

1. Get the package: `UltimateMap-Store.msix` of the newest `main` run, or of a build started by hand (above). The download link
   works only when signed in to GitHub. The Store takes only a higher version than the last one.
2. In Partner Center, next to *Product release*: *Start update*. The new submission starts as a copy of the last one.
3. *Packages*: add the new file once, remove the old version, *Save*. The `runFullTrust` warning is normal: the reason under
   *Submission options* is kept.
4. *Store listings*, each language: *What's new in this version*, new screenshots when the app looks different, and a
   description that still says what it does.
5. New buttons that open a page, or anything new it reads or sends: *Additional Testing Information* and
   [PRIVACY.md](../PRIVACY.md).
6. *Submit for certification*. Once it passes, Windows updates people by itself.

## Texts

Copy each block as it is. No other product's name is allowed in the search terms, and seven is the limit.

**English: description**

```text
Needs Genshin Impact for Windows, which is not included.

A map that follows you while you explore. Catlas Interactive Map looks at the minimap on your screen, works out where you are and shows the chests, oculi and puzzles around you. Tick them off as you go and see what's left in each region.

- Follows you above and below ground, on a second screen or beside the game
- Shows what you're next to, with a photo and a hint
- Guided routes: where to teleport, then which way to walk, until a region is done
- Farming routes for materials, ores, flowers and enemies
- Filter by character to see only what they need
- No second screen? Open the map on your phone over your home Wi-Fi
- Draws nothing over the game unless you switch that on
- Brings in what you already marked as found on the HoYoLAB map
- Your progress stays on your PC, with an optional backup folder
- English, Arabic, German and Russian, light and dark

Every action has a button in the app. Keyboard shortcuts work during the game only if you start the app as administrator: right-click it in the Start menu.

It looks at the screen and doesn't touch the game: it never reads or changes the game's memory and never sends key presses or clicks to it.

This is an unofficial fan-made tool. It is not made, endorsed or supported by HoYoverse. Map art, pins, hints and photos belong to HoYoverse and are downloaded from the public HoYoLAB map. Third-party tools are used at your own risk under the game's terms.
```

**English: search terms:** interactive map, minimap, exploration, collectibles, route planner, map companion, second screen

**Arabic: description**

```text
يحتاج إلى لعبة Genshin Impact على Windows، وهي غير مضمّنة.

خريطة تتبعك أثناء الاستكشاف. ينظر Catlas Interactive Map إلى الخريطة المصغّرة على شاشتك، فيعرف مكانك ويعرض الصناديق و Oculi والألغاز من حولك. حدّد ما جمعته أولًا بأول، وشاهد ما تبقّى في كل منطقة.

- يتتبعك فوق الأرض وتحتها، على شاشة ثانية أو بجانب اللعبة
- يعرض ما أنت بجانبه مع صورة وتلميح
- مسارات موجَّهة: إلى أين تنتقل، ثم في أي اتجاه تمشي، حتى تنهي المنطقة
- مسارات لتجميع المواد والخامات والأزهار والأعداء
- تصفية حسب الشخصية لترى ما تحتاجه فقط
- ليست لديك شاشة ثانية؟ افتح الخريطة على هاتفك عبر شبكة Wi-Fi المنزلية
- لا يرسم شيئًا فوق اللعبة إلا إذا شغّلت ذلك بنفسك
- ينقل ما علّمته كمُكتشَف على خريطة HoYoLAB
- يبقى تقدّمك على حاسوبك، مع مجلد نسخ احتياطي اختياري
- بالعربية والإنجليزية والألمانية والروسية، وبمظهر فاتح أو داكن

التطبيق وشرح العلامات بالعربية، أما أسماء المهام والأعداء والأماكن فتبقى بالإنجليزية كما في اللعبة.

لكل إجراء زر في التطبيق. ولا تعمل اختصارات لوحة المفاتيح أثناء اللعب إلا إذا شغّلت التطبيق كمسؤول: انقر عليه في قائمة «ابدأ» بزر الفأرة الأيمن.

ينظر إلى الشاشة ولا يمسّ اللعبة: لا يقرأ ذاكرتها ولا يغيّرها أبدًا، ولا يرسل إليها ضغطات مفاتيح أو نقرات.

هذه أداة غير رسمية من صنع أحد المعجبين، لم تصنعها HoYoverse ولم تعتمدها ولا تدعمها. رسوم الخريطة والعلامات والتلميحات والصور ملك لـ HoYoverse، وتُنزَّل من خريطة HoYoLAB العامة. استخدام أدوات الطرف الثالث على مسؤوليتك وفق شروط اللعبة.
```

**Arabic: search terms:** خريطة تفاعلية، خريطة مصغّرة، استكشاف، صناديق، تخطيط المسارات، رفيق الخريطة، شاشة ثانية

**German: description**

```text
Benötigt Genshin Impact für Windows, das nicht enthalten ist.

Eine Karte, die dir beim Erkunden folgt. Catlas Interactive Map schaut auf die Minikarte auf deinem Bildschirm, erkennt, wo du bist, und zeigt die Truhen, Oculi und Rätsel um dich herum. Hake sie unterwegs ab und sieh, was in jeder Region noch fehlt.

- Folgt dir über und unter der Erde, auf einem zweiten Bildschirm oder neben dem Spiel
- Zeigt, was direkt neben dir ist, mit Foto und Hinweis
- Geführte Routen: wohin du dich teleportierst und dann, wohin du läufst, bis eine Region fertig ist
- Farm-Routen für Materialien, Erze, Blumen und Gegner
- Nach Figur filtern und nur sehen, was sie braucht
- Kein zweiter Bildschirm? Öffne die Karte über dein WLAN auf dem Handy
- Zeichnet nichts über das Spiel, solange du es nicht einschaltest
- Übernimmt, was du auf der HoYoLAB-Karte schon als gefunden markiert hast
- Dein Fortschritt bleibt auf deinem PC, auf Wunsch mit Sicherungsordner
- Deutsch, Englisch, Arabisch und Russisch, hell und dunkel

Für jede Aktion gibt es eine Schaltfläche in der App. Tastenkürzel funktionieren im Spiel nur, wenn du die App als Administrator startest: Rechtsklick im Startmenü.

Sie schaut auf den Bildschirm und greift nicht ins Spiel ein: Sie liest oder ändert nie den Speicher des Spiels und sendet ihm keine Tastendrücke oder Klicks.

Dies ist ein inoffizielles Fan-Tool. Es ist nicht von HoYoverse erstellt, unterstützt oder empfohlen. Kartenbilder, Pins, Hinweise und Fotos gehören HoYoverse und werden von der öffentlichen HoYoLAB-Karte geladen. Drittanbieter-Tools nutzt du auf eigene Gefahr und nach den Bedingungen des Spiels.
```

**German: search terms:** interaktive Karte, Minikarte, Erkundung, Sammelobjekte, Routenplaner, Kartenbegleiter, zweiter Bildschirm

**Russian: description**

```text
Нужна игра Genshin Impact для Windows, она не входит в комплект.

Карта, которая следует за вами, пока вы исследуете мир. Catlas Interactive Map смотрит на мини-карту на вашем экране, понимает, где вы, и показывает сундуки, окулы и загадки вокруг. Отмечайте найденное по пути и смотрите, что осталось в каждом регионе.

- Следует за вами на поверхности и под землёй, на втором экране или рядом с игрой
- Показывает, что рядом с вами, с фото и подсказкой
- Маршруты с подсказками: куда телепортироваться, а потом куда идти, пока регион не закончен
- Маршруты для фарма материалов, руды, цветов и врагов
- Фильтр по персонажу: видно только то, что ему нужно
- Нет второго экрана? Откройте карту на телефоне через домашний Wi-Fi
- Ничего не рисует поверх игры, пока вы сами это не включите
- Переносит то, что вы уже отметили найденным на карте HoYoLAB
- Ваш прогресс остаётся на вашем ПК, по желанию с папкой для резервной копии
- Русский, английский, немецкий и арабский, светлое и тёмное оформление

Для каждого действия в приложении есть кнопка. Горячие клавиши работают во время игры, только если запустить приложение от имени администратора: нажмите на него правой кнопкой мыши в меню «Пуск».

Приложение смотрит на экран и не трогает игру: оно никогда не читает и не меняет её память и не отправляет ей нажатия клавиш и щелчки.

Это неофициальная программа, сделанная фанатом. HoYoverse её не создавала, не одобряла и не поддерживает. Изображения карты, метки, подсказки и фото принадлежат HoYoverse и загружаются с открытой карты HoYoLAB. Сторонними программами вы пользуетесь на свой риск и по условиям игры.
```

**Russian: search terms:** интерактивная карта, мини-карта, исследование, сундуки, маршруты, карта-компаньон, второй экран

The next two are for Microsoft only, in English.

**Why it needs `runFullTrust`**

> This is a desktop (Win32) app written in Python with Qt, packaged as MSIX. It finds the game's window, reads that
> window's picture with Windows Graphics Capture, and shows a map in its own window. It needs full trust because it is a
> desktop app. It listens for its own keyboard shortcuts only while the app or the game is the active window. It
> installs no driver or service, does not elevate itself, and does not read or change other processes.

**Notes for certification**

> No account is needed. The first start downloads the map from HoYoLAB, which takes a few minutes. Without the game
> installed you can still open the map, search and filter, tick pins off and plan routes. Position tracking needs Genshin
> Impact running in a window or borderless.
>
> "Map on phone" is off until you turn it on. It then serves the map to devices on the same home
> network that have its private link, on port 47830, so Windows Firewall may ask for permission. With "I play on my phone"
> it works the other way round: once the player agrees on the phone, this PC opens the map that Catlas for Android serves there.
>
> Started the normal way, the app gets no key presses while the game, which runs as administrator, is the active window.
> The player can start it as administrator from the Start menu if they want its keyboard shortcuts there.
>
> "Support" opens the developer's Ko-fi page in the browser for a voluntary tip. Ko-fi and its payment
> provider handle the payment. It gives nothing in return: no features, no digital goods.
>
> "Feedback" opens a Google form in the browser, with the app's version and the Windows version filled in. The app itself
> sends nothing.

## How it differs from the installer version

`from_store()` in `ultimap/app.py` tells them apart. The Store build:

- doesn't check GitHub for updates, and hides the *Check for updates* button, that part of *About & safety* and the SmartScreen part;
- doesn't start as administrator and can't restart as one: that needs the `allowElevation` capability, which Microsoft
  [approves in advance and rarely](https://learn.microsoft.com/windows/apps/package-and-deploy/app-capability-declarations).
  So, started the normal way, its hotkeys don't work while the game has focus (Genshin runs as administrator).
  `RegisterHotKey` is no way around it: tested on Windows Server 2025, a normal app gets neither that nor keyboard hook
  events while an elevated window has focus. The player can start it as administrator, though: right-click Catlas in the
  Start menu, *Run as administrator*. Tested on 1 January 2027 with 0.1.273 on the same Windows: started normally it got
  0 of 3 presses of F6 while an elevated window had focus, started as administrator 3 of 3, with the same claims. The app
  explains the steps, and has a button for each hotkey;
- keeps its files in a private copy of AppData, which Windows deletes when the app is uninstalled, so a backup folder
  matters more here. After the installer version, it goes on using that version's claims, where they are.

Tested on 23 December 2026 with version 0.1.170, on 30 December with 0.1.273, new and as an update of 0.1.174, and on
1 January 2027 with 2.44, new and as an update of 0.1.273, on
GitHub's Windows Server 2025 machine: installs, starts, downloads the map, finds old claims, captures a window without
the yellow frame, serves the phone map and closes completely. Uninstalling leaves nothing but the installer version's
claims. Microsoft's Windows App Certification Kit passes every required test, with one warning (no DPI entry in the
exe's manifest; Qt sets that when it starts) and one optional failure ("Blocked executables": Python and Qt can start
other programs, which only matters for Windows in S mode).

## What could still stop it

- **HoYoverse's art.** The Store requires content you made, licensed or may otherwise use (policy 11.2). The package
  itself has no HoYoverse art, but the app shows it and so do screenshots. A reviewer can refuse it, or HoYoverse can ask
  for removal. Another fan tool for the game, [Snap Hutao](https://apps.microsoft.com/detail/9ph4nxj2jn52), has a Store
  page, which is a good sign but no promise.
- **`runFullTrust`** is checked by a person. Ordinary for desktop apps, but still a review.
