; The Windows installer, made by package.py with Inno Setup.
; It installs for one user and needs no administrator. Everything the user made stays when the app is removed:
; the file installed.txt tells the app to keep that apart, in %LOCALAPPDATA%, instead of in its own folder.

#define Name "Concours"
#define Earlier "Car wallpaper picker"
#define Shortcut "Concours - car wallpapers"
#define Program Name + ".exe"
#define WebView2 "MicrosoftEdgeWebview2Setup.exe"

[Setup]
; Windows and later versions of this installer recognise the app by this ID, so it must never change.
AppId={{18AEB0A7-AEE6-43AC-9AF5-AADE6B9BD344}
AppName={#Name}
AppVersion={#Version}
AppVerName={#Name} {#Version}
AppPublisher=videogamer10293
AppPublisherURL=https://github.com/videogamer10293/Concours
VersionInfoVersion={#Version}
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0
DefaultDirName={localappdata}\Programs\{#Name}
DisableProgramGroupPage=yes
DisableReadyPage=yes
CloseApplications=no
SetupIconFile=wallpaper_picker\icon.ico
UninstallDisplayIcon={app}\{#Program}
WizardStyle=modern
Compression=lzma2/max
SolidCompression=yes
OutputDir=dist
OutputBaseFilename=concours-{#Version}-setup

[Messages]
UninstalledAll=%1 was removed.%n%nThe wallpapers you approved are still in their folder. Your choices were kept too, in case you install the app again. The AI model was deleted, if you had set it up here. To delete them, delete this folder:%n%n%LOCALAPPDATA%\{#Name}

[Tasks]
Name: desktopicon; Description: "{cm:CreateDesktopIcon}"; Flags: unchecked

[InstallDelete]
; files that an earlier version had and this one does not
Type: filesandordirs; Name: "{app}\_internal"
Type: filesandordirs; Name: "{app}\licences"
; until version 0.11 the app had another name. It moves the user's choices itself, see _bring_along in __main__.py
Type: files; Name: "{app}\{#Earlier}.exe"
Type: files; Name: "{autoprograms}\{#Earlier}.lnk"
Type: files; Name: "{autodesktop}\{#Earlier}.lnk"

[Files]
Source: "dist\{#Name}\*"; Excludes: "Read me first.txt"; DestDir: "{app}"; Flags: recursesubdirs ignoreversion
Source: "build\installed.txt"; DestDir: "{app}\_internal"; Flags: ignoreversion

; The model is 6 GB and can be downloaded again, unlike the user's choices, so it does not stay behind
[UninstallDelete]
Type: files; Name: "{localappdata}\{#Name}\model\Qwen3VL-8B-Instruct-Q4_K_M.gguf"
Type: files; Name: "{localappdata}\{#Name}\model\mmproj-Qwen3VL-8B-Instruct-F16.gguf"
Type: files; Name: "{localappdata}\{#Name}\model\*.part"
Type: filesandordirs; Name: "{localappdata}\{#Name}\model\program"
Type: filesandordirs; Name: "{localappdata}\{#Name}\model\program.part"
Type: dirifempty; Name: "{localappdata}\{#Name}\model"

[Icons]
Name: "{autoprograms}\{#Shortcut}"; Filename: "{app}\{#Program}"
Name: "{autodesktop}\{#Shortcut}"; Filename: "{app}\{#Program}"; Tasks: desktopicon

[Run]
Filename: "{app}\_internal\{#WebView2}"; Parameters: "/silent /install"; StatusMsg: "Installing Microsoft Edge WebView2, which shows the app's window..."; Check: WebView2IsMissing
Filename: "{app}\{#Program}"; Description: "{cm:LaunchProgram,{#Name}}"; Flags: nowait postinstall skipifsilent
; when the app updates itself, see updates.py. It passes on how the app was started
Filename: "{app}\{#Program}"; Parameters: "{param:OPTIONS|}"; Flags: nowait; Check: Reopen

[Code]
const
  Client = 'Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}';

{ As described at https://learn.microsoft.com/microsoft-edge/webview2/concepts/distribution }
function WebView2IsMissing: Boolean;
var
  Found: String;
begin
  if not RegQueryStringValue(HKLM32, 'SOFTWARE\' + Client, 'pv', Found) or (Found = '') or (Found = '0.0.0.0') then
    if not RegQueryStringValue(HKCU, 'Software\' + Client, 'pv', Found) then
      Found := '';
  Result := (Found = '') or (Found = '0.0.0.0');
end;

function Reopen: Boolean;
begin
  Result := WizardSilent and (ExpandConstant('{param:REOPEN|0}') = '1');
end;

{ The app's files cannot be replaced or removed while it is open. }
procedure CloseIt(App: String);
var
  Code: Integer;
begin
  if FileExists(App) then
    Exec(App, '--close', '', SW_HIDE, ewWaitUntilTerminated, Code);
end;

procedure CloseTheApp;
begin
  CloseIt(ExpandConstant('{app}\{#Program}'));
  CloseIt(ExpandConstant('{app}\{#Earlier}.exe'));
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
begin
  CloseTheApp;
  Result := '';
end;

procedure CurUninstallStepChanged(Step: TUninstallStep);
begin
  if Step = usUninstall then
    CloseTheApp;
end;
