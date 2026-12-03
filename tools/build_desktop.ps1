param([switch]$Clean)

$ErrorActionPreference = 'Stop'
$project = Split-Path -Parent $PSScriptRoot
Set-Location -LiteralPath $project
$python = Join-Path $project '.venv\Scripts\python.exe'
$metadata = Get-Content -LiteralPath (Join-Path $project 'pyproject.toml') -Raw
$versionMatch = [regex]::Match($metadata, '(?m)^version\s*=\s*"(?<number>\d+\.\d+\.\d+)"\s*$')
if (-not $versionMatch.Success) { throw 'The project version could not be read.' }
$version = $versionMatch.Groups['number'].Value
if (-not (Test-Path -LiteralPath $python)) { throw 'Create .venv and install requirements-desktop.txt first.' }
$buildArgs = @('--noconfirm')
if ($Clean) { $buildArgs += '--clean' }
& $python -m PyInstaller @buildArgs WOWSTraining.spec
if ($LASTEXITCODE -ne 0) { throw 'Desktop build failed.' }
$destination = Join-Path $project "dist\WOWSTraining-$version"
Copy-Item -LiteralPath (Join-Path $project 'THIRD_PARTY_NOTICES.md') -Destination $destination
Copy-Item -LiteralPath (Join-Path $project 'licenses') -Destination $destination -Recurse -Force
Copy-Item -LiteralPath (Join-Path $project 'docs\操作指南.md') -Destination $destination
Copy-Item -LiteralPath (Join-Path $project 'docs\跨网战术室服务端.md') -Destination $destination
Compress-Archive -LiteralPath $destination -DestinationPath (Join-Path $project "dist\WOWSTraining-$version-win64.zip") -Force
Write-Host "Built $destination\WOWSTraining.exe"
