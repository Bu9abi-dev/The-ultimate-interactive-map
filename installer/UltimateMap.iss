; Inno Setup script. CI passes /DAppVersion=x.y.z.
#ifndef AppVersion
  #define AppVersion "0.0.0"
#endif

[Setup]
AppId={{6B1E7C2A-5D3F-4F7B-9E2C-A1B2C3D4E5F6}
AppName=Catlas
AppVersion={#AppVersion}
AppPublisher=Bu9abi-dev
VersionInfoVersion={#AppVersion}
; Per-user install, no UAC prompt: {autopf} becomes %LOCALAPPDATA%\Programs and the shortcuts go in your own
; Start menu. "Install for all users" is still offered in a dialog (that one asks for administrator).
; An update keeps the folder the app is in (same AppId), also one from when it was called Ultimate Map.
DefaultDirName={autopf}\Catlas
DefaultGroupName=Catlas
; Not the Start menu folder of the old name: [InstallDelete] removes that one.
UsePreviousGroup=no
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

; More than one: the installer asks for the language first. Not on a silent update.
[Languages]
Name: "en"; MessagesFile: "compiler:Default.isl"
Name: "ar"; MessagesFile: "compiler:Languages\Arabic.isl"
Name: "de"; MessagesFile: "compiler:Languages\German.isl"

; The app opens in that language too (its own setting, see QSettings in app.py), unless one was picked in the app before.
; Not on a silent update: nobody was asked, and the installer's guess can differ from the app's.
[Registry]
Root: HKCU; Subkey: "Software\ultimap\ultimap"; ValueType: string; ValueName: "lang"; ValueData: "{language}"; Flags: createvalueifdoesntexist; Check: not WizardSilent

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; Flags: unchecked

[Files]
Source: "..\dist\UltimateMap\*"; DestDir: "{app}"; Flags: recursesubdirs ignoreversion

; An update goes over the old version: clear its libraries first, so files a newer build no longer has don't stay behind.
[InstallDelete]
Type: filesandordirs; Name: "{app}\_internal"
; The shortcuts from when the app was called Ultimate Map, or it would be in the Start menu twice.
Type: filesandordirs; Name: "{autoprograms}\Ultimate Map"
Type: files; Name: "{autodesktop}\Ultimate Map.lnk"

[Icons]
Name: "{group}\Catlas"; Filename: "{app}\UltimateMap.exe"
Name: "{group}\Uninstall Catlas"; Filename: "{uninstallexe}"
Name: "{autodesktop}\Catlas"; Filename: "{app}\UltimateMap.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\UltimateMap.exe"; Description: "{cm:LaunchProgram,Catlas}"; Flags: nowait postinstall skipifsilent shellexec
; "Update now" in the app runs this installer with /SILENT: open the new version, as the user (or administrator) who ran the old one.
Filename: "{app}\UltimateMap.exe"; Flags: nowait skipifnotsilent runasoriginaluser
