# Build standalone Windows executables with PyInstaller:
#   release\RedmiSpeakerFlasher-GUI.exe   one-click GUI (windowed)
#   release\RedmiSpeakerFlasher-CLI.exe   CLI for humans and agents (console)
#   release\SHA256SUMS.txt            checksums for both
#
# Usage (from anywhere):
#   powershell -ExecutionPolicy Bypass -File packaging\build.ps1
#   powershell -ExecutionPolicy Bypass -File packaging\build.ps1 -SkipTests
#
# Requirements: Python 3.9+ with the package installed (`pip install -e .[dev] pyinstaller`).
param(
    [string]$Python = "python",
    [switch]$SkipTests,
    [switch]$SkipGui,
    [switch]$SkipCli
)

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
Push-Location $Root
try {
    if (-not $SkipTests) {
        Write-Host "== pytest =="
        & $Python -m pytest -q
        if ($LASTEXITCODE -ne 0) { throw "pytest failed" }
    }

    & $Python -m PyInstaller --version *> $null
    if ($LASTEXITCODE -ne 0) { throw "PyInstaller is not installed: $Python -m pip install pyinstaller" }

    $Release = Join-Path $Root "release"
    $Work = Join-Path $Root "build\pyinstaller"
    New-Item -ItemType Directory -Force -Path $Release | Out-Null
    New-Item -ItemType Directory -Force -Path $Work | Out-Null

    $Common = @(
        "--noconfirm", "--clean", "--onefile",
        "--paths", (Join-Path $Root "src"),
        "--distpath", $Release,
        "--workpath", $Work,
        "--specpath", $Work
    )

    if (-not $SkipGui) {
        Write-Host "== RedmiSpeakerFlasher-GUI.exe (GUI) =="
        & $Python -m PyInstaller @Common --windowed --name "RedmiSpeakerFlasher-GUI" `
            (Join-Path $Root "packaging\launcher_gui.py")
        if ($LASTEXITCODE -ne 0) { throw "PyInstaller (GUI) failed" }
    }

    if (-not $SkipCli) {
        Write-Host "== RedmiSpeakerFlasher-CLI.exe (CLI) =="
        & $Python -m PyInstaller @Common --console --name "RedmiSpeakerFlasher-CLI" `
            (Join-Path $Root "packaging\launcher_cli.py")
        if ($LASTEXITCODE -ne 0) { throw "PyInstaller (CLI) failed" }
    }

    $Sums = Join-Path $Release "SHA256SUMS.txt"
    $Lines = @()
    foreach ($Name in @("RedmiSpeakerFlasher-GUI.exe", "RedmiSpeakerFlasher-CLI.exe")) {
        $Path = Join-Path $Release $Name
        if (Test-Path $Path) {
            $Hash = (Get-FileHash -Algorithm SHA256 -Path $Path).Hash.ToLowerInvariant()
            $Lines += "$Hash  $Name"
            Write-Host ("{0}  {1}  ({2:N0} bytes)" -f $Hash, $Name, (Get-Item $Path).Length)
        }
    }
    if ($Lines.Count -gt 0) {
        Set-Content -Path $Sums -Value $Lines -Encoding ascii
    }
}
finally {
    Pop-Location
}
