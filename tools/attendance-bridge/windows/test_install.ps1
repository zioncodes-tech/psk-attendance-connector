# SPDX-License-Identifier: MIT
# Copyright (c) 2026 PSK Attendance Connector contributors
$ErrorActionPreference = 'Stop'
$repo = (Resolve-Path (Join-Path $PSScriptRoot '..\..\..')).Path
$out = Join-Path $repo 'target\attendance-windows'
$installer = Join-Path $out 'release\PSK-Attendance-Setup.exe'
# Use a disposable runner folder under Program Files, never the client's production PC.
$install = Join-Path $env:ProgramFiles 'PSK Attendance CI'
$result = Join-Path $out 'release\WINDOWS-TESTS.json'
$setup = Start-Process -FilePath $installer -ArgumentList @('/VERYSILENT','/SUPPRESSMSGBOXES','/NORESTART',('/DIR="'+$install+'"')) -Wait -PassThru
if ($setup.ExitCode -ne 0) { throw ('Installer failed: '+$setup.ExitCode) }
$exe = Join-Path $install 'PSKAttendance.exe'
if (-not (Test-Path $exe)) { throw 'Installed executable missing' }
$originalPath = $env:PATH
try {
  # A real frozen executable must run with no installed Python available through PATH.
  $env:PATH = $env:SystemRoot+'\System32;'+$env:SystemRoot
  $test = Start-Process -FilePath $exe -ArgumentList @('--self-test-result',('"'+$result+'"')) -Wait -PassThru
  if ($test.ExitCode -ne 0) { throw ('No-Python executable self-test failed: '+$test.ExitCode) }
} finally { $env:PATH = $originalPath }
$report = Get-Content -LiteralPath $result -Raw | ConvertFrom-Json
if (-not $report.passed -or -not $report.pythonBundled) { throw 'Bundled runtime was not verified' }
# Test the scheduled principal and startup/repetition independently of any actual fingerprint machine.
$root = Join-Path $env:ProgramData ('PSKAttendance-CI-'+[guid]::NewGuid().ToString())
$identifier = [guid]::NewGuid().ToString()
$task = 'PSK Attendance Machine '+$identifier
try {
  $serviceResult = Join-Path $root 'service-self-test.json'
  $credentialFixture = Join-Path $root 'credential-test.json'
  # Execute the production ACL and scheduling helpers, not duplicate test implementations.
  python -c "import sys,pathlib,json;sys.path.insert(0,sys.argv[1]);sys.path.insert(0,sys.argv[2]);import machine;machine.secure_folder(pathlib.Path(sys.argv[3]))" $PSScriptRoot "$repo\tools\attendance-bridge" $root
  if ($LASTEXITCODE -ne 0) { throw 'Production saved-data protection helper failed' }
  python -c "import sys,pathlib,json;sys.path.insert(0,sys.argv[1]);sys.path.insert(0,sys.argv[2]);import machine;i='11111111-1111-4111-8111-111111111111';pathlib.Path(sys.argv[3]).write_text(json.dumps({'identifier':i,'encrypted':machine.protect('test-only',i)}));machine.register_task(sys.argv[4],sys.argv[5],sys.argv[6])" $PSScriptRoot "$repo\tools\attendance-bridge" $credentialFixture $identifier $exe $root
  if ($LASTEXITCODE -ne 0) { throw 'Production automatic-startup helper failed' }
  # Replace only this disposable task's command with its offline self-test.
  $action = New-ScheduledTaskAction -Execute $exe -Argument ('--self-test-result "'+$serviceResult+'" --credential-test-file "'+$credentialFixture+'"') -WorkingDirectory $install
  Set-ScheduledTask -TaskName $task -Action $action | Out-Null
  Start-ScheduledTask -TaskName $task
  $until = (Get-Date).AddSeconds(90)
  while (-not (Test-Path $serviceResult) -and (Get-Date) -lt $until) { Start-Sleep -Milliseconds 500 }
  if (-not (Test-Path $serviceResult)) { throw ('Local Service scheduled test did not complete; task result '+(Get-ScheduledTaskInfo -TaskName $task).LastTaskResult) }
  $service = Get-Content -LiteralPath $serviceResult -Raw | ConvertFrom-Json
  if (-not $service.passed -or -not $service.pythonBundled) { throw 'Local Service packaged execution failed' }
  $saved = Get-ScheduledTask -TaskName $task
  if (@($saved.Triggers | Where-Object { $_.CimClass.CimClassName -eq 'MSFT_TaskBootTrigger' }).Count -ne 1) { throw 'Startup trigger absent' }
  $uiResult = Join-Path $out 'release\GUI-TEST.json'
  $ui = Start-Process -FilePath $exe -ArgumentList @('--ui-self-test-result',('"'+$uiResult+'"')) -Wait -PassThru
  if ($ui.ExitCode -ne 0 -or -not (Test-Path $uiResult)) { throw 'Installed setup window did not open and close cleanly' }
  $gui = Get-Content $uiResult -Raw | ConvertFrom-Json
  if (-not $gui.guiOpened -or $gui.setupControls -lt 8 -or $gui.physicalDeviceContacted) { throw 'Setup window controls failed' }
  # Exercise an installer upgrade and uninstall; the installed app has no connection configured in CI.
  $again = Start-Process -FilePath $installer -ArgumentList @('/VERYSILENT','/SUPPRESSMSGBOXES','/NORESTART',('/DIR="'+$install+'"')) -Wait -PassThru
  if ($again.ExitCode -ne 0) {
    $diagnostic = Join-Path $env:ProgramData 'PSKAttendance\Machine\maintenance-error.json'
    if (Test-Path $diagnostic) { Get-Content $diagnostic -Raw | Write-Host }
    throw ('Installer update failed: '+$again.ExitCode)
  }
  if (-not (Get-ScheduledTask -TaskName $task).Settings.Enabled) {
    $diagnostic = Join-Path $env:ProgramData 'PSKAttendance\Machine\maintenance-error.json'
    if (Test-Path $diagnostic) { Get-Content $diagnostic -Raw | Write-Host }
    $tracking = Join-Path $env:ProgramData 'PSKAttendance\Machine\paused-for-update.json'
    if (Test-Path $tracking) { Get-Content $tracking -Raw | Write-Host }
    throw 'Upgrade did not resume the previously enabled task'
  }
  $uninstall = Start-Process -FilePath (Join-Path $install 'unins000.exe') -ArgumentList @('/VERYSILENT','/SUPPRESSMSGBOXES','/NORESTART') -Wait -PassThru
  if ($uninstall.ExitCode -ne 0) { throw 'Uninstall failed' }
  if (Get-ScheduledTask -TaskName $task -ErrorAction SilentlyContinue) { throw 'Uninstall left its automatic task enabled' }
  $report | Add-Member -NotePropertyName integration -NotePropertyValue @('Windows installer', 'no-Python PATH', 'Local Service execution', 'admin-to-service credential recovery', 'startup trigger', 'minute trigger', 'production protected-data ACL', 'production task setup', 'setup GUI', 'upgrade task pause/resume', 'uninstall task removal')
  $report | Add-Member -NotePropertyName physicalDeviceTested -NotePropertyValue $false
  $report | Add-Member -NotePropertyName actualPCRebootTested -NotePropertyValue $false
  $report | ConvertTo-Json -Depth 8 | Set-Content -LiteralPath $result -Encoding UTF8
} finally {
  Get-ScheduledTask -TaskName $task -ErrorAction SilentlyContinue | Stop-ScheduledTask -ErrorAction SilentlyContinue
  Get-ScheduledTask -TaskName $task -ErrorAction SilentlyContinue | Unregister-ScheduledTask -Confirm:$false
  Remove-Item -LiteralPath $root -Recurse -Force -ErrorAction SilentlyContinue
}
