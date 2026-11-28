# Keeps a local Docker install of Ringent on the latest `main`.
#
# Every push to main builds ghcr.io/<owner>/ringent-{api,ui}:main
# (.github/workflows/docker-image.yml). This script, run every few minutes by
# Windows Task Scheduler, notices a new image, backs up the database, and
# restarts the stack on it. The API container runs database migrations on
# start (scripts/start_services_docker.sh), so schema changes apply by
# themselves. It also picks up changes to docker-compose.yaml on main.
#
# The install directory needs docker-compose.yaml, .env (RINGENT_TAG=main)
# and, optionally, docker-compose.override.yaml. Nothing is built locally.
#
# Install as a scheduled task (every 5 minutes, hidden):
#   powershell -ExecutionPolicy Bypass -File auto_update.ps1 -Install
# Run once by hand:
#   powershell -ExecutionPolicy Bypass -File auto_update.ps1

param(
    [string]$InstallDir = $PSScriptRoot,
    [string]$Repo = '',
    [string]$Branch = 'main',
    [int]$KeepBackups = 7,
    [switch]$Install
)

# Not 'Stop': Windows PowerShell turns any stderr output of a native command
# (docker's progress lines) into a terminating error. Exit codes are checked
# explicitly instead (Invoke-Native).
$ErrorActionPreference = 'Continue'
$TaskName = 'Ringent auto-update'
$Utf8NoBom = [System.Text.UTF8Encoding]::new($false)

if ($Install) {
    $script = Join-Path $InstallDir 'auto_update.ps1'
    $arguments = "-NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File `"$script`" -InstallDir `"$InstallDir`""
    if ($Repo) { $arguments += " -Repo `"$Repo`"" }
    $action = New-ScheduledTaskAction -Execute 'powershell.exe' -Argument $arguments -WorkingDirectory $InstallDir
    $trigger = New-ScheduledTaskTrigger -Once -At (Get-Date) -RepetitionInterval (New-TimeSpan -Minutes 5)
    $settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
        -MultipleInstances IgnoreNew -ExecutionTimeLimit (New-TimeSpan -Minutes 30) -StartWhenAvailable
    Register-ScheduledTask -TaskName $TaskName -Action $action -Trigger $trigger -Settings $settings `
        -Description 'Pulls new Ringent images from main and restarts the local stack.' -Force | Out-Null
    Write-Host "Installed scheduled task '$TaskName' (every 5 minutes)."
    exit 0
}

Set-Location $InstallDir
$logDir = Join-Path $InstallDir 'logs'
$backupDir = Join-Path $InstallDir 'backups'
New-Item -ItemType Directory -Force $logDir, $backupDir | Out-Null
$logFile = Join-Path $logDir 'auto_update.log'

function Write-Log([string]$Message) {
    $line = "$(Get-Date -Format 'yyyy-MM-dd HH:mm:ss') $Message"
    Add-Content -Path $logFile -Value $line -Encoding utf8
    Write-Host $line
}

function Invoke-Native([string]$What, [scriptblock]$Command) {
    $output = & $Command 2>&1 | Out-String
    if ($LASTEXITCODE -ne 0) { throw "$What failed (exit $LASTEXITCODE): $($output.Trim())" }
    return $output
}

function Get-EnvValue([string]$Key) {
    foreach ($line in [System.IO.File]::ReadLines((Join-Path $InstallDir '.env'))) {
        if ($line.StartsWith("$Key=")) { return $line.Substring($Key.Length + 1).Trim('"') }
    }
    return $null
}

# Keep the log small.
if ((Test-Path $logFile) -and (Get-Item $logFile).Length -gt 1MB) {
    Move-Item -Force $logFile "$logFile.1"
}

try {
    docker info *> $null
    if ($LASTEXITCODE -ne 0) { exit 0 }  # Docker isn't running; try next time.

    $registry = Get-EnvValue 'REGISTRY'
    if (-not $registry) { $registry = 'ghcr.io/eryon-ai' }
    $tag = Get-EnvValue 'RINGENT_TAG'
    if (-not $tag) { $tag = 'latest' }
    $images = @("$registry/ringent-api:$tag", "$registry/ringent-ui:$tag")

    # 1. docker-compose.yaml from the branch, if a repo checkout is given.
    $composeChanged = $false
    if ($Repo) {
        Invoke-Native 'git fetch' { git -C $Repo fetch -q origin $Branch } | Out-Null
        $latest = Invoke-Native 'git show' { git -C $Repo show "origin/${Branch}:docker-compose.yaml" }
        $latest = $latest.Replace("`r`n", "`n").TrimEnd() + "`n"
        $composePath = Join-Path $InstallDir 'docker-compose.yaml'
        $current = [System.IO.File]::ReadAllText($composePath).Replace("`r`n", "`n")
        if ($latest -ne $current) {
            Copy-Item -Force $composePath "$composePath.bak"
            [System.IO.File]::WriteAllText($composePath, $latest, $Utf8NoBom)
            docker compose --profile tunnel config -q 2>&1 | Out-Null
            if ($LASTEXITCODE -ne 0) {
                Copy-Item -Force "$composePath.bak" $composePath
                throw "docker-compose.yaml from origin/$Branch doesn't validate with this .env; kept the old one."
            }
            $composeChanged = $true
            Write-Log "docker-compose.yaml updated from origin/$Branch."
        }
    }

    # 2. New images?
    $before = $images | ForEach-Object { docker image inspect $_ --format '{{.Id}}' 2>$null }
    Invoke-Native 'docker compose pull' { docker compose pull -q api ui } | Out-Null
    $after = $images | ForEach-Object { docker image inspect $_ --format '{{.Id}}' 2>$null }
    $imagesChanged = ($before -join ',') -ne ($after -join ',')

    if (-not $imagesChanged -and -not $composeChanged) { exit 0 }

    $revision = docker image inspect $images[0] --format '{{index .Config.Labels "org.opencontainers.image.revision"}}' 2>$null
    Write-Log "Update found (images changed: $imagesChanged, compose changed: $composeChanged, revision: $revision)."

    # 3. Back up the database before migrations run.
    $stamp = Get-Date -Format 'yyyyMMdd-HHmmss'
    $dump = "pre-update-$stamp.dump"
    Invoke-Native 'pg_dump' { docker compose exec -T postgres pg_dump -U postgres -d postgres -Fc -f "/tmp/$dump" } | Out-Null
    Invoke-Native 'copy backup' { docker compose cp "postgres:/tmp/$dump" (Join-Path $backupDir $dump) } | Out-Null
    docker compose exec -T postgres rm -f "/tmp/$dump" *> $null
    Get-ChildItem $backupDir -Filter 'pre-update-*.dump' | Sort-Object Name -Descending |
        Select-Object -Skip $KeepBackups | Remove-Item -Force
    Write-Log "Database backed up to backups\$dump."

    # 4. Restart on the new images (migrations run as the API starts).
    Invoke-Native 'docker compose up' { docker compose --profile tunnel up -d } | Out-Null

    $healthy = $false
    for ($i = 0; $i -lt 36; $i++) {
        Start-Sleep -Seconds 5
        try {
            $health = Invoke-RestMethod -Uri 'http://localhost:8000/api/v1/health' -TimeoutSec 5
            if ($health.status -eq 'ok') { $healthy = $true; break }
        } catch { }
    }
    if ($healthy) {
        Write-Log 'Updated; API is healthy.'
    } else {
        $logs = docker compose logs --tail 40 api 2>&1 | Out-String
        Write-Log "Update applied but the API isn't healthy after 3 minutes. Restore with backups\$dump if needed. Last API logs:`n$logs"
    }
} catch {
    Write-Log "ERROR: $($_.Exception.Message)"
    exit 1
}
