param(
    [string]$PriorityCsv = "outputs/p4-priority.csv",
    [string]$Ledger = "outputs/sent_alerts_test.csv",
    [switch]$Send,
    [switch]$MarkSent
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"
$env:PYTHONUTF8 = "1"

function Import-DotEnv {
    param([string]$Path)
    if (-not (Test-Path $Path)) {
        return
    }
    Get-Content $Path | ForEach-Object {
        $line = $_.Trim()
        if (-not $line -or $line.StartsWith("#")) {
            return
        }
        $parts = $line.Split("=", 2)
        if ($parts.Count -ne 2) {
            return
        }
        $name = $parts[0].Trim()
        $value = $parts[1].Trim().Trim('"').Trim("'")
        if ($name) {
            [Environment]::SetEnvironmentVariable($name, $value, "Process")
        }
    }
}

function Test-EnvVar {
    param([string]$Name)
    $value = [Environment]::GetEnvironmentVariable($Name, "Process")
    if (-not $value) {
        $value = [Environment]::GetEnvironmentVariable($Name, "User")
    }
    if (-not $value) {
        $value = [Environment]::GetEnvironmentVariable($Name, "Machine")
    }
    return [bool]$value
}

function Invoke-EdeskPython {
    param([Parameter(ValueFromRemainingArguments = $true)][string[]]$Arguments)
    .\.venv\Scripts\python.exe @Arguments
    if ($LASTEXITCODE -ne 0) {
        throw "Python command failed with exit code $LASTEXITCODE"
    }
}

function Get-EmailProvider {
    $provider = [Environment]::GetEnvironmentVariable("EMAIL_PROVIDER", "Process")
    if (-not $provider) {
        $provider = [Environment]::GetEnvironmentVariable("EMAIL_PROVIDER", "User")
    }
    if (-not $provider) {
        $provider = [Environment]::GetEnvironmentVariable("EMAIL_PROVIDER", "Machine")
    }
    if (-not $provider) {
        return "postmark"
    }
    return $provider.ToLowerInvariant()
}

function Get-RequiredEnvVars {
    $required = @("ALERT_EMAIL_FROM", "ALERT_EMAIL_TO")
    $provider = Get-EmailProvider
    if ($provider -eq "postmark") {
        $required += "POSTMARK_API_TOKEN"
    }
    elseif ($provider -eq "smtp") {
        $required += "SMTP_HOST"
        if ((Test-EnvVar "SMTP_USERNAME") -or (Test-EnvVar "SMTP_PASSWORD")) {
            $required += @("SMTP_USERNAME", "SMTP_PASSWORD")
        }
    }
    else {
        throw "Unsupported EMAIL_PROVIDER: $provider"
    }
    return $required
}

Import-DotEnv ".env"

if (-not (Test-Path ".\.venv\Scripts\python.exe")) {
    throw "Missing .venv. Run: python -m venv .venv; .\.venv\Scripts\python -m pip install -e `".[dev]`""
}

if (-not (Test-Path $PriorityCsv)) {
    Write-Host "Priority CSV not found, generating current P4 priorities..."
    Invoke-EdeskPython -m edesk.collect --config config/sources.yaml --source-id p4 --output outputs/p4-notices.jsonl
    Invoke-EdeskPython -m edesk.priority --input outputs/p4-notices.jsonl --output $PriorityCsv
}

if ($Send) {
    $missing = @((Get-RequiredEnvVars) | Where-Object { -not (Test-EnvVar $_) })
    if ($missing.Count -gt 0) {
        throw "Missing required environment variables: $($missing -join ', ')"
    }
    Invoke-EdeskPython -m edesk.notify --priority-csv $PriorityCsv --ledger $Ledger --write-ledger
}
elseif ($MarkSent) {
    Invoke-EdeskPython -m edesk.notify --priority-csv $PriorityCsv --ledger $Ledger --mark-sent
}
else {
    Invoke-EdeskPython -m edesk.notify --priority-csv $PriorityCsv --ledger $Ledger --dry-run
}
