#ifndef SourceRoot
  #define SourceRoot "dist\Satellite Studio V4"
#endif
#ifndef ReleaseOutput
  #define ReleaseOutput "release\v4-four"
#endif

[Setup]
AppId={{5D61D439-FA43-42F9-84A9-EE8A9B8DC4D7}
AppName=Satellite Studio V4
AppVersion=4.0.6
AppPublisher=Satellite Studio
DefaultDirName={localappdata}\Programs\SatelliteStudioV4
DefaultGroupName=Satellite Studio V4
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64
ArchitecturesInstallIn64BitMode=x64
MinVersion=10.0
OutputDir={#ReleaseOutput}
OutputBaseFilename=SatelliteStudioSetup-v4.0
Compression=lzma2/fast
SolidCompression=yes
WizardStyle=modern
UninstallDisplayIcon={app}\SatelliteStudio-v4.0.exe
CloseApplications=no
RestartApplications=no
SetupLogging=yes
SetupMutex=SatelliteStudioV4Setup

[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut"; Flags: unchecked

[Files]
Source: "{#SourceRoot}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\Satellite Studio V4"; Filename: "{app}\SatelliteStudio-v4.0.exe"
Name: "{userdesktop}\Satellite Studio V4"; Filename: "{app}\SatelliteStudio-v4.0.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\SatelliteStudio-v4.0.exe"; Description: "Launch Satellite Studio V4"; Flags: nowait postinstall skipifsilent unchecked
