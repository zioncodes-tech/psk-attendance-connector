; SPDX-License-Identifier: MIT
; Copyright (c) 2026 PSK Attendance Connector contributors
#define AppVersion "1.0.3"
[Setup]
AppId={{49D89745-3FA2-44D8-A53B-86A548FBED3F}
AppName=PSK Attendance Connector
AppVersion={#AppVersion}
AppPublisher=PSK FOODS AND SPICES
LicenseFile=..\..\..\LICENSE
InfoBeforeFile=..\..\..\PRIVACY.txt
DefaultDirName={autopf}\PSK Attendance
DefaultGroupName=PSK Attendance
DisableProgramGroupPage=yes
PrivilegesRequired=admin
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0
OutputDir=..\..\..\target\attendance-windows\release
OutputBaseFilename=PSK-Attendance-Setup
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
SetupLogging=yes
CloseApplications=no
RestartApplications=no
UninstallDisplayIcon={app}\PSKAttendance.exe
[Files]
Source: "..\..\..\target\attendance-windows\dist\PSKAttendance\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
[Icons]
Name: "{group}\PSK Attendance Setup"; Filename: "{app}\PSKAttendance.exe"; Parameters: "--configure"
[Run]
Filename: "{app}\PSKAttendance.exe"; Parameters: "--configure"; Description: "Connect the fingerprint machine"; Flags: postinstall nowait skipifsilent runascurrentuser
[UninstallRun]
Filename: "{app}\PSKAttendance.exe"; Parameters: "--tasks remove"; Flags: runhidden waituntilterminated; RunOnceId: "RemovePSKMachineTasks"
[Code]
var
  TasksPaused: Boolean;
procedure RestoreTasks;
var
  Code: Integer;
begin
  if TasksPaused and FileExists(ExpandConstant('{app}\PSKAttendance.exe')) then
  begin
    if Exec(ExpandConstant('{app}\PSKAttendance.exe'), '--tasks resume', '', SW_HIDE, ewWaitUntilTerminated, Code) then
      if Code = 0 then TasksPaused := False;
  end;
end;
procedure CurStepChanged(CurStep: TSetupStep);
var
  Code: Integer;
begin
  if (CurStep = ssInstall) and FileExists(ExpandConstant('{app}\PSKAttendance.exe')) then
  begin
    TasksPaused := True;
    if not Exec(ExpandConstant('{app}\PSKAttendance.exe'), '--tasks pause', '', SW_HIDE, ewWaitUntilTerminated, Code) then
      RaiseException('Unable to pause the existing connector. Existing data is retained.');
    if Code <> 0 then
      RaiseException('Unable to pause the existing connector. Existing data is retained.');
  end;
  if CurStep = ssPostInstall then
  begin
    RestoreTasks;
    if TasksPaused then
      RaiseException('The program was updated but automatic sync could not resume. Saved data is retained; open PSK Attendance Setup to restore syncing.');
  end;
end;
procedure DeinitializeSetup;
begin
  RestoreTasks;
end;
