; Inno Setup script. CI passes /DAppVersion=x.y.z.
#ifndef AppVersion
  #define AppVersion "0.0.0"
#endif

[Setup]
AppId={{6B1E7C2A-5D3F-4F7B-9E2C-A1B2C3D4E5F6}
AppName=Ultimate Map
AppVersion={#AppVersion}
AppPublisher=Bu9abi-dev
VersionInfoVersion={#AppVersion}
; Per-user install, no UAC prompt: {autopf} becomes %LOCALAPPDATA%\Programs and the shortcuts go in your own
; Start menu. "Install for all users" is still offered in a dialog (that one asks for administrator).
DefaultDirName={autopf}\Ultimate Map
DefaultGroupName=Ultimate Map
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
OutputDir=..\out
OutputBaseFilename=UltimateMap-Setup
Compression=lzma2
SolidCompression=yes
ArchitecturesInstallIn64BitMode=x64compatible
WizardStyle=modern
SetupIconFile=..\ultimap\web\icon.ico
WizardSmallImageFile=wizard-small.png
WizardImageFile=wizard-side.png
UninstallDisplayIcon={app}\UltimateMap.exe

[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut"; Flags: unchecked

[Files]
Source: "..\dist\UltimateMap\*"; DestDir: "{app}"; Flags: recursesubdirs ignoreversion

; An update goes over the old version: clear its libraries first, so files a newer build no longer has don't stay behind.
[InstallDelete]
Type: filesandordirs; Name: "{app}\_internal"

[Icons]
Name: "{group}\Ultimate Map"; Filename: "{app}\UltimateMap.exe"
Name: "{group}\Uninstall Ultimate Map"; Filename: "{uninstallexe}"
Name: "{autodesktop}\Ultimate Map"; Filename: "{app}\UltimateMap.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\UltimateMap.exe"; Description: "Launch Ultimate Map"; Flags: nowait postinstall skipifsilent shellexec
; "Update now" in the app runs this installer with /SILENT: open the new version, as the user (or administrator) who ran the old one.
Filename: "{app}\UltimateMap.exe"; Flags: nowait skipifnotsilent runasoriginaluser
