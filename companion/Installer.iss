[Setup]
AppId=ChronaATC.Assistant.{#Mode}
AppName=Chrona ATC{#Suffix}
AppVersion={#Version}
AppPublisher=Chrona ATC
VersionInfoVersion={#Version}.0
DefaultDirName={localappdata}\Programs\Chrona ATC{#Suffix}
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
MinVersion=10.0
SetupIconFile=build\chrona.ico
UninstallDisplayIcon={app}\ChronaAssistant.exe
OutputDir=dist\{#Mode}
OutputBaseFilename=Chrona-ATC-Setup
Compression=lzma2/fast
SolidCompression=yes
WizardStyle=modern
CloseApplications=yes
RestartApplications=no
#if Mode == "production"
AppMutex=Local\ChronaATC.Assistant.1
#endif

[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut"; Flags: unchecked
Name: "autostart"; Description: "Launch Chrona ATC when I sign in to Windows"; Flags: unchecked

[Files]
Source: "dist\ChronaAssistant\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{userprograms}\Chrona ATC{#Suffix}"; Filename: "{app}\ChronaAssistant.exe"
Name: "{userdesktop}\Chrona ATC{#Suffix}"; Filename: "{app}\ChronaAssistant.exe"; Tasks: desktopicon

[Registry]
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: string; ValueName: "ChronaAssistant{#Suffix}"; ValueData: """{app}\ChronaAssistant.exe"""; Tasks: autostart; Flags: uninsdeletevalue

[Run]
Filename: "{app}\ChronaAssistant.exe"; Description: "Launch Chrona ATC and prepare speech models (504 MB)"; Flags: nowait postinstall skipifsilent
