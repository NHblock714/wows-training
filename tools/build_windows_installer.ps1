param(
    [Parameter(Mandatory)][string]$CompilerPath,
    [ValidatePattern('^\d+\.\d+\.\d+$')][string]$Version,
    [string]$OutputDirectory
)

$ErrorActionPreference = 'Stop'
$project = (Resolve-Path -LiteralPath (Split-Path -Parent $PSScriptRoot)).ProviderPath
$compiler = (Get-Item -LiteralPath $CompilerPath).FullName
if (-not $Version) {
    $projectFile = Get-Content -LiteralPath (Join-Path $project 'pyproject.toml') -Raw
    $versionLine = [regex]::Match($projectFile, '(?m)^version\s*=\s*"(?<number>\d+\.\d+\.\d+)"\s*$')
    if (-not $versionLine.Success) { throw 'The project version could not be read.' }
    $Version = $versionLine.Groups['number'].Value
}
if (-not $OutputDirectory) { $OutputDirectory = Join-Path $project 'dist' }
$output = [System.IO.Directory]::CreateDirectory($OutputDirectory).FullName
$installer = Join-Path $output "WOWSTraining-$Version-win64-setup.exe"
if (Test-Path -LiteralPath $installer) { throw "The destination already contains $installer" }

$archive = Join-Path $project "dist/WOWSTraining-$Version-win64-distribution.zip"
$proof = Get-Content -LiteralPath (Join-Path $project "artifacts/redistributable-$Version/distribution-proof.json") -Raw | ConvertFrom-Json
if (-not ($proof.passed -and $proof.privacy_scan_passed -and $proof.version -eq $Version) -or
    (Get-FileHash -LiteralPath $archive).Hash -ne $proof.zip_sha256) {
    throw 'The Windows installer requires the verified clean distribution ZIP.'
}

$tempRoot = (Resolve-Path -LiteralPath ([System.IO.Path]::GetTempPath())).ProviderPath.TrimEnd('\') + '\'
$temporary = Join-Path $tempRoot ('wows-installer-staging-' + [guid]::NewGuid().ToString('N'))
[void][System.IO.Directory]::CreateDirectory($temporary)
try {
    Expand-Archive -LiteralPath $archive -DestinationPath $temporary
    $payload = Join-Path $temporary 'WOWSTraining'
    # Start menu and desktop shortcuts replace the portable launch script.
    Remove-Item -LiteralPath (Join-Path $payload '启动港口开发部.cmd')
    $readme = Join-Path $payload '开始使用.txt'
    $instructions = Get-Content -LiteralPath $readme -Raw -Encoding utf8
    $instructions = $instructions -replace '(?m)^适用系统为[^\r\n]+',
        '适用系统为 Windows 10 / 11 64 位。安装后可从开始菜单打开「WOWS 港口开发部」。选中桌面快捷方式后，也可从桌面启动。'
    Set-Content -LiteralPath $readme -Value $instructions -Encoding utf8 -NoNewline

    $recipe = Join-Path $project 'packaging/WOWSTraining.iss'
    & $compiler '-qp' "-o$output" "-DAppVersion=$Version" "-DPayloadRoot=$payload" $recipe
    if ($LASTEXITCODE -ne 0 -or -not (Test-Path -LiteralPath $installer -PathType Leaf)) {
        throw 'Installer compilation failed.'
    }
    Get-Item -LiteralPath $installer
}
finally {
    $resolved = (Resolve-Path -LiteralPath $temporary).ProviderPath
    if (-not $resolved.StartsWith($tempRoot, [StringComparison]::OrdinalIgnoreCase) -or
        (Split-Path -Leaf $resolved) -notmatch '^wows-installer-staging-[0-9a-f]{32}$' -or
        ((Get-Item -LiteralPath $resolved).Attributes -band [System.IO.FileAttributes]::ReparsePoint)) {
        throw 'Unexpected installer staging directory.'
    }
    Remove-Item -LiteralPath $resolved -Recurse -Force
}
