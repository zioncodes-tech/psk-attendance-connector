# SPDX-License-Identifier: MIT
# Copyright (c) 2026 PSK Attendance Connector contributors
$ErrorActionPreference = 'Stop'
$repo = (Resolve-Path (Join-Path $PSScriptRoot '..\..\..')).Path
$out = Join-Path $repo 'target\attendance-windows'
New-Item -ItemType Directory -Force -Path $out | Out-Null
python -m pip install --disable-pip-version-check -r "$repo\tools\attendance-bridge\requirements-device.txt" pyinstaller==6.22.3
if ($LASTEXITCODE -ne 0) { throw 'Runtime dependencies did not install' }
python -m unittest discover -s "$repo\tools\attendance-bridge" -p 'test_bridge.py' -v
if ($LASTEXITCODE -ne 0) { throw 'Existing transport regression tests failed' }
python -m unittest discover -s "$PSScriptRoot" -p 'test_machine.py' -v
if ($LASTEXITCODE -ne 0) { throw 'Windows packaging tests failed' }
python -m PyInstaller --noconfirm --clean --onedir --windowed --name PSKAttendance --noupx --version-file "$PSScriptRoot\version-info.txt" --paths "$repo\tools\attendance-bridge" --collect-all zk --collect-all future --collect-all tzdata --copy-metadata pyzk --distpath "$out\dist" --workpath "$out\build" --specpath "$out" "$PSScriptRoot\app.py"
if ($LASTEXITCODE -ne 0) { throw 'Standalone Windows executable build failed' }
$bundle = Join-Path $out 'dist\PSKAttendance'
Copy-Item "$PSScriptRoot\START-HERE.txt" $bundle
Copy-Item "$repo\LICENSE", "$repo\PRIVACY.txt", "$repo\THIRD_PARTY_NOTICES.md", "$repo\CODE_SIGNING_POLICY.md" $bundle
$source = Join-Path $bundle 'source'
New-Item -ItemType Directory -Force -Path $source | Out-Null
Get-ChildItem -File -Recurse "$repo\tools\attendance-bridge" | Where-Object { $_.Extension -ne '.pyc' -and $_.FullName -notmatch '__pycache__' } | ForEach-Object {
  $relative = $_.FullName.Substring($repo.Length + 1)
  $target = Join-Path $source $relative
  New-Item -ItemType Directory -Force -Path (Split-Path -Parent $target) | Out-Null
  Copy-Item -LiteralPath $_.FullName -Destination $target
}
New-Item -ItemType Directory -Force -Path "$source\.github\workflows" | Out-Null
Copy-Item "$repo\.github\workflows\windows.yml" "$source\.github\workflows\windows.yml"
Copy-Item "$repo\LICENSE", "$repo\README.md", "$repo\PRIVACY.txt", "$repo\THIRD_PARTY_NOTICES.md", "$repo\CODE_SIGNING_POLICY.md", "$repo\RELEASE_STATUS.md" $source
python -m pip download --disable-pip-version-check --no-deps --no-binary=:all: --dest "$bundle\third-party-source" pyzk==0.9 future==1.0.0 tzdata==2026.6
if ($LASTEXITCODE -ne 0) { throw 'Required third-party source notices could not be packaged' }
python -c "import sys,pathlib; p=pathlib.Path(sys.base_prefix)/'LICENSE.txt'; p=p if p.exists() else pathlib.Path(sys.base_prefix)/'LICENSE'; import shutil; shutil.copy2(p,sys.argv[1])" "$bundle\PYTHON-LICENSE.txt"
if ($LASTEXITCODE -ne 0) { throw 'Python license could not be bundled' }
$freeze = python -m pip freeze
@{ sourceRevision=$env:GITHUB_SHA; builtFor='Windows 10/11 x64'; python=(python --version 2>&1 | Out-String).Trim(); dependencies=@($freeze); files=@(Get-ChildItem -File -Recurse $bundle | ForEach-Object { @{path=$_.FullName.Substring($bundle.Length+1);sha256=(Get-FileHash -Algorithm SHA256 -LiteralPath $_.FullName).Hash.ToLowerInvariant()} }) } | ConvertTo-Json -Depth 8 | Set-Content "$bundle\BUILD-MANIFEST.json" -Encoding UTF8
$compiler = 'C:\Program Files (x86)\Inno Setup 6\ISCC.exe'
if (-not (Test-Path $compiler)) { throw 'The Windows build image needs Inno Setup 6' }
& $compiler "$PSScriptRoot\installer.iss"
if ($LASTEXITCODE -ne 0) { throw 'Windows installer compilation failed' }
Copy-Item "$PSScriptRoot\START-HERE.txt" "$out\release"
Copy-Item "$repo\RELEASE_STATUS.md", "$repo\CODE_SIGNING_POLICY.md", "$repo\PRIVACY.txt" "$out\release"
@{ signed=$false; productionReady=$false; purpose='Unsigned development candidate for public-source review; not a Windows security fix'; sourceRevision=$env:GITHUB_SHA } | ConvertTo-Json | Set-Content "$out\release\DEVELOPMENT-ONLY.json" -Encoding UTF8
Get-FileHash -Algorithm SHA256 "$out\release\PSK-Attendance-Setup.exe" | ForEach-Object { $_.Hash.ToLowerInvariant()+'  PSK-Attendance-Setup.exe' } | Set-Content "$out\release\SHA256SUMS.txt" -Encoding ASCII
