# Signing the installer on GitHub: SignPath Foundation

The installer and zip on GitHub Releases are unsigned, so Windows SmartScreen shows "Windows protected your PC". The
Microsoft Store version ([STORE.md](STORE.md)) is the fix that works now. This note is about the direct download.

[SignPath Foundation](https://signpath.org/) signs open-source projects for free. The key stays with them, "SignPath
Foundation" shows as the publisher, and signing runs from GitHub Actions.

## When to apply

**Once the app has users.** Their [terms](https://signpath.org/terms) ask for "a certain verifiable reputation" for
programs. In September 2026 they [declined a new project](https://github.com/wslkit/skrog/pull/357) for lacking an
established user base and invited it to apply again later. This repo went public on 22 December 2026 with no stars and
no outside users, so an application now would most likely go the same way. There is no stated number to reach.

## Their conditions and where we stand

| Condition | Status |
|---|---|
| Open-source license for all of it, no proprietary parts | OK: MIT. PySide6 is LGPL, Leaflet BSD-2, OpenCV Apache-2.0, pynput LGPL. HoYoverse's map art isn't in the repo or the download; the app fetches it. Say so in the application. |
| Public repo, kept up by the people who sign | OK |
| Verifiable reputation | **Not yet**, see above |
| Built from source on GitHub's own machines | OK: `.github/workflows/build.yml` |
| Product name and version in every signed file | OK: `installer/version_info.txt`, `VersionInfoVersion` in the installer script |
| No malware, nothing that gets around security measures | OK: it reads the screen, and never touches the game's memory or sends input |
| Privacy policy; says what is sent where | OK: [PRIVACY.md](../PRIVACY.md) |
| "Code signing policy" on the home page: roles, privacy, their credit line | In the README. The credit line goes in once they accept |
| Two-factor login on GitHub and SignPath | Abdullah to check: <https://github.com/settings/security> |
| Already released, described on the download page, has an uninstaller | OK |

## Will it silence SmartScreen?

Not at once. A signature gives Windows a publisher to
[build trust in](https://learn.microsoft.com/windows/apps/package-and-deploy/smartscreen-reputation) across versions,
where unsigned files start from zero each time. No certificate skips that any more, paid ones included.

## Steps

1. Apply at <https://signpath.org/apply> (repository, license, download page, description).
2. Once accepted, README: "Free code signing provided by [SignPath.io](https://about.signpath.io/), certificate by
   [SignPath Foundation](https://signpath.org/)".
3. `build.yml`: sign twice with
   [`signpath/github-action-submit-signing-request@v3`](https://docs.signpath.io/trusted-build-systems/github):
   `UltimateMap.exe` before *Zip* and *Installer*, then `UltimateMap-Setup.exe` before *Checksums*. Each needs an
   `upload-artifact` step before it (SignPath fetches the file from there) and the repository secret
   `SIGNPATH_API_TOKEN`.
