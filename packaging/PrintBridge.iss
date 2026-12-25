#define MyAppName "Print Bridge"
#define MyAppVersion "1.2.1"
#define MyAppPublisher "Akila Widuruwan"
#define MyAppExeName "PrintBridge.exe"

[Setup]
AppId={{6D8C4F21-7A3E-4B9D-9C5A-2E8F10A4B3C6}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppPublisher={#MyAppPublisher}
AppPublisherURL=https://github.com/Akila-Widuruwan/hp-smart-tank-print-bridge
AppSupportURL=https://github.com/Akila-Widuruwan/hp-smart-tank-print-bridge/issues
AppUpdatesURL=https://github.com/Akila-Widuruwan/hp-smart-tank-print-bridge/releases
DefaultDirName={autopf}\PrintBridge
DefaultGroupName=Print Bridge
DisableProgramGroupPage=yes
PrivilegesRequired=admin
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir=..\dist-installer
OutputBaseFilename=PrintBridge-Setup-{#MyAppVersion}
SetupIconFile=printbridge.ico
UninstallDisplayIcon={app}\{#MyAppExeName}
UninstallDisplayName=Print Bridge (HP Smart Tank Wireless)
Compression=lzma2/ultra64
SolidCompression=yes
WizardStyle=modern
CloseApplications=yes
RestartApplications=no

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "autostart"; Description: "Start Print Bridge automatically when I sign in to Windows"; GroupDescription: "Startup:"
Name: "desktopicon"; Description: "Create a desktop shortcut for Print Bridge"; GroupDescription: "Additional icons:"

[Files]
Source: "..\dist-exe\PrintBridge\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "configure-install.ps1"; DestDir: "{app}"; Flags: ignoreversion
Source: "configure-uninstall.ps1"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{group}\Print Bridge"; Filename: "{app}\{#MyAppExeName}"
Name: "{group}\Uninstall Print Bridge"; Filename: "{uninstallexe}"
Name: "{autodesktop}\Print Bridge"; Filename: "{app}\{#MyAppExeName}"; Tasks: desktopicon

[Registry]
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: string; ValueName: "PrintBridge"; ValueData: """{app}\{#MyAppExeName}"" --minimized"; Tasks: autostart; Flags: uninsdeletevalue

[Run]
Filename: "powershell.exe"; Parameters: "-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File ""{app}\configure-install.ps1"" -InstallDir ""{app}"""; Flags: runhidden waituntilterminated
Filename: "{app}\{#MyAppExeName}"; Parameters: "--minimized"; Flags: nowait runasoriginaluser

[UninstallRun]
Filename: "powershell.exe"; Parameters: "-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File ""{app}\configure-uninstall.ps1"""; Flags: runhidden waituntilterminated; RunOnceId: "CleanupPrintBridge"
