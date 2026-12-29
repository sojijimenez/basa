; Inno Setup script for BASA. Built by installer\build.cmd after PyInstaller has made dist\BASA.
; Installs for the current user only: no administrator rights, nothing outside the user's own folders and HKCU.

#define AppName "BASA"
#define AppVersion "1.1.0"
#define AppExe "BASA.exe"

[Setup]
AppId={{6C1E2B4A-58D3-4F0B-9E27-3A1D5C7B9F40}
AppName={#AppName}
AppVersion={#AppVersion}
AppVerName={#AppName} {#AppVersion}
AppPublisher=sojicreates
VersionInfoCompany=sojicreates
VersionInfoVersion={#AppVersion}
WizardImageFile=wizard.bmp
WizardSmallImageFile=wizard-small.bmp
DefaultDirName={localappdata}\Programs\BASA
DefaultGroupName={#AppName}
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir=..\dist\installer
OutputBaseFilename=BASA-Setup-{#AppVersion}
SetupIconFile=..\resources\app.ico
UninstallDisplayIcon={app}\{#AppExe}
Compression=lzma2
SolidCompression=yes
WizardStyle=modern

[Tasks]
Name: "desktopicon"; Description: "Put a BASA shortcut on the desktop"

[Files]
Source: "..\dist\BASA\*"; DestDir: "{app}"; Flags: recursesubdirs createallsubdirs ignoreversion
Source: "..\LICENSE"; DestDir: "{app}"; Flags: ignoreversion
; AGPL-3.0 (PyMuPDF): the source goes along with the program
Source: "..\*"; DestDir: "{app}\source"; Excludes: ".venv\*,.claude\*,build\*,dist\*,_working\*,.pytest_cache\*,__pycache__,*.pyc,resources\tessdata\*.traineddata,*.tmp"; Flags: recursesubdirs ignoreversion

[Icons]
Name: "{group}\{#AppName}"; Filename: "{app}\{#AppExe}"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\{#AppExe}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#AppExe}"; Description: "Open BASA now"; Flags: nowait postinstall skipifsilent

[UninstallDelete]
Type: filesandordirs; Name: "{app}"
