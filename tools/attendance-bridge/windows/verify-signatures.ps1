# SPDX-License-Identifier: MIT
# Copyright (c) 2026 PSK Attendance Connector contributors
param(
  [string]$BundlePath,
  [string]$InstallerPath,
  [string]$ReportPath,
  [switch]$RequireTrusted,
  [string]$ExpectedPublisherThumbprint = ''
)
$ErrorActionPreference = 'Stop'
$repo = (Resolve-Path (Join-Path $PSScriptRoot '..\..\..')).Path
$out = Join-Path $repo 'target\attendance-windows'
if (-not $BundlePath) { $BundlePath = Join-Path $out 'dist\PSKAttendance' }
if (-not $InstallerPath) { $InstallerPath = Join-Path $out 'release\PSK-Attendance-Setup.exe' }
if (-not $ReportPath) { $ReportPath = Join-Path $out 'release\SIGNATURES.json' }
$bundle = (Resolve-Path -LiteralPath $BundlePath).Path
$installer = Get-Item -LiteralPath $InstallerPath
$files = @(Get-ChildItem -LiteralPath $bundle -File -Recurse | Where-Object { $_.Extension.ToLowerInvariant() -in @('.exe', '.dll', '.pyd') })
if (-not ($files | Where-Object { $_.FullName -eq (Join-Path $bundle 'PSKAttendance.exe') })) { throw 'Connector executable is missing' }
$files += $installer
$expected = $ExpectedPublisherThumbprint.Replace(' ', '').ToUpperInvariant()
$rows = @($files | ForEach-Object {
  $sig = Get-AuthenticodeSignature -LiteralPath $_.FullName
  $own = $_.FullName -eq $installer.FullName -or $_.FullName -eq (Join-Path $bundle 'PSKAttendance.exe')
  $thumbprint = if ($sig.SignerCertificate) { $sig.SignerCertificate.Thumbprint.ToUpperInvariant() } else { '' }
  $valid = $sig.Status -eq 'Valid'
  if ($own) { $valid = $valid -and $sig.TimeStamperCertificate -and $expected -and $thumbprint -eq $expected }
  $relative = if ($_.FullName -eq $installer.FullName) { 'installer/PSK-Attendance-Setup.exe' } else { 'payload/' + $_.FullName.Substring($bundle.Length + 1).Replace('\', '/') }
  [ordered]@{
    path = $relative
    sha256 = (Get-FileHash -LiteralPath $_.FullName -Algorithm SHA256).Hash.ToLowerInvariant()
    status = [string]$sig.Status
    signer = if ($sig.SignerCertificate) { $sig.SignerCertificate.Subject } else { $null }
    thumbprint = $thumbprint
    timestamped = [bool]$sig.TimeStamperCertificate
    projectArtifact = $own
    releaseAccepted = [bool]$valid
  }
})
$trusted = @($rows | Where-Object { -not $_.releaseAccepted }).Count -eq 0
$report = [ordered]@{
  sourceRevision = $env:GITHUB_SHA
  signatureGatePassed = $trusted
  trustedReleaseReady = $false
  expectedPublisherThumbprint = $expected
  physicalDeviceTested = $false
  smartAppControlClientTested = $false
  installedUninstallerTested = $false
  note = 'This inventory does not establish client compatibility. Verify the signed installed uninstaller/helpers and enforcement-enabled client before publishing.'
  files = $rows
}
$report | ConvertTo-Json -Depth 8 | Set-Content -LiteralPath $ReportPath -Encoding UTF8
Write-Host ('Inventoried executable files: ' + $rows.Count + '; signatures accepted: ' + $trusted)
if ($RequireTrusted -and (-not $expected -or -not $trusted)) {
  throw 'Production signing gate rejected this candidate. A timestamped trusted publisher and valid signatures on all executable payloads are required.'
}
