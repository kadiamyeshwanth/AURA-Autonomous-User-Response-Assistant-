; Inno Setup script for AURA. Compile with Inno Setup 6 (https://jrsoftware.org/isinfo.php):
;   1. python -m PyInstaller aura.spec --noconfirm        (produces dist\AURA\)
;   2. iscc installer\aura.iss                            (produces installer\Output\AURA-Setup-<version>.exe)
; The installer is per-user (no admin prompt); runtime data stays in %USERPROFILE%\.aura.

#define AppName "AURA"
#define AppVersion "1.0.0b1"
#define AppPublisher "Kishan Achanta"
#define AppExe "AURA.exe"

[Setup]
AppId={{7C0A6B4E-3F2D-4C55-9C1E-AURA00000001}
AppName={#AppName}
AppVersion={#AppVersion}
AppPublisher={#AppPublisher}
DefaultDirName={localappdata}\Programs\{#AppName}
DefaultGroupName={#AppName}
PrivilegesRequired=lowest
DisableProgramGroupPage=yes
OutputDir=Output
OutputBaseFilename=AURA-Setup-{#AppVersion}
SetupIconFile=..\assets\aura.ico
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
Name: "startup"; Description: "Start AURA when Windows starts"; GroupDescription: "Startup:"; Flags: unchecked

[Files]
Source: "..\dist\AURA\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\{#AppName}"; Filename: "{app}\{#AppExe}"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\{#AppExe}"; Tasks: desktopicon
Name: "{userstartup}\{#AppName}"; Filename: "{app}\{#AppExe}"; Tasks: startup

[Run]
Filename: "{app}\{#AppExe}"; Description: "Launch AURA now"; Flags: nowait postinstall skipifsilent

[UninstallDelete]
; Program files only. ~/.aura (settings, memory, downloaded models) is the user's and is kept.
Type: filesandordirs; Name: "{app}"
