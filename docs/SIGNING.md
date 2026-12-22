# Code signing: SignPath Foundation

This is the second step. The Microsoft Store version ([STORE.md](STORE.md)) comes first: it never shows the warning and
works while the repo is private. SignPath is for the installer on GitHub Releases, once the repo is public.

Releases are unsigned today, so Windows SmartScreen shows "Windows protected your PC" and some antivirus tools are
more suspicious of the exe. Until that changes, every release publishes SHA256 checksums (`SHA256SUMS.txt` and the
release notes) so people can check what they downloaded.

This note looks at the free option for open-source projects: [SignPath Foundation](https://signpath.org/).

## What it is

- Free code-signing certificates for open-source projects; the private key lives on SignPath's hardware security
  module, and you sign through SignPath.io from CI ([signpath.org](https://signpath.org/)).
- The certificate is issued to **"SignPath Foundation"**, which then shows as the publisher, not you
  ([terms](https://signpath.org/terms)). No personal identification needed.
- Signing is requested from the build pipeline; SignPath has connectors for GitHub Actions and checks where the
  build came from (repo, branch, build config) before signing
  ([SignPath for open source](https://signpath.io/solutions/open-source-community)).
- Apply at [signpath.org/apply](https://signpath.org/apply). Approval is manual.

## Their conditions ([terms](https://signpath.org/terms)) and where we stand

| Condition | Status here |
|---|---|
| OSI-approved open-source license for all of the project's code, no commercial dual licensing | OK: MIT ([LICENSE](../LICENSE)). Bundled third-party parts must be compatible (PySide6 is LGPL, Leaflet BSD-2, OpenCV Apache-2.0, pynput LGPL). |
| Public source repo owned and maintained by the team that signs | To do: actively maintained, but the repo is private for now. |
| Binaries built automatically from the repo's own source, verifiable (CI configs count as source) | OK: `.github/workflows/build.yml` builds the exe, zip and installer on GitHub Actions. Signing would be one more step there (SignPath's GitHub action, with a SignPath API token as a repo secret). |
| Product name and version set in the binaries' metadata | To do: PyInstaller `--version-file` for the exe; Inno Setup already sets `AppVersion`. |
| No malware / potentially unwanted programs; no hacking tools (finding/exploiting vulnerabilities or getting around security measures) | Should be OK: the app only reads the screen, never touches game memory, injects or sends input (see README, *What this app touches*). The overlay-for-a-game angle is worth explaining plainly in the application. |
| Privacy: anything that sends user data elsewhere must say so | OK: it sends nothing about you; it only downloads HoYoLAB's public map data. A short privacy statement is still required (next row). |
| Home/download page says "Code signing policy", names the team roles (authors, reviewers, approvers), the SignPath attribution line and a privacy statement | To do: add a "Code signing policy" section to the README and release notes once accepted. |
| Every team member uses MFA on GitHub and SignPath; each signing request approved by a team member | To do: turn on GitHub 2FA (probably already on) and name an approver. |
| Software that changes system settings must warn; installers must have an uninstaller | OK: per-user install, Inno Setup adds an uninstaller; the app changes no system settings. |
| Already released in the form to be signed, with its function described on the download page | OK: GitHub Releases + README. |

## Will it make SmartScreen go quiet?

Not straight away. SmartScreen builds reputation per certificate/file from downloads over time; since 2024 even EV
certificates no longer get instant reputation ([Microsoft: SmartScreen reputation](https://learn.microsoft.com/windows/apps/package-and-deploy/smartscreen-reputation),
[DigiCert note](https://knowledge.digicert.com/alerts/ev-signed-application-showing-microsoft-defender-smartscreen-warnings)).
A shared, well-known publisher like SignPath Foundation helps, and a signature proves the exe wasn't changed after
our CI built it, which is the bigger win for trust.

## Next steps (owner)

1. Make the repo public.
2. Add a "Code signing policy" section (roles, attribution, privacy statement) to the README.
3. Apply at <https://signpath.org/apply>.
4. Once accepted: add the SignPath action to `build.yml` to sign `UltimateMap.exe` before packaging and
   `UltimateMap-Setup.exe` after Inno Setup, with the API token as a repository secret; checksums are computed after
   signing, so they stay correct.
