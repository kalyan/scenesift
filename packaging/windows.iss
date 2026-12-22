; Inno Setup script for the Windows installer.
;   iscc /DAppVersion=1.0.0 packaging\windows.iss
; Expects the PyInstaller output in build\dist\SceneSift\.
#ifndef AppVersion
  #define AppVersion "1.0.0"
#endif

[Setup]
AppId={{6C1E2B7A-3F4D-4E59-9A71-2B8F0C5D7E31}
AppName=SceneSift
AppVersion={#AppVersion}
AppPublisher=Flugelsoft Labs
AppCopyright=© 2026 Flugelsoft Labs. All rights reserved.
DefaultDirName={autopf}\SceneSift
DefaultGroupName=SceneSift
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir=..\build
OutputBaseFilename=SceneSift-{#AppVersion}-windows-setup
SetupIconFile=icon.ico
UninstallDisplayIcon={app}\SceneSift.exe
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern

[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut"; Flags: unchecked

[Files]
Source: "..\build\dist\SceneSift\*"; DestDir: "{app}"; Flags: recursesubdirs ignoreversion

[Icons]
Name: "{group}\SceneSift"; Filename: "{app}\SceneSift.exe"
Name: "{group}\Uninstall SceneSift"; Filename: "{uninstallexe}"
Name: "{autodesktop}\SceneSift"; Filename: "{app}\SceneSift.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\SceneSift.exe"; Description: "Start SceneSift"; Flags: nowait postinstall skipifsilent

; The user's data folder (%LOCALAPPDATA%\SceneSift) is deliberately left on uninstall.
