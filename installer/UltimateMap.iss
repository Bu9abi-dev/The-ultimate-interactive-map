; Inno Setup script. CI passes /DAppVersion=x.y.z, and /DBeta for Catlas Beta: an app of its own next to Catlas.
#ifndef AppVersion
  #define AppVersion "0.0.0"
#endif
#ifdef Beta
  #define Name "Catlas Beta"
  #define Id "{{C4D1A9E0-83B7-4B52-A6F4-2E7D90B5C318}"
  #define Settings "Software\ultimap\beta"
  #define Output "Catlas-Beta-Setup"
#else
  #define Name "Catlas"
  #define Id "{{6B1E7C2A-5D3F-4F7B-9E2C-A1B2C3D4E5F6}"
  #define Settings "Software\ultimap\ultimap"
  #define Output "UltimateMap-Setup"
#endif

[Setup]
AppId={#Id}
AppName={#Name}
AppVersion={#AppVersion}
AppPublisher=Bu9abi-dev
VersionInfoVersion={#AppVersion}
; Per-user install, no UAC prompt: {autopf} becomes %LOCALAPPDATA%\Programs and the shortcuts go in your own
; Start menu. "Install for all users" is still offered in a dialog (that one asks for administrator).
; An update keeps the folder the app is in (same AppId), also one from when it was called Ultimate Map.
DefaultDirName={autopf}\{#Name}
DefaultGroupName={#Name}
; Not the Start menu folder of the old name: [InstallDelete] removes that one.
UsePreviousGroup=no
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
Uninstallable=not Portable
OutputDir=..\out
OutputBaseFilename={#Output}
Compression=lzma2
SolidCompression=yes
ArchitecturesInstallIn64BitMode=x64compatible
WizardStyle=modern
SetupIconFile=..\ultimap\web\icon.ico
WizardSmallImageFile=wizard-small.png
WizardImageFile=wizard-side.png
UninstallDisplayIcon={app}\UltimateMap.exe

; More than one: the installer asks for the language first. Not on a silent update.
; The beta's first page says that it's very experimental.
[Languages]
#ifdef Beta
Name: "en"; MessagesFile: "compiler:Default.isl"; InfoBeforeFile: "beta-en.txt"
Name: "ar"; MessagesFile: "compiler:Languages\Arabic.isl"; InfoBeforeFile: "beta-ar.txt"
Name: "de"; MessagesFile: "compiler:Languages\German.isl"; InfoBeforeFile: "beta-de.txt"
Name: "ru"; MessagesFile: "compiler:Languages\Russian.isl"; InfoBeforeFile: "beta-ru.txt"
#else
Name: "en"; MessagesFile: "compiler:Default.isl"
Name: "ar"; MessagesFile: "compiler:Languages\Arabic.isl"
Name: "de"; MessagesFile: "compiler:Languages\German.isl"
Name: "ru"; MessagesFile: "compiler:Languages\Russian.isl"
#endif

; The app opens in that language too (its own setting, see QSettings in app.py), unless one was picked in the app before.
; Not on a silent update: nobody was asked, and the installer's guess can differ from the app's.
[Registry]
Root: HKCU; Subkey: "{#Settings}"; ValueType: string; ValueName: "lang"; ValueData: "{language}"; Flags: createvalueifdoesntexist; Check: not WizardSilent

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; Flags: unchecked

; "Update now" in the app runs this installer hidden, over the copy that is running (setup_command in app.py). So the
; libraries of every version are in a folder of their own (build.yml), and the exe comes last, once those are in place.
[Files]
Source: "..\dist\UltimateMap\*"; DestDir: "{app}"; Excludes: "\UltimateMap.exe"; Flags: recursesubdirs ignoreversion
Source: "..\dist\UltimateMap\UltimateMap.exe"; DestDir: "{app}"; Flags: ignoreversion; BeforeInstall: MoveOldExe

[InstallDelete]
; The libraries of versions up to 0.1.191. For later ones see CurStepChanged.
Type: filesandordirs; Name: "{app}\_internal"; Check: not Portable
#ifndef Beta
; The shortcuts from when the app was called Ultimate Map, or it would be in the Start menu twice.
Type: filesandordirs; Name: "{autoprograms}\Ultimate Map"; Check: not Portable
Type: files; Name: "{autodesktop}\Ultimate Map.lnk"; Check: not Portable
#endif

[Icons]
Name: "{group}\{#Name}"; Filename: "{app}\UltimateMap.exe"; Check: not Portable
; For a PC where the window stays black and the app doesn't notice (draw_in_software in app.py).
Name: "{group}\{#Name} (black window fix)"; Filename: "{app}\UltimateMap.exe"; Parameters: "--software"; Check: not Portable
Name: "{group}\Uninstall {#Name}"; Filename: "{uninstallexe}"; Check: not Portable
Name: "{autodesktop}\{#Name}"; Filename: "{app}\UltimateMap.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\UltimateMap.exe"; Description: "{cm:LaunchProgram,{#Name}}"; Flags: nowait postinstall skipifsilent shellexec
; After "Update now": open the new version, as the user (or administrator) who ran the old one, which then closes.
Filename: "{app}\UltimateMap.exe"; Flags: nowait skipifnotsilent runasoriginaluser

[Code]
var
  Exe: String;

{ The app was unzipped, not installed: "Update now" gives it the new files and nothing else. }
function Portable: Boolean;
begin
  Result := ExpandConstant('{param:PORTABLE|0}') = '1';
end;

{ Older versions that the app couldn't delete itself (clean_up in app.py): in Program Files it has to run as administrator
  for that. Windows doesn't rename the folder of the one that is still running, so that one stays. }
procedure CurStepChanged(Step: TSetupStep);
var
  Dir: String;
  Found: TFindRec;
begin
  if Step <> ssInstall then
    exit;
  Dir := ExpandConstant('{app}\');
  if FindFirst(Dir + 'catlas-*', Found) then
  try
    repeat
      if FileExists(Dir + Found.Name + '\base_library.zip') and RenameFile(Dir + Found.Name, Dir + 'catlas-old') then
        DelTree(Dir + 'catlas-old', True, True, True);
    until not FindNext(Found);
  finally
    FindClose(Found);
  end;
end;

{ Windows can't overwrite an exe that is running, but it can rename it. The app deletes this one later. }
procedure MoveOldExe;
begin
  Exe := ExpandConstant('{app}\UltimateMap.exe');
  DeleteFile(Exe + '.old');
  RenameFile(Exe, Exe + '.old');
end;

{ The new exe didn't get there (disk full, blocked by an antivirus): put the old one back. }
procedure DeinitializeSetup;
begin
  if (Exe <> '') and not FileExists(Exe) then
    RenameFile(Exe + '.old', Exe);
end;
