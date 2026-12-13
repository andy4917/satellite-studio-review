#ifndef SourceRoot
  #define SourceRoot "dist\Satellite Studio V11"
#endif
#ifndef ReleaseOutput
  #define ReleaseOutput "release\v11.0.0"
#endif

[Setup]
AppId={{F3C9A915-107E-462B-AC5D-3806D9367C91}
AppName=Satellite Studio 11
AppVerName=Satellite Studio 11.0.0
AppVersion=11.0.0
VersionInfoVersion=11.0.0.0
AppPublisher=Satellite Studio
DefaultDirName={localappdata}\Programs\SatelliteStudioV11
DefaultGroupName=Satellite Studio 11
UsePreviousGroup=no
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
UsePreviousAppDir=no
UninstallDisplayName=Satellite Studio 11.0.0
ArchitecturesAllowed=x64
ArchitecturesInstallIn64BitMode=x64
MinVersion=10.0
OutputDir={#ReleaseOutput}
OutputBaseFilename=SatelliteStudioSetup-v11.0.0
Compression=lzma2/fast
SolidCompression=yes
WizardStyle=modern
SetupIconFile=assets\studio-v11.ico
UninstallDisplayIcon={app}\SatelliteStudio-v11.0.exe
CloseApplications=no
RestartApplications=no
SetupLogging=yes
SetupMutex=SatelliteStudioV11Setup

[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut"

[Files]
Source: "{#SourceRoot}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\Satellite Studio 11"; Filename: "{app}\SatelliteStudio-v11.0.exe"
Name: "{userdesktop}\Satellite Studio 11"; Filename: "{app}\SatelliteStudio-v11.0.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\SatelliteStudio-v11.0.exe"; Description: "Launch Satellite Studio 11"; Flags: nowait postinstall skipifsilent unchecked

[Code]
type
  TStudioProcessIDs = array[0..4095] of Cardinal;

function StudioEnumProcesses(var ProcessIDs: TStudioProcessIDs; BufferBytes: Cardinal;
  var BytesReturned: Cardinal): Boolean;
  external 'EnumProcesses@psapi.dll stdcall';
function StudioOpenProcess(DesiredAccess: Cardinal; InheritHandle: Boolean;
  ProcessID: Cardinal): THandle;
  external 'OpenProcess@kernel32.dll stdcall';
function StudioQueryImageName(ProcessHandle: THandle; Flags: Cardinal;
  ImageName: String; var CharacterCount: Cardinal): Boolean;
  external 'QueryFullProcessImageNameW@kernel32.dll stdcall';
function StudioCloseHandle(Handle: THandle): Boolean;
  external 'CloseHandle@kernel32.dll stdcall';

function TargetStudioIsRunning(var ProcessCheckError: Boolean): Boolean;
var
  ProcessIDs: TStudioProcessIDs;
  BytesReturned, CharacterCount: Cardinal;
  Index, ProcessCount: Integer;
  ProcessHandle: THandle;
  ImageName, AppPath: String;
begin
  Result := False;
  ProcessCheckError := False;
  BytesReturned := 0;
  if not StudioEnumProcesses(ProcessIDs, SizeOf(ProcessIDs), BytesReturned) then
  begin
    ProcessCheckError := True;
    Exit;
  end;
  if BytesReturned >= SizeOf(ProcessIDs) then
  begin
    ProcessCheckError := True;
    Exit;
  end;
  AppPath := AddBackslash(ExpandFileName(ExpandConstant('{app}')));
  ProcessCount := BytesReturned div 4;
  for Index := 0 to ProcessCount - 1 do
  begin
    { Query only. Never request termination, writing or elevated access. }
    ProcessHandle := StudioOpenProcess($1000, False, ProcessIDs[Index]);
    if ProcessHandle <> 0 then
    begin
      try
        CharacterCount := 32768;
        SetLength(ImageName, CharacterCount);
        if StudioQueryImageName(ProcessHandle, 0, ImageName, CharacterCount) then
        begin
          SetLength(ImageName, CharacterCount);
          if Copy(ImageName, 1, 4) = '\\?\' then
            Delete(ImageName, 1, 4);
          if CompareText(ImageName, AppPath + 'SatelliteStudio-v11.0.exe') = 0 then
          begin
            Log('Upgrade paused: the target Studio executable is running: ' + ImageName);
            Result := True;
            Exit;
          end;
        end;
      finally
        StudioCloseHandle(ProcessHandle);
      end;
    end;
  end;
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  ProcessCheckError: Boolean;
begin
  Result := '';
  { V11 must not overwrite a V7, V8, V9 or V10 installation, even with a custom folder. }
  if (CompareText(AddBackslash(ExpandFileName(ExpandConstant('{app}'))),
      AddBackslash(ExpandFileName(ExpandConstant('{localappdata}\Programs\SatelliteStudioV10')))) = 0) or
     FileExists(ExpandConstant('{app}\SatelliteStudio-v10.0.exe')) or
     FileExists(ExpandConstant('{app}\SatelliteStudio-v8.0.exe')) or
     FileExists(ExpandConstant('{app}\SatelliteStudio-v9.0.exe')) then
  begin
    Result := 'This folder contains an earlier Satellite Studio (V8/V9/V10).' + #13#10 +
      'Choose a separate folder for Satellite Studio 11. Existing files will be preserved.';
    Exit;
  end;
  if FileExists(ExpandConstant('{app}\SatelliteStudio-v7.0.exe')) or
     FileExists(ExpandConstant('{app}\SatelliteStudio-v7.1.exe')) or
     FileExists(ExpandConstant('{app}\SatelliteStudio-v7.2.exe')) then
  begin
    Result := 'This folder contains Satellite Studio V7.' + #13#10 +
      'Choose a separate folder for Satellite Studio. Existing V7 files will be preserved.';
    Exit;
  end;
  if TargetStudioIsRunning(ProcessCheckError) then
    Result := 'Satellite Studio is still running in the selected installation folder.' + #13#10 +
      'Let engine installation or analysis finish, then close Studio normally and try again.' + #13#10 +
      'Setup will not force-close Studio or remove project or engine data.'
  else if ProcessCheckError then
    Result := 'Setup could not verify whether Satellite Studio is running.' + #13#10 +
      'Close Studio normally and retry Setup. No application files have been changed.';
end;
