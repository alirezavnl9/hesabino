#define AppName "Hesabino"
#define AppVersion "0.14.2"
#define AppPublisher "Hesabino"

[Setup]
AppId={{8E23BD6D-F90C-44E0-8A6A-577157010A57}
AppName={#AppName}
AppVersion={#AppVersion}
AppPublisher={#AppPublisher}
DefaultDirName={autopf}\Hesabino
DefaultGroupName={#AppName}
OutputDir=dist\installer
OutputBaseFilename=HesabinoSetup-{#AppVersion}
ArchitecturesInstallIn64BitMode=x64compatible
PrivilegesRequired=admin
Uninstallable=yes
WizardStyle=modern
DisableProgramGroupPage=yes
CloseApplications=yes
RestartApplications=no
UninstallDisplayName={#AppName}

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut"; GroupDescription: "Shortcuts:"

[Files]
Source: "dist\release\v0.14.2\portable-build\Hesabino\*"; DestDir: "{app}"; Excludes: "portable.flag"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\{#AppName}"; Filename: "{app}\Hesabino.exe"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\Hesabino.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\Hesabino.exe"; Description: "Launch Hesabino"; Flags: nowait postinstall skipifsilent
