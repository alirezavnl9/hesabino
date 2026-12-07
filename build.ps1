param(
    [switch]$Installer
)

$ErrorActionPreference = "Stop"
Set-Location -LiteralPath $PSScriptRoot

$version = "0.14.2"
$releaseDirectory = Join-Path $PSScriptRoot "dist\release\v$version\portable-build"
$portableDirectory = Join-Path $releaseDirectory "Hesabino"
$portableDataDirectory = Join-Path $portableDirectory "data"
if (Test-Path -LiteralPath $portableDataDirectory) {
    if (Get-ChildItem -LiteralPath $portableDataDirectory -Force) {
        throw "Portable data folder is not empty. Move user data out before packaging."
    }
}

python -c "import importlib.util,sys; sys.exit(0 if importlib.util.find_spec('PyInstaller') else 1)"
if ($LASTEXITCODE -ne 0) {
    python -m pip install -r requirements-build.txt
    if ($LASTEXITCODE -ne 0) {
        throw "Failed to install the PyInstaller build dependency."
    }
}

python -m PyInstaller `
    --noconfirm `
    --clean `
    --windowed `
    --onedir `
    --name Hesabino `
    --icon (Join-Path $PSScriptRoot "assets\hesabino.ico") `
    --add-data "$PSScriptRoot\assets\hesabino_logo.png;assets" `
    --distpath $releaseDirectory `
    --specpath (Join-Path $PSScriptRoot "build\pyinstaller") `
    --workpath (Join-Path $PSScriptRoot "build\pyinstaller") `
    (Join-Path $PSScriptRoot "app.py")
if ($LASTEXITCODE -ne 0) {
    throw "PyInstaller failed to build the portable application."
}

$portableDirectory = Join-Path $releaseDirectory "Hesabino"
New-Item -ItemType Directory -Force -Path (Join-Path $portableDirectory "data") | Out-Null
Set-Content -LiteralPath (Join-Path $portableDirectory "portable.flag") -Value "portable" -Encoding Ascii
$portableArchive = Join-Path $PSScriptRoot "dist\Hesabino-Portable-v$version.zip"
@'
import sys
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

source = Path(sys.argv[1])
destination = Path(sys.argv[2])
data_directory = source / "data"
if data_directory.exists() and any(data_directory.iterdir()):
    raise SystemExit("Portable data folder is not empty; refusing to package user data.")
with ZipFile(destination, "w", ZIP_DEFLATED, compresslevel=6) as archive:
    archive.writestr("data/", "")
    for item in source.rglob("*"):
        if item.is_file():
            archive.write(item, item.relative_to(source).as_posix())
'@ | python - $portableDirectory $portableArchive
if ($LASTEXITCODE -ne 0) {
    throw "Failed to create the portable archive."
}
Write-Host "Portable application: $portableDirectory"
Write-Host "Portable archive: $portableArchive"

if ($Installer) {
    $compiler = Get-Command ISCC.exe -ErrorAction SilentlyContinue
    $compilerPath = if ($compiler) { $compiler.Source } else { $null }
    if (-not $compilerPath) {
        $compilerCandidates = @(
            (Join-Path $env:LOCALAPPDATA "Programs\Inno Setup 6\ISCC.exe"),
            (Join-Path $env:ProgramFiles "Inno Setup 6\ISCC.exe"),
            (Join-Path ${env:ProgramFiles(x86)} "Inno Setup 6\ISCC.exe")
        )
        $compilerPath = $compilerCandidates |
            Where-Object { Test-Path -LiteralPath $_ } |
            Select-Object -First 1
    }
    if (-not $compilerPath) {
        throw "Inno Setup is not installed. Install it, then rerun build.ps1 -Installer."
    }
    & $compilerPath (Join-Path $PSScriptRoot "setup.iss")
    if ($LASTEXITCODE -ne 0) {
        throw "Inno Setup failed to build the Windows installer."
    }
    Write-Host "Installer output: dist\installer\HesabinoSetup-$version.exe"
}
