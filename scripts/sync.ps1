param(
    [string]$RepoPath = (Resolve-Path ".").Path,
    [string]$Remote = "<user>@<VPS_IP>",
    [string]$RemoteDir = "/opt/uredni-desky",
    [string]$RemoteCollectorDir = "",
    [string]$IdentityFile = "$HOME\.ssh\edesk_vps_ed25519",
    [string]$Python = ".\.venv\Scripts\python.exe",
    [string]$DatabasePath = ".\edesk.sqlite",
    [string]$ReportPath = ".\site\index.html"
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"
$env:PYTHONUTF8 = "1"

function Invoke-EdeskPython {
    param([Parameter(ValueFromRemainingArguments = $true)][string[]]$Arguments)
    & $Python @Arguments
    if ($LASTEXITCODE -ne 0) {
        throw "Python command failed with exit code $LASTEXITCODE"
    }
}

function Assert-PathInside {
    param(
        [Parameter(Mandatory = $true)][string]$ChildPath,
        [Parameter(Mandatory = $true)][string]$ParentPath,
        [Parameter(Mandatory = $true)][string]$Description
    )

    $fullChild = [System.IO.Path]::GetFullPath($ChildPath)
    $fullParent = [System.IO.Path]::GetFullPath($ParentPath).TrimEnd(
        [System.IO.Path]::DirectorySeparatorChar,
        [System.IO.Path]::AltDirectorySeparatorChar
    ) + [System.IO.Path]::DirectorySeparatorChar

    if (-not $fullChild.StartsWith($fullParent, [System.StringComparison]::OrdinalIgnoreCase)) {
        throw "$Description is outside expected parent: $fullChild"
    }

    return $fullChild
}

$tmp = $null

Push-Location $RepoPath
try {
    $repoRoot = (Resolve-Path ".").Path

    git fetch origin main
    if (-not (git status --porcelain --untracked-files=no)) {
        git pull --ff-only origin main
    } else {
        Write-Warning "Tracked local changes detected; skipping code pull."
    }

    if (-not (Test-Path -LiteralPath $Python)) {
        throw "Python environment not found: $Python"
    }

    if (-not (Test-Path -LiteralPath $IdentityFile)) {
        throw "SSH identity file not found: $IdentityFile"
    }

    if (-not $RemoteCollectorDir) {
        $RemoteCollectorDir = "$RemoteDir/collector/runs"
    }

    $tmp = Join-Path $env:TEMP ("edesk-collector-" + (Get-Date -Format "yyyyMMddHHmmss"))
    New-Item -ItemType Directory -Force -Path $tmp | Out-Null

    $remoteRuns = "$($Remote):$RemoteCollectorDir"
    & scp -i $IdentityFile -r $remoteRuns $tmp
    if ($LASTEXITCODE -ne 0) {
        throw "scp failed with exit code $LASTEXITCODE"
    }

    $remoteCollectorName = Split-Path -Leaf ($RemoteCollectorDir.TrimEnd([char[]]@('/')))
    if (-not $remoteCollectorName) {
        $remoteCollectorName = "runs"
    }
    $downloadedRuns = Join-Path $tmp $remoteCollectorName
    if (-not (Test-Path -LiteralPath $downloadedRuns)) {
        throw "Downloaded collector runs directory not found: $downloadedRuns"
    }

    foreach ($relativeDir in @("data\runs", "data\deltas", "data\state")) {
        $runtimeDir = Join-Path $repoRoot $relativeDir
        New-Item -ItemType Directory -Force -Path $runtimeDir | Out-Null
        $gitkeep = Join-Path $runtimeDir ".gitkeep"
        if (-not (Test-Path -LiteralPath $gitkeep)) {
            Set-Content -LiteralPath $gitkeep -Value "" -Encoding utf8
        }
    }

    $localRuns = Join-Path $repoRoot "data\runs"
    $localRunsFull = Assert-PathInside -ChildPath $localRuns -ParentPath $repoRoot -Description "Local runs path"
    $imported = 0
    foreach ($file in (Get-ChildItem -LiteralPath $downloadedRuns -File | Where-Object { $_.Extension -in @(".json", ".jsonl") })) {
        $destination = Join-Path $localRunsFull $file.Name
        if (-not (Test-Path -LiteralPath $destination)) {
            Copy-Item -LiteralPath $file.FullName -Destination $destination
            $imported++
        }
    }

    Invoke-EdeskPython -m edesk.ingest `
        --runs-dir data/runs `
        --state-dir data/state `
        --delta-dir data/deltas `
        --write-state

    Invoke-EdeskPython -m edesk.sync_local `
        --config config/sources.yaml `
        --data-dir data `
        --database $DatabasePath `
        --report $ReportPath

    Write-Host "Edesk data sync complete."
    Write-Host "Collector files imported: $imported"
    Write-Host "SQLite database rebuilt: $DatabasePath"
    Write-Host "Local HTML report rebuilt: $ReportPath"
}
finally {
    if ($tmp -and (Test-Path -LiteralPath $tmp)) {
        $tmpFull = Assert-PathInside -ChildPath $tmp -ParentPath $env:TEMP -Description "Temporary sync path"
        Remove-Item -LiteralPath $tmpFull -Recurse -Force
    }
    Pop-Location
}
