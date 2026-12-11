; Inno Setup script - builds TraderAssist-Setup.exe from the PyInstaller output.
; Version is passed in by CI:  iscc /DAppVersion=0.1.0 packaging\installer.iss

#ifndef AppVersion
  #define AppVersion "0.0.0"
#endif

[Setup]
AppId={{6C1C2B1E-8E57-4C5B-9C1A-5B2E7A2F9D41}
AppName=TraderAssist
AppVersion={#AppVersion}
AppPublisher=TraderAssist
DefaultDirName={autopf}\TraderAssist
DefaultGroupName=TraderAssist
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
OutputDir=..\dist
OutputBaseFilename=TraderAssist-Setup-{#AppVersion}
SetupIconFile=icon.ico
UninstallDisplayIcon={app}\TraderAssist.exe
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
ArchitecturesInstallIn64BitMode=x64compatible
ArchitecturesAllowed=x64compatible
LicenseFile=..\LICENSE.txt

[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut"; GroupDescription: "Shortcuts:"

[Files]
Source: "..\dist\TraderAssist\*"; DestDir: "{app}"; Flags: recursesubdirs createallsubdirs ignoreversion

[InstallDelete]
; version 0.1.0 had a second program; everything now lives in TraderAssist.exe
Type: files; Name: "{app}\StrategyTracker.exe"
Type: files; Name: "{group}\Strategy Tracker.lnk"
Type: files; Name: "{autodesktop}\Strategy Tracker.lnk"

[Icons]
Name: "{group}\TraderAssist"; Filename: "{app}\TraderAssist.exe"; Comment: "Daily trading strategy guide"
Name: "{group}\Uninstall TraderAssist"; Filename: "{uninstallexe}"
Name: "{autodesktop}\TraderAssist"; Filename: "{app}\TraderAssist.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\TraderAssist.exe"; Description: "Start TraderAssist"; Flags: nowait postinstall skipifsilent

; Settings, journal and trade history live in %APPDATA%\TraderAssist and Documents\TraderAssist
; and are deliberately kept on uninstall so no trading records are lost.
