<#
.SYNOPSIS
    Idempotent Windows setup helper for forgejo-runner (v13.3.0) with a native windows:host label.
.DESCRIPTION
    Prepares a SID-locked %LOCALAPPDATA%\forgejo-runner directory, checks prerequisites (pwsh, git, node, dotnet),
    optionally builds forgejo-runner.exe from upstream source or verifies a local binary digest,
    registers a runner via Forgejo's POST .../actions/runners API (v15+) without putting tokens in argv,
    writes config.yaml, and optionally installs either a non-admin Startup folder launcher (-InstallStartupLauncher)
    or an admin Task Scheduler entry (-InstallTask).
.NOTES
    Tokens are read from environment variables ($env:FORGEJO_TOKEN for registration, or
    $env:FORGEJO_RUNNER_TOKEN if supplying an existing runner token), never accepted as CLI arguments
    so they do not appear in process listings or shell history.
#>
[CmdletBinding()]
param(
    [string]$InstallDir = '',
    [string]$ForgejoUrl = $env:FORGEJO_URL,
    [ValidateSet('repo', 'user', 'org', 'admin')]
    [string]$Scope = 'repo',
    [string]$Owner = '',
    [string]$Repo = '',
    [string]$RunnerName = "$([Environment]::MachineName)-windows",
    [string[]]$Labels = @('windows:host'),
    [string]$RunnerUuid = $env:FORGEJO_RUNNER_UUID,
    [string]$BinaryPath = '',
    [string]$ExpectedSha256 = '',
    [switch]$BuildFromSource,
    [string]$RunnerTag = 'v13.3.0',
    [string]$WorkdirParent = '',
    [string]$ShutdownTimeout = '15m',
    [switch]$IncludePs51PolicyEnv,
    [switch]$RegisterAgain,
    [switch]$InstallStartupLauncher,
    [switch]$InstallTask,
    [string]$TaskName = 'Forgejo Runner',
    [switch]$DryRun
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'

function Test-CommandExists {
    param([Parameter(Mandatory)][string]$Name)
    return $null -ne (Get-Command $Name -ErrorAction SilentlyContinue)
}

function Assert-ValidLabels {
    param([Parameter(Mandatory)][string[]]$CandidateLabels)
    foreach ($label in $CandidateLabels) {
        if ($label -match ':host://') {
            throw "Invalid host label '$label'. forgejo-runner rejects arguments after ':host' (use e.g. 'windows:host')."
        }
        if ($label -notmatch '^[A-Za-z0-9._-]+:(host|docker://.+)$') {
            throw "Unexpected label format '$label'. Expected '<name>:host' (or '<name>:docker://<image>')."
        }
    }
}

function ConvertTo-YamlScalar {
    param([Parameter(Mandatory)][string]$Value)
    if ($Value -match '[\r\n\x00]') {
        throw 'Configuration value must not contain newlines or NUL characters.'
    }
    $escaped = $Value.Replace('\', '\\').Replace('"', '\"')
    return '"' + $escaped + '"'
}

function Lock-WindowsAcl {
    param(
        [Parameter(Mandatory)][string]$TargetPath,
        [switch]$Directory
    )
    if ($env:OS -ne 'Windows_NT' -or -not (Test-CommandExists 'icacls')) {
        return
    }
    # Use SIDs (*<UserSID> and *S-1-5-18 for SYSTEM) so Entra ID / Microsoft accounts work without Exit 1332,
    # and grant :F to the current user so re-runs and edits stay idempotent.
    $sid = [Security.Principal.WindowsIdentity]::GetCurrent().User.Value
    $perm = if ($Directory) { '(OI)(CI)F' } else { 'F' }
    & icacls $TargetPath /inheritance:r /grant:r "*${sid}:${perm}" "*S-1-5-18:${perm}" | Out-Null
    if ($LASTEXITCODE -ne 0) {
        throw "icacls failed to restrict permissions on $TargetPath (exit $LASTEXITCODE)"
    }
}

function Show-Prerequisites {
    Write-Host 'Checking prerequisites on PATH:' -ForegroundColor Cyan
    foreach ($tool in @('pwsh', 'git', 'node', 'dotnet')) {
        if (Test-CommandExists $tool) {
            Write-Host "  [ok] $tool -> $((Get-Command $tool).Source)" -ForegroundColor Green
        } else {
            Write-Host "  [warn] $tool not found on PATH" -ForegroundColor Yellow
        }
    }
    if ($BuildFromSource -and -not (Test-CommandExists 'go')) {
        if ($DryRun) {
            Write-Host '  [warn] go not found on PATH (required when running -BuildFromSource without -DryRun)' -ForegroundColor Yellow
        } else {
            throw 'go is required when -BuildFromSource is set.'
        }
    }
}

function Install-RunnerBinary {
    param([Parameter(Mandatory)][string]$TargetExe)

    if ($BuildFromSource) {
        if ($DryRun) {
            Write-Host "[dry-run] Would clone code.forgejo.org/forgejo/runner tag $RunnerTag and build $TargetExe" -ForegroundColor Yellow
            return
        }
        $tempDir = Join-Path ([IO.Path]::GetTempPath()) ("forgejo-runner-src-" + [Guid]::NewGuid().ToString('N'))
        try {
            Write-Host "[build] Cloning forgejo/runner $RunnerTag..." -ForegroundColor Cyan
            git clone --depth 1 --branch $RunnerTag 'https://code.forgejo.org/forgejo/runner.git' $tempDir
            if ($LASTEXITCODE -ne 0) { throw "git clone failed with exit $LASTEXITCODE" }

            $prevGoos = $env:GOOS
            $prevGoarch = $env:GOARCH
            $prevCgo = $env:CGO_ENABLED
            $prevToolchain = $env:GOTOOLCHAIN
            try {
                $env:GOOS = 'windows'
                $env:GOARCH = 'amd64'
                $env:CGO_ENABLED = '0'
                $env:GOTOOLCHAIN = 'auto'
                $major = if ($RunnerTag -match '^v?(\d+)\.') { "v$($Matches[1])" } else { 'v13' }
                $ldflags = "-X code.forgejo.org/forgejo/runner/$major/internal/pkg/ver.version=$RunnerTag"
                Push-Location $tempDir
                try {
                    go build -buildmode=exe -ldflags $ldflags -o $TargetExe .
                    if ($LASTEXITCODE -ne 0) { throw "go build failed with exit $LASTEXITCODE" }
                } finally {
                    Pop-Location
                }
            } finally {
                $env:GOOS = $prevGoos
                $env:GOARCH = $prevGoarch
                $env:CGO_ENABLED = $prevCgo
                $env:GOTOOLCHAIN = $prevToolchain
            }
            Write-Host "[ok] Built $TargetExe" -ForegroundColor Green
        } finally {
            if (Test-Path $tempDir) {
                Remove-Item -LiteralPath $tempDir -Recurse -Force -ErrorAction SilentlyContinue
            }
        }
        return
    }

    if ($BinaryPath) {
        if (-not (Test-Path -LiteralPath $BinaryPath)) {
            throw "BinaryPath not found: $BinaryPath"
        }
        if ($ExpectedSha256) {
            $actual = (Get-FileHash -LiteralPath $BinaryPath -Algorithm SHA256).Hash.ToLowerInvariant()
            if ($actual -ne $ExpectedSha256.ToLowerInvariant()) {
                throw "SHA-256 mismatch for $BinaryPath. Expected $ExpectedSha256, got $actual."
            }
            Write-Host "[ok] SHA-256 verified ($actual)" -ForegroundColor Green
        }
        if ($DryRun) {
            Write-Host "[dry-run] Would copy $BinaryPath -> $TargetExe" -ForegroundColor Yellow
            return
        }
        Copy-Item -LiteralPath $BinaryPath -Destination $TargetExe -Force
        Write-Host "[ok] Installed $TargetExe" -ForegroundColor Green
        return
    }

    if (Test-Path -LiteralPath $TargetExe) {
        Write-Host "[ok] Using existing binary $TargetExe" -ForegroundColor Green
    } else {
        Write-Host "[warn] $TargetExe not present yet. Pass -BuildFromSource or -BinaryPath <path>." -ForegroundColor Yellow
    }
}

function Register-RunnerViaApi {
    param(
        [Parameter(Mandatory)][string]$BaseUrl,
        [Parameter(Mandatory)][string]$Token
    )

    $base = $BaseUrl.TrimEnd('/')
    $endpoint = switch ($Scope) {
        'repo' {
            if (-not $Owner -or -not $Repo) { throw '-Owner and -Repo are required for -Scope repo.' }
            "$base/api/v1/repos/$Owner/$Repo/actions/runners"
        }
        'user'  { "$base/api/v1/user/actions/runners" }
        'org' {
            if (-not $Owner) { throw '-Owner (organization name) is required for -Scope org.' }
            "$base/api/v1/orgs/$Owner/actions/runners"
        }
        'admin' { "$base/api/v1/admin/actions/runners" }
    }

    if ($DryRun) {
        Write-Host "[dry-run] Would GET $base/api/v1/version and POST $endpoint with name '$RunnerName'" -ForegroundColor Yellow
        return @{ uuid = '00000000-0000-0000-0000-000000000000'; token = 'DRY_RUN_TOKEN' }
    }

    $headers = @{
        Authorization = "token $Token"
        Accept        = 'application/json'
    }

    $versionInfo = Invoke-RestMethod -Method Get -Uri "$base/api/v1/version" -Headers $headers
    $verProp = $versionInfo.PSObject.Properties['version']
    $verString = if ($verProp) { [string]$verProp.Value } else { '' }
    Write-Host "[ok] Forgejo instance version: $verString" -ForegroundColor Green
    if ($verString -match '^(\d+)\.' -and [int]$Matches[1] -lt 15) {
        throw "Forgejo $verString is below v15; POST .../actions/runners requires Forgejo 15+."
    }

    $body = @{ name = $RunnerName } | ConvertTo-Json -Compress
    $created = Invoke-RestMethod -Method Post -Uri $endpoint -Headers $headers -ContentType 'application/json' -Body $body
    $uuidProp = $created.PSObject.Properties['uuid']
    $tokenProp = $created.PSObject.Properties['token']
    $idProp = $created.PSObject.Properties['id']
    if (-not $uuidProp -or -not $uuidProp.Value -or -not $tokenProp -or -not $tokenProp.Value) {
        throw "Unexpected response from POST $endpoint (missing uuid or token)."
    }
    $idDisplay = if ($idProp) { [string]$idProp.Value } else { '?' }
    Write-Host "[ok] Registered runner '$RunnerName' (id=$idDisplay, uuid=$($uuidProp.Value))" -ForegroundColor Green
    return @{ uuid = [string]$uuidProp.Value; token = [string]$tokenProp.Value }
}

function Write-RunnerConfig {
    param(
        [Parameter(Mandatory)][string]$ConfigPath,
        [Parameter(Mandatory)][string]$BaseUrl,
        [Parameter(Mandatory)][string]$Uuid,
        [Parameter(Mandatory)][string]$RunnerToken
    )

    $legacyRunnerFile = Join-Path $InstallDir '.runner'
    if (Test-Path -LiteralPath $legacyRunnerFile) {
        throw "Legacy file '$legacyRunnerFile' exists. forgejo-runner cannot combine .runner with server.connections; back up or remove .runner first."
    }

    $labelLines = ($Labels | ForEach-Object { "    - $(ConvertTo-YamlScalar $_)" }) -join "`n"
    $envBlock = ''
    if ($IncludePs51PolicyEnv) {
        $envBlock = "  envs:`n    PSExecutionPolicyPreference: RemoteSigned`n"
    }
    $workdirYaml = if ($WorkdirParent) { ConvertTo-YamlScalar $WorkdirParent } else { '""' }
    $normalizedUrl = $BaseUrl.TrimEnd('/') + '/'

    $yaml = @"
log:
  level: info
  job_level: info

runner:
  capacity: 1
  timeout: 3h
  shutdown_timeout: $(ConvertTo-YamlScalar $ShutdownTimeout)
$envBlock  labels:
$labelLines

cache:
  enabled: false

host:
  workdir_parent: $workdirYaml

server:
  connections:
    forgejo:
      url: $(ConvertTo-YamlScalar $normalizedUrl)
      uuid: $(ConvertTo-YamlScalar $Uuid)
      token: $(ConvertTo-YamlScalar $RunnerToken)
"@

    if ($DryRun) {
        Write-Host "[dry-run] Would write $ConfigPath (token redacted)" -ForegroundColor Yellow
        return
    }

    $utf8NoBom = [System.Text.UTF8Encoding]::new($false)
    [IO.File]::WriteAllText($ConfigPath, $yaml, $utf8NoBom)
    Lock-WindowsAcl -TargetPath $ConfigPath
    Write-Host "[ok] Wrote $ConfigPath" -ForegroundColor Green
}

function Install-UserStartupLauncher {
    param(
        [Parameter(Mandatory)][string]$ExePath,
        [Parameter(Mandatory)][string]$ConfigPath
    )

    $appData = if ($env:APPDATA) { $env:APPDATA } else { Join-Path $HOME '.config' }
    $startupDir = Join-Path $appData 'Microsoft\Windows\Start Menu\Programs\Startup'
    $launcherPath = Join-Path $startupDir 'forgejo-runner.cmd'
    # cmd reads this file in the old code page of the console, so a user name with an umlaut must not stand in it.
    $exe, $config = $ExePath, $ConfigPath
    if ($env:LOCALAPPDATA) {
        $exe = $ExePath.Replace($env:LOCALAPPDATA, '%LOCALAPPDATA%')
        $config = $ConfigPath.Replace($env:LOCALAPPDATA, '%LOCALAPPDATA%')
    }
    if ("$exe$config" -match '[^\x20-\x7e]') {
        throw "The path $InstallDir holds letters that a .cmd file can't. Take an -InstallDir below %LOCALAPPDATA% or without them."
    }
    $cmdBody = "@echo off`r`nstart `"Forgejo Runner`" /min `"$exe`" daemon --config `"$config`"`r`n"

    if ($DryRun) {
        Write-Host "[dry-run] Would write non-admin Startup launcher $launcherPath" -ForegroundColor Yellow
        return
    }

    New-Item -ItemType Directory -Path $startupDir -Force | Out-Null
    [IO.File]::WriteAllText($launcherPath, $cmdBody, [System.Text.Encoding]::ASCII)
    Write-Host "[ok] Installed non-admin Startup launcher at $launcherPath" -ForegroundColor Green
}

function Register-RunnerScheduledTask {
    param(
        [Parameter(Mandatory)][string]$ExePath,
        [Parameter(Mandatory)][string]$ConfigPath
    )

    if ($DryRun) {
        Write-Host "[dry-run] Would register Scheduled Task '$TaskName' (requires admin) for $ExePath daemon --config `"$ConfigPath`"" -ForegroundColor Yellow
        return
    }

    $principalName = [Security.Principal.WindowsIdentity]::GetCurrent().Name
    $action = New-ScheduledTaskAction `
        -Execute $ExePath `
        -Argument "daemon --config `"$ConfigPath`"" `
        -WorkingDirectory $InstallDir
    $trigger = New-ScheduledTaskTrigger -AtLogOn -User $principalName
    $settings = New-ScheduledTaskSettingsSet `
        -AllowStartIfOnBatteries `
        -DontStopIfGoingOnBatteries `
        -ExecutionTimeLimit ([TimeSpan]::Zero) `
        -RestartCount 3 `
        -RestartInterval (New-TimeSpan -Minutes 1)

    try {
        Register-ScheduledTask -TaskName $TaskName -Action $action -Trigger $trigger -Settings $settings -Force | Out-Null
        Write-Host "[ok] Registered Scheduled Task '$TaskName' for $principalName (AtLogOn, battery-safe, no 72h limit)" -ForegroundColor Green
    } catch {
        throw "Register-ScheduledTask failed (typically requires administrator rights): $($_.Exception.Message). Re-run with -InstallStartupLauncher for non-admin user logon autostart."
    }
}

# --- Main ---

if (-not $InstallDir) {
    $baseDir = if ($env:LOCALAPPDATA) { $env:LOCALAPPDATA } else { Join-Path $HOME '.local/share' }
    $InstallDir = Join-Path $baseDir 'forgejo-runner'
}

Assert-ValidLabels -CandidateLabels $Labels
Show-Prerequisites

if (-not $DryRun) {
    New-Item -ItemType Directory -Path $InstallDir -Force | Out-Null
    # Lock the directory before creating config.yaml so secrets are never exposed even briefly (TOCTOU).
    Lock-WindowsAcl -TargetPath $InstallDir -Directory
}

$exePath = Join-Path $InstallDir 'forgejo-runner.exe'
$configPath = Join-Path $InstallDir 'config.yaml'

Install-RunnerBinary -TargetExe $exePath

if ((Test-Path -LiteralPath $configPath) -and -not $RegisterAgain) {
    # Each registration makes one more runner on the server, so a second run leaves the first one alone.
    Write-Host "[ok] Keeping $configPath. -RegisterAgain registers a new runner and writes it anew." -ForegroundColor Green
} elseif ($ForgejoUrl) {
    $resolvedUuid = $RunnerUuid
    $resolvedToken = $env:FORGEJO_RUNNER_TOKEN

    if (-not $resolvedUuid -or -not $resolvedToken) {
        if ($env:FORGEJO_TOKEN) {
            $reg = Register-RunnerViaApi -BaseUrl $ForgejoUrl -Token $env:FORGEJO_TOKEN
            $resolvedUuid = $reg.uuid
            $resolvedToken = $reg.token
        } elseif (-not $DryRun) {
            throw 'Provide either ($env:FORGEJO_RUNNER_UUID + $env:FORGEJO_RUNNER_TOKEN) for an existing runner or $env:FORGEJO_TOKEN to register a new one via API.'
        } else {
            $resolvedUuid = '00000000-0000-0000-0000-000000000000'
            $resolvedToken = 'DRY_RUN_TOKEN'
        }
    }

    Write-RunnerConfig -ConfigPath $configPath -BaseUrl $ForgejoUrl -Uuid $resolvedUuid -RunnerToken $resolvedToken
} else {
    Write-Host '[info] -ForgejoUrl not set; skipped registration and config.yaml generation.' -ForegroundColor Cyan
}

if ($InstallStartupLauncher) {
    Install-UserStartupLauncher -ExePath $exePath -ConfigPath $configPath
}

if ($InstallTask) {
    Register-RunnerScheduledTask -ExePath $exePath -ConfigPath $configPath
}

Write-Host ''
Write-Host 'Next steps:' -ForegroundColor Cyan
Write-Host "  1. Foreground smoke test: & `"$exePath`" daemon --config `"$configPath`""
Write-Host '  2. Once a test workflow passes, run again with -InstallStartupLauncher (no admin) or -InstallTask (admin).'
