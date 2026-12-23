; Inno Setup 6 script of the CrossPoint installer. Compile it through build.py (python installer/build.py from
; software/), which passes: AppName and AppVersion (cell_desktop/version.py), AppDir (dist\CrossPoint: CrossPoint.exe,
; _internal, cell), OutputDir, AppIcon, SmallPictures and LargePictures (made from the icon by brand.py).
;
; Per user, no administrator rights. The user's data survives an update and an uninstall: the settings file, the
; calibrations and everything under cell\testing (README.md, "Where the data lives").

#ifndef AppVersion
  #error Compile through build.py (python installer/build.py from software/): it passes the name, the version and the folders.
#endif

#define AppExe AppName + ".exe"

[Setup]
; The AppId never changes: by it a new version finds the installed one and updates it in place.
; CellDeck (versions 1.0.0 and 1.0.1, the name before) had another AppId and is another program for Windows.
AppId={{0539A02C-62A4-48E8-A53E-834BA0CA3272}
AppName={#AppName}
AppVersion={#AppVersion}
AppVerName={#AppName} {#AppVersion}
AppPublisher=Applied Robotics Project II
VersionInfoVersion={#AppVersion}
VersionInfoProductName={#AppName}
VersionInfoDescription={#AppName} Setup
PrivilegesRequired=lowest
DefaultDirName={localappdata}\Programs\{#AppName}
DisableDirPage=no
UsePreviousAppDir=yes
DisableProgramGroupPage=yes
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0.17763
OutputDir={#OutputDir}
OutputBaseFilename={#AppName}-Setup-{#AppVersion}
SetupIconFile={#AppIcon}
WizardStyle=modern
WizardSmallImageFile={#SmallPictures}
WizardImageFile={#LargePictures}
UninstallDisplayIcon={app}\{#AppExe}
UninstallDisplayName={#AppName}
Compression=lzma2/normal
SolidCompression=yes
LZMAUseSeparateProcess=yes
LZMANumBlockThreads=4
; The mutex CrossPoint holds while it runs (cell_desktop/single_instance.py). Setup and the uninstaller do not go on
; while it exists, and nothing closes the program for the user: a console is never replaced or ended under a run.
AppMutex=CrossPoint_SingleInstance_Mutex
CloseApplications=no
RestartApplications=no

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"

[Dirs]
; Run logs, pictures and the desktop log are written here while the program runs. Never removed.
Name: "{app}\cell\testing"; Flags: uninsneveruninstall

[Files]
; The frozen Python runtime with every package.
Source: "{#AppDir}\{#AppExe}"; DestDir: "{app}"; Flags: ignoreversion
Source: "{#AppDir}\_internal\*"; DestDir: "{app}\_internal"; Flags: ignoreversion recursesubdirs createallsubdirs
; The program itself as loose files that mirror the repo, without the user's data and without what a start of
; the built program wrote under testing (the build's own check writes a log there).
Source: "{#AppDir}\cell\*"; DestDir: "{app}\cell"; Excludes: "\testing\*,\software\cell_live\live_config.json,\software\cell_live\calibration\*.json,calib3d_*.json"; Flags: ignoreversion recursesubdirs createallsubdirs
; The user's data: written only where no such file exists yet, and never removed.
Source: "{#AppDir}\cell\software\cell_live\live_config.json"; DestDir: "{app}\cell\software\cell_live"; Flags: onlyifdoesntexist uninsneveruninstall
Source: "{#AppDir}\cell\software\cell_live\calibration\*.json"; DestDir: "{app}\cell\software\cell_live\calibration"; Flags: onlyifdoesntexist uninsneveruninstall skipifsourcedoesntexist
Source: "{#AppDir}\cell\calib3d_*.json"; DestDir: "{app}\cell"; Flags: onlyifdoesntexist uninsneveruninstall recursesubdirs skipifsourcedoesntexist
; The settings as this version ships them, to compare with the kept file after an update. A program file.
Source: "{#AppDir}\cell\software\cell_live\live_config.json"; DestDir: "{app}\cell\software\cell_live"; DestName: "live_config.shipped.json"; Flags: ignoreversion

[Icons]
Name: "{autoprograms}\{#AppName}"; Filename: "{app}\{#AppExe}"; WorkingDir: "{app}"; AppUserModelID: "CrossPoint.Console"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\{#AppExe}"; WorkingDir: "{app}"; AppUserModelID: "CrossPoint.Console"; Tasks: desktopicon

[Run]
; Not ticked by itself: starting the console connects to the cell, which is the operator's decision.
Filename: "{app}\{#AppExe}"; Description: "{cm:LaunchProgram,{#AppName}}"; Flags: nowait postinstall skipifsilent unchecked

[Code]
const
  WebView2Client = '{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}';

function WebView2VersionIn(RootKey: Integer; Base: String): String;
var
  Version: String;
begin
  Result := '';
  if RegQueryStringValue(RootKey, Base + '\' + WebView2Client, 'pv', Version) and (Version <> '0.0.0.0') then
    Result := Version;
end;

function WebView2Installed: Boolean;
begin
  Result := (WebView2VersionIn(HKLM, 'SOFTWARE\WOW6432Node\Microsoft\EdgeUpdate\Clients') <> '')
         or (WebView2VersionIn(HKLM, 'SOFTWARE\Microsoft\EdgeUpdate\Clients') <> '')
         or (WebView2VersionIn(HKCU, 'SOFTWARE\Microsoft\EdgeUpdate\Clients') <> '');
end;

function InitializeSetup: Boolean;
begin
  Result := True;
  if not WebView2Installed then
    SuppressibleMsgBox('The Microsoft Edge WebView2 Runtime was not found on this PC. The CrossPoint window needs it '
      + '(Windows 11 has it; for Windows 10 it is a free download from Microsoft).' + #13#10#13#10
      + 'Setup goes on. CrossPoint will say so again when it is started without the runtime.', mbInformation, MB_OK, IDOK);
end;
