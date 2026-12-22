# Packs dist\UltimateMap (what PyInstaller built) into dist\UltimateMap-Store.msix, to upload in Partner Center.
# Unsigned on purpose: Microsoft signs it once it passes certification. Needs the Windows SDK. See docs\STORE.md.
param([Parameter(Mandatory)][string]$Version)  # a.b.c.0: the Store wants a first part above 0 and a last part of 0
$ErrorActionPreference = 'Stop'
$root = Resolve-Path "$PSScriptRoot\..\.."
$sdk = Get-ChildItem "${env:ProgramFiles(x86)}\Windows Kits\10\bin\10.*\x64\makeappx.exe" |
  Sort-Object { [version]$_.Directory.Parent.Name } | Select-Object -Last 1 -ExpandProperty DirectoryName
$stage = "$root\build\store"
Remove-Item $stage -Recurse -Force -ErrorAction Ignore
New-Item -ItemType Directory -Force $stage | Out-Null

(Get-Content "$PSScriptRoot\AppxManifest.xml" -Raw).Replace(' Version="1.0.0.0"', " Version=`"$Version`"") | Set-Content "$stage\AppxManifest.xml" -Encoding utf8
Copy-Item "$PSScriptRoot\Assets" $stage -Recurse
# The index that lets Windows pick the sharp 256 px icon for the taskbar. Made before the app is copied in, so it
# lists the icons only.
& "$sdk\makepri.exe" createconfig /cf "$root\build\priconfig.xml" /dq en-us /o | Out-Null
& "$sdk\makepri.exe" new /pr $stage /cf "$root\build\priconfig.xml" /mn "$stage\AppxManifest.xml" /of "$stage\resources.pri" /o | Out-Null
if ($LASTEXITCODE) { throw "makepri failed ($LASTEXITCODE)" }

Copy-Item "$root\dist\UltimateMap\*" $stage -Recurse
& "$sdk\makeappx.exe" pack /d $stage /p "$root\dist\UltimateMap-Store.msix" /o | Select-Object -Last 3
if ($LASTEXITCODE) { throw "makeappx failed ($LASTEXITCODE)" }
