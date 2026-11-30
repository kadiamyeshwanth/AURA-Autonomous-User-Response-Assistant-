; Inno Setup script for TARS. Compile with Inno Setup 6 (https://jrsoftware.org/isinfo.php):
;   1. python -m PyInstaller tars.spec --noconfirm        (produces dist\TARS\)
;   2. iscc installer\tars.iss                            (produces installer\Output\TARS-Setup-<version>.exe)
; The installer is per-user (no admin prompt); runtime data stays in %USERPROFILE%\.tars.

#define AppName "TARS"
#define AppVersion "1.0.0b1"
#define AppPublisher "Kishan Achanta"
#define AppExe "TARS.exe"

[Setup]
AppId={{7C0A6B4E-3F2D-4C55-9C1E-TARS00000001}
AppName={#AppName}
AppVersion={#AppVersion}
AppPublisher={#AppPublisher}
DefaultDirName={localappdata}\Programs\{#AppName}
DefaultGroupName={#AppName}
PrivilegesRequired=lowest
DisableProgramGroupPage=yes
OutputDir=Output
OutputBaseFilename=TARS-Setup-{#AppVersion}
SetupIconFile=..\assets\tars.ico
UninstallDisplayIcon={app}\{#AppExe}
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "Create a &desktop shortcut"; GroupDescription: "Additional icons:"
Name: "startup"; Description: "Start TARS when Windows starts"; GroupDescription: "Startup:"; Flags: unchecked

[Files]
Source: "..\dist\TARS\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\{#AppName}"; Filename: "{app}\{#AppExe}"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\{#AppExe}"; Tasks: desktopicon
Name: "{userstartup}\{#AppName}"; Filename: "{app}\{#AppExe}"; Tasks: startup

[Run]
Filename: "{app}\{#AppExe}"; Description: "Launch TARS now"; Flags: nowait postinstall skipifsilent

[UninstallDelete]
; Program files only. ~/.tars (settings, memory, downloaded models) is the user's and is kept.
Type: filesandordirs; Name: "{app}"
