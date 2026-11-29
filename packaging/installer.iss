; Script do Inno Setup 6 para gerar o instalador Windows oficial do KeyCast
; Compilado automaticamente por packaging/build_installer.py ou GitHub Actions

#ifndef MyAppVersion
  #define MyAppVersion "1.1.0"
#endif

#define MyAppName "KeyCast"
#define MyAppPublisher "Thiago Rufo"
#define MyAppExeName "KeyCast.exe"
#define MyAppMutex "Local\KeyCastAndroid_SingleInstance_v1"

[Setup]
AppId={{8F5E4D2A-9B3C-4E7A-8A12-3D9F41C2B7E1}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppVerName={#MyAppName} {#MyAppVersion}
AppPublisher={#MyAppPublisher}
DefaultDirName={autopf}\{#MyAppName}
DefaultGroupName={#MyAppName}
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
LicenseFile=..\LICENSE
SetupIconFile=..\assets\keycast.ico
UninstallDisplayIcon={app}\{#MyAppExeName}
OutputDir=..\dist\installer
OutputBaseFilename=KeyCast-Setup-v{#MyAppVersion}
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
CloseApplications=yes
AppMutex={#MyAppMutex}

[Languages]
Name: "brazilianportuguese"; MessagesFile: "compiler:Languages\BrazilianPortuguese.isl"
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "Criar atalho na Área de Trabalho"; GroupDescription: "Atalhos adicionais:"
Name: "autostart"; Description: "Iniciar o KeyCast minimizado junto com o Windows"; GroupDescription: "Opções:"; Flags: unchecked

[Files]
Source: "..\dist\KeyCast\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; IconFilename: "{app}\assets\keycast.ico"
Name: "{group}\Manual do {#MyAppName} (PDF)"; Filename: "{app}\docs\Manual_KeyCast.pdf"
Name: "{group}\Desinstalar {#MyAppName}"; Filename: "{uninstallexe}"
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; IconFilename: "{app}\assets\keycast.ico"; Tasks: desktopicon

[Registry]
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: string; ValueName: "KeyCast"; ValueData: """{app}\{#MyAppExeName}"" --minimized"; Flags: uninsdeletevalue; Tasks: autostart

[Run]
Filename: "{app}\{#MyAppExeName}"; Description: "Abrir o {#MyAppName} agora"; Flags: nowait postinstall skipifsilent
