# Fail if any proprietary / binary vendor file is about to be committed.
# Only repository source, docs, tests and the log excerpt fixture may be tracked.
$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
Push-Location $Root
try {
    $tracked = @(git ls-files)
    if ($LASTEXITCODE -ne 0) { throw "git ls-files failed (is this a git repository?)" }
    $forbidden = $tracked | Where-Object {
        $_ -match '\.(mvax|exe|zip|docx|dll|lib|msi|pdb|obj)$' -or
        $_ -match '^(official|tool|g|assets|flasher)/'
    }
    if ($forbidden) {
        Write-Host "Forbidden files are tracked by git:" -ForegroundColor Red
        $forbidden | ForEach-Object { Write-Host "  $_" }
        exit 1
    }
    Write-Host ("OK: {0} tracked files, none of them proprietary vendor binaries or firmware." -f $tracked.Count)
}
finally {
    Pop-Location
}
