# Forgejo Runner on Windows

Source audit and live measurements dated 2026-12-29 against `forgejo-runner` tag `v13.3.0` (`141cae9`) and Forgejo `17.0.5` on GitHub's `windows-2025` runner (runs `52590291075` and `52591926076`). All REST paths below are relative to `/api/v1`.

## Minimal working path (Windows 11)

1. Install PowerShell 7 (`pwsh`), Git for Windows, and Node.js on the `PATH` of the Windows account that will run the runner.
   - **Without admin rights (standard corporate laptop):** Install PowerShell 7 per-user (`winget install --id Microsoft.PowerShell --scope user`, or extract the official PowerShell portable ZIP into `%LOCALAPPDATA%\Programs\PowerShell` and add it to User `PATH`), and install the .NET SDK via Microsoft's `dotnet-install.ps1` into `%LOCALAPPDATA%\Microsoft\dotnet`.
   - **With admin rights (multi-user or machine-wide):** `winget install --id Microsoft.PowerShell --source winget --installer-type wix` installs the machine-wide MSI on PowerShell 7.6.x (plain `winget install Microsoft.PowerShell` defaults to single-user MSIX since 7.6.0, which another account cannot see; starting with 7.7.0 Microsoft no longer ships an MSI).
   - **Why `shell: pwsh` beats `shell: bash` on Windows:** Windows always prepends System `PATH` ahead of User `PATH`, so a standard user without admin rights cannot move `Git\bin` ahead of `C:\Windows\System32` (where WSL's `bash.exe` rejects `C:/...` paths). Use `shell: pwsh` in Windows workflows, or prepend `Git\bin` inside `runner.envs` in `config.yaml` if a step requires `bash`.
2. Enable long paths for deep .NET / NuGet trees:
   ```powershell
   git config --global core.longpaths true
   ```
3. Obtain `forgejo-runner.exe` (build tag `v13.3.0` from upstream source or verify the community release SHA-256; details below).
4. Check `GET /version`, create the runner in Forgejo (UI or `POST /repos/{owner}/{repo}/actions/runners`), and place `url`, `uuid`, and `token` (or `token_url`) in `%LOCALAPPDATA%\forgejo-runner\config.yaml`. Remove any legacy `.runner` file when migrating.
5. Run once in the foreground (`forgejo-runner.exe daemon --config "$env:LOCALAPPDATA\forgejo-runner\config.yaml"`) and verify a smoke job passes.
6. Set up autostart at logon (Startup folder without admin, or Task Scheduler with admin; see below).

```yaml
# %LOCALAPPDATA%\forgejo-runner\config.yaml
log:
  level: info
  job_level: info

runner:
  capacity: 1
  timeout: 3h
  shutdown_timeout: 15m
  labels:
    - "windows:host"

cache:
  enabled: false          # avoids binding a random port on all interfaces (Windows Firewall prompt)

host:
  workdir_parent: ""      # optional short path such as C:\w if MAX_PATH becomes an issue

server:
  connections:
    forgejo:
      url: https://forgejo.example.com/
      uuid: 00000000-0000-0000-0000-000000000000
      token: 0000000000000000000000000000000000000000
```

## Source-verified facts (2026-12-29)

| Topic | Observed behavior | Source |
| --- | --- | --- |
| Support | Upstream supports and tests Linux. CI compiles `windows/amd64`, and `v13.3.0` release assets on `code.forgejo.org` publish `linux-amd64` and `linux-arm64` binaries without a Windows asset. | `README.md:25`; `.forgejo/workflows/test.yml:106`; `v13.3.0` release API |
| Build from source | Pure Go build at tag `v13.3.0` (`go.mod` asks for Go 1.26, so set `GOTOOLCHAIN=auto`; no patch needed, ~1 minute on `windows-2025`): `GOTOOLCHAIN=auto GOOS=windows GOARCH=amd64 CGO_ENABLED=0 go build -buildmode=exe -ldflags '-X "code.forgejo.org/forgejo/runner/v13/internal/pkg/ver.version=v13.3.0"' -o forgejo-runner.exe .` | `Makefile:38-41,73`; measured run `52591926076` |
| Community build | `Crown0815/Forgejo-runner-windows-builder` publishes `v13.3.0` for `amd64`, `arm64`, and `386` (2026-12-01), stating no source modifications (single maintainer). Upstream's `Windows` issue label links to it. SHA-256 of `windows-amd64`: `1650b9993bdcf6bacce7da0209ee7aa41472017c4ea4da6d1261645cec7b6ecd`. | GitHub release digest; `code.forgejo.org` label 365; measured parity in run `52591926076` |
| Registration (v15+) | UI (*Create new runner*) or `POST /repos/{owner}/{repo}/actions/runners` (also `POST /user/actions/runners`, `POST /orgs/{org}/actions/runners`, `POST /admin/actions/runners`) with `{"name": "..."}` returns `201 {id, uuid, token}` (source-read: repo scope requires the repo owner or site admin; a collaborator with admin gets `403`). Put `uuid` and `token` (or `token_url`) under `server.connections`; delete any legacy `.runner` file when migrating (source-read: `server.connections` and `.runner` cannot be used together). | Forgejo docs `admin/actions/registration`; Forgejo `17.0.5` source; Swagger `15.0.15`, `16.0.7`, `17.0.5` |
| Legacy registration | `forgejo-runner register`, `create-runner-file`, and `GET /repos/{owner}/{repo}/actions/runners/registration-token` are deprecated since Forgejo 15 / runner 13. Ask `GET /version` first: Forgejo 14.0.5 exposes `registration-token` without `POST .../actions/runners`; `server.connections` requires runner >= `12.7.0`. | `register.go:40`; `create-runner-file.go:95`; Swagger `14.0.5`; `git tag --contains 3dd8656` |
| Label syntax | `windows:host` (or `<name>:host`). Nothing may follow `host`: `host:host://-` exits `1` with `schema: host does not have arguments`. | `internal/pkg/labels/labels.go:57`; measured run `52591926076` |
| Docker requirement | Not required when every label uses `:host`. A workflow using `container:` without Docker fails with `failed to connect to the docker API at npipe`. | `daemon.go`, `configCheck`; measured run `52591926076` |
| Docker labels on Windows | Not a reliable path: Windows containers and Linux action containers on a Windows host runner have open bugs. Run Linux container jobs on a Linux runner (WSL2 or Linux host). | `Forgejo-runner-windows-builder` issues 19 and 22 (open 2026-12-29) |
| Podman (Linux/WSL2) | Podman `6.1.3` breaks `actions/checkout` (`path escapes from parent`); fixed in `6.1.4` and `5.8.9`. | `code.forgejo.org` runner issue 1770 |
| Default shell | Without `shell:`, a host job uses `pwsh` if found on `PATH`, otherwise `powershell` (5.1). It does not default to `bash`. | `step_run.go:229`; measured run `52591926076` |
| Supported shell names | `pwsh`, `powershell`, `cmd`, `python`, `node`, `bash`, `sh`. Custom strings execute without a `.ps1` extension, so `powershell -File {0}` fails. | `step_run.go:97-117,155-168`; issue 910 |
| Node.js | JavaScript actions (including `actions/checkout`) and `hashFiles()` invoke `node` from `PATH`, regardless of the Node version declared in an action's `runs.using`. | `action.go:191`; `expression.go:217`; measured run `52591926076` |
| Working directory | Defaults to `%USERPROFILE%\.cache\act`. Override with `host.workdir_parent` if deep solution paths hit `MAX_PATH`. | `config.go:534`; `git.go:534` |
| Isolation | None on `:host`. Any account with push rights to a connected repository executes commands as the runner's Windows account. On a workstation, register at repository scope rather than organization or admin scope. | Forgejo docs `admin/actions/configuration` ("Host") |
| Removed in v13 | `::set-output`, `::set-env`, and `::add-path` warn and do nothing. Use `$env:FORGEJO_OUTPUT`, `$env:FORGEJO_ENV`, and `$env:FORGEJO_PATH` (or the `GITHUB_*` equivalents). Invalid expressions and matrices fail the job. | Forgejo runner v13 release notes (2026-08) |

## Measured on native Windows (`windows-2025`, 2026-12-29)

Measured against Forgejo `17.0.5` (`linux-amd64` in WSL 1) with native Windows `forgejo-runner` `v13.3.0`, label `windows:host`, `server.connections` (`uuid` + `token_url`). Runs: `52590291075` (service/cancel) and `52591926076` (11 jobs and plain Windows).

### Works (green)

- Both the self-built binary (`CGO_ENABLED=0 go build`, Go 1.26) and the Crown0815 community build (`1650b999...b6ecd`) started cleanly and produced identical results across all 11 probe jobs.
- Shells: default `pwsh` 7, plus `powershell` 5.1, `cmd`, `bash` (Git Bash), and `python`. `GITHUB_ENV`, `GITHUB_PATH`, and `GITHUB_OUTPUT` worked under `pwsh`. `runner.os` resolved to `Windows`.
- Actions (all fetched from `data.forgejo.org`): `actions/checkout@v7`, local composite action, `forgejo/upload-artifact@v5` + `download-artifact@v7`, and `actions/cache@v5` save and restore.
- .NET workloads (`.NET SDK 11.0.101`): `dotnet new`/`build`/`run`, **WPF build**, **Blazor build**, and **MSTest run**.
- Cancelling a running job through the API terminated its child process within 2 s (via Windows job object, `cmdgroup_windows.go`).

### Surprises and failures (measured)

- **Multi-command steps fail on the last exit code alone:** In a single PowerShell step containing multiple native commands, a failing `dotnet test` (wrong switch) followed by a succeeding command left the **job green**. When `cmd /c exit 3` was followed by a PowerShell statement, the PowerShell line still ran and the job ended red. Put **one native command per step**, or add `if ($LASTEXITCODE) { exit $LASTEXITCODE }` after each native command.
- **`New-Service` / `sc.exe` fails:** Starting `forgejo-runner.exe` as a Windows service timed out (`The service did not respond to the start or control request in a timely fashion.`, state `Stopped`), because the binary has no `windows/svc` dispatcher.
- **`host:host://-` fails:** Daemon exited `1` with `malformed label "host:host://-": schema: host does not have arguments`.
- **`container:` without Docker fails:** Exited with `failed to connect to the docker API at npipe`.
- **Task Scheduler as `SYSTEM` (at startup, `ExecutionTimeLimit 0`):** Jobs ran (`whoami` = `nt authority\system`, `USERPROFILE` = `C:\Windows\system32\config\systemprofile`), meaning a user's `PATH`, NuGet cache, and Git settings were absent. `Stop-ScheduledTask` during a job terminated both the runner and its child process cleanly (job ended `failure`).
- **Not measured / open:** Running the Scheduled Task as a non-admin user, across a reboot, or on battery power was not measured on GitHub Actions (the hosted account is an administrator). Umlauts printed in job logs under `pwsh` 7 showed `"gr? dich"` in the probe output, which may have been altered by the probe's printing script (left open).

### Plain Windows matrix (PowerShell 5.1, `Restricted` policy, no `pwsh` / `node` / `python` / `Git\bin` on `PATH`)

| Probe job | Default plain Windows | With `runner.envs: PSExecutionPolicyPreference: RemoteSigned` |
| --- | --- | --- |
| Default shell (falls back to PowerShell 5.1) | Fails (`running scripts is disabled`) | Passes |
| `shell: cmd` | Passes | Passes |
| `shell: bash` | Fails | Fails (`System32\bash.exe` from WSL rejects `C:/...`; put `Git\bin` before `System32`) |
| `actions/checkout` | Fails (`Cannot find: node in PATH`) | Fails identically (`node` must be on `PATH`) |
| Umlaut (`ü`) in `run:` script | Not reached | Corrupted (`ü` arrives as two characters) |
| `GITHUB_OUTPUT` / `FORGEJO_OUTPUT` in 5.1 | Not reached | `>>` and `Out-File -Encoding utf8`: value empty, step stays green, **job ends red (`invalid format`)**. `Out-File -Encoding ascii`, `[IO.File]::AppendAllText`, and `cmd`'s `>>`: pass |

## Four traps with Windows PowerShell 5.1

Installing PowerShell 7 (`pwsh`) avoids all four issues below. If a machine remains on PowerShell 5.1:

1. **Execution policy blocks scripts:** The runner invokes `powershell -command . 'C:/.../0.ps1'`. Default client policy is `Restricted`. Set either `Set-ExecutionPolicy RemoteSigned -Scope CurrentUser` for the runner account or `PSExecutionPolicyPreference: RemoteSigned` under `runner.envs` in `config.yaml` (Process scope). A Group Policy overrides both.
2. **Non-ASCII characters in `run:` scripts:** The runner writes UTF-8 without BOM; PowerShell 5.1 reads BOM-less scripts using the ANSI code page (`ü` -> `Ã¼`).
3. **Redirection `>>` fails the job:** PowerShell 5.1 writes UTF-16LE for `>>`. The runner reads line-by-line bytes, leaves the value empty, keeps the step green, and fails the job at the end (`invalid format`).
4. **`Out-File -Encoding utf8 -Append` fails the job:** On an empty file, PowerShell 5.1 writes a UTF-8 BOM (`U+FEFF`). The runner does not strip it and fails the job at the end (`invalid format`).

Safe in both PowerShell 5.1 and PowerShell 7:

```powershell
[IO.File]::AppendAllText($env:FORGEJO_OUTPUT, "version=1.2.3`n")
```

## Firewall behavior

`cache.enabled` defaults to `true`, binding the internal cache server and proxy to all interfaces on random ports (`artifactcache/handler.go:93`, `cacheproxy/handler.go:100`). On Windows, that can trigger a Windows Defender Firewall prompt. Keep `cache.enabled: false` unless workflows actively use `actions/cache`.

## Running unattended on Windows

Because `New-Service` / `sc.exe` fails on `forgejo-runner.exe`, choose the logon autostart mechanism that matches your privileges:

### Option A: Without admin rights (standard Windows 11 user)

`Register-ScheduledTask -AtLogOn` writes to `C:\Windows\System32\Tasks` and fails with `Access is denied` (`0x80070005`) for non-admin accounts. Use your user Startup folder (`%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup`) or `HKCU:\Software\Microsoft\Windows\CurrentVersion\Run` instead:

```powershell
$dir     = "$env:LOCALAPPDATA\forgejo-runner"
$startup = Join-Path $env:APPDATA 'Microsoft\Windows\Start Menu\Programs\Startup\forgejo-runner.cmd'
$cmd     = "@echo off`r`nstart `"Forgejo Runner`" /min `"$dir\forgejo-runner.exe`" daemon --config `"$dir\config.yaml`"`r`n"
[IO.File]::WriteAllText($startup, $cmd, [System.Text.Encoding]::ASCII)
```

This runs under your own user account at logon (preserving your User `PATH`, `.nuget` cache, and Git config) without requiring elevation.

### Option B: With admin rights (Task Scheduler)

Run the task under your own user account at logon (not `SYSTEM`, which lacks user `PATH`, NuGet, and Git settings). Use `[Security.Principal.WindowsIdentity]::GetCurrent().Name` (Entra ID / Microsoft account safe) and set all four Task Scheduler flags explicitly, because defaults stop tasks after 72 hours and block battery execution:

```powershell
$dir      = "$env:LOCALAPPDATA\forgejo-runner"
$me       = [Security.Principal.WindowsIdentity]::GetCurrent().Name
$action   = New-ScheduledTaskAction -Execute "$dir\forgejo-runner.exe" -Argument "daemon --config `"$dir\config.yaml`"" -WorkingDirectory $dir
$trigger  = New-ScheduledTaskTrigger -AtLogOn -User $me
$settings = New-ScheduledTaskSettingsSet `
  -AllowStartIfOnBatteries `
  -DontStopIfGoingOnBatteries `
  -ExecutionTimeLimit ([TimeSpan]::Zero) `
  -RestartCount 3 `
  -RestartInterval (New-TimeSpan -Minutes 1)

Register-ScheduledTask -TaskName 'Forgejo Runner' -Action $action -Trigger $trigger -Settings $settings -Force
```

Notes on permissions and shutdown:

- Keep `config.yaml` (which stores the runner token) under `%LOCALAPPDATA%\forgejo-runner`, locked down to your user SID (`*<SID>:F`) and `SYSTEM` (`*S-1-5-18:F`), not under a root folder like `C:\runner` where `BUILTIN\Users` has read access by default (Microsoft Support 5142933).
- `runner.shutdown_timeout` defaults to `0` when omitted (`config.go:517`), cancelling active jobs immediately on `Ctrl+C`. Set `shutdown_timeout: 15m` (or `3h`) to allow graceful completion. `Stop-ScheduledTask` terminates both the runner and its active job child processes without waiting for `shutdown_timeout`.
