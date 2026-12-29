---
name: forgejo-runner
description: Use when setting up, configuring, troubleshooting, or writing workflows for a Forgejo Actions runner on Windows (forgejo-runner v13.3.0, windows:host label, server.connections registration, config.yaml, non-admin Startup autostart or Task Scheduler, PowerShell 7 vs 5.1 traps) or authoring .forgejo/workflows/*.yml for C# and .NET on Windows (Blazor, ASP.NET Core, SDK-style or .NET Framework 4.8 WPF without Docker Desktop or paid tools). For Forgejo API calls, pull requests, reviews, runs, and job logs via forge.py, use the forgejo skill instead.
---

# Forgejo Runner on Windows (C# / .NET)

Checked and measured on 2026-12-29 against Forgejo `17.0.5` and `forgejo-runner` `v13.3.0` (`141cae9`) on `windows-2025`.

Use a native **Windows host runner** (`windows:host`) for Windows-bound workloads (WPF, `.NET Framework 4.8`, or local Windows `.NET`/Blazor CI without Docker Desktop). Linux container jobs belong on a Linux runner (such as WSL2 or a Linux VM), because `docker://` labels on a Windows runner remain broken upstream (builder issues 19 and 22, open as of 2026-12-29) and `container:` without Docker fails at `npipe`.

## Quick path on Windows 11 (works without admin rights for .NET 10/11)

1. **Install prerequisites** on the runner account's `PATH`: PowerShell 7 (`pwsh`, user-scope `winget` or portable ZIP without admin), Git for Windows (`git config --global core.longpaths true`), Node.js (required by `actions/checkout` and `hashFiles()`), and the .NET SDK (`dotnet-install.ps1` needs no admin; free Visual Studio Build Tools for `.NET Framework 4.8` WPF needs one-time admin).
2. **Obtain `forgejo-runner.exe`:** Upstream publishes Linux binaries without a Windows release asset. Either build tag `v13.3.0` from source (`CGO_ENABLED=0 GOTOOLCHAIN=auto go build`, Go 1.26, ~1 min; see `references/windows-runner.md`) or verify the community build SHA-256.
3. **Check server version and register (base path `/api/v1`):** Call `GET /version`. On Forgejo 15+, create the runner in the UI or via `POST /repos/{owner}/{repo}/actions/runners` (`{"name": "..."}` -> `201 {id, uuid, token}`), not deprecated `forgejo-runner register` or `registration-token`.
4. **Write `%LOCALAPPDATA%\forgejo-runner\config.yaml`** with `labels: ["windows:host"]`, `cache.enabled: false`, and `server.connections.<name>` (`url`, `uuid`, `token` or `token_url`). Delete any legacy `.runner` file when migrating. Avoid `C:\...` folders where `BUILTIN\Users` has read access.
5. **Prove it in the foreground first:** Run `forgejo-runner.exe daemon --config "$env:LOCALAPPDATA\forgejo-runner\config.yaml"` and trigger a smoke workflow.
6. **Run unattended at logon:** Without admin rights, place a launcher in `%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup` (or `HKCU:\...\Run`), because `Register-ScheduledTask -AtLogOn` fails with `Access is denied` for standard users. With admin rights, Task Scheduler under your own account (not `SYSTEM`) works; `sc.exe` / `New-Service` times out. Or use `scripts/setup-windows-runner.ps1` with `-DryRun` first.

## Traps measured on Windows

- **Multi-command steps hide failures:** A PowerShell step with multiple native commands fails based on the **last** exit code alone (measured: a failing `dotnet test` followed by a succeeding command turned the job green). Put **one native command per step**, or check `if ($LASTEXITCODE) { exit $LASTEXITCODE }` after each.
- **Label syntax:** Write `windows:host`. Appending arguments such as `host:host://-` exits `1` (`schema: host does not have arguments`).
- **System `PATH` precedes User `PATH`:** Without admin rights, a standard user cannot move `Git\bin` ahead of `C:\Windows\System32` (where WSL's `bash.exe` lives). Prefer `shell: pwsh` in Windows workflows, or prepend `Git\bin` in `runner.envs` if `bash` is required.
- **PowerShell 5.1:** Without `pwsh` on `PATH`, the runner falls back to PowerShell 5.1, where `Restricted` policy blocks scripts, UTF-8 without BOM garbles umlauts, and `>>` or `Out-File -Encoding utf8` into `FORGEJO_OUTPUT`/`GITHUB_OUTPUT` leaves the value empty and fails the job at the end (`invalid format`). Install PowerShell 7 or apply the mitigations in `references/windows-runner.md`.
- **Removed workflow commands (v13):** `::set-output`, `::set-env`, and `::add-path` warn and do nothing. Append to `$env:FORGEJO_OUTPUT`, `$env:FORGEJO_ENV`, and `$env:FORGEJO_PATH` using `[IO.File]::AppendAllText(...)`.
- **Firewall prompt:** `cache.enabled` defaults to `true` and binds all interfaces on a random port. Keep `cache.enabled: false` unless a workflow uses `actions/cache`; on a host runner, `%USERPROFILE%\.nuget\packages` persists between jobs.
- **MSBuild file locks:** Set `MSBUILDDISABLENODEREUSE: "1"` (and `-nr:false`) so persistent `MSBuild.exe` / `VBCSCompiler.exe` nodes do not lock `bin/` or `obj/` across runs.
- **No isolation on `:host`:** Anyone who can push a workflow runs commands as the runner's Windows account. Scope a workstation runner to a single trusted repository, not an organization.
- **Graceful stop:** Leaving `runner.shutdown_timeout` unset defaults to `0`, cancelling in-flight jobs immediately on `Ctrl+C`. Set `shutdown_timeout: 15m` (or `3h`) to wait for active jobs.

## Reference files and helper

- `references/windows-runner.md`: Binary provenance, `go build` flags, `config.yaml`, registration scopes, PowerShell 5.1 traps, non-admin Startup vs. Task Scheduler setup, and measured `windows-2025` probe results (2026-12-29).
- `references/dotnet-workflows.md`: Ready-to-use `.forgejo/workflows/*.yml` for pure C# Blazor / ASP.NET Core (`.NET 10`/`.NET 11`, MSTest/MTP), SDK-style WPF, `.NET Framework 4.8` WPF via MSBuild, and scoped builds for mixed legacy solutions.
- `scripts/setup-windows-runner.ps1`: Idempotent PowerShell helper to build or verify `forgejo-runner.exe`, register via API without passing tokens in `argv`, write a SID-locked `config.yaml`, and install a non-admin Startup launcher or admin Task Scheduler entry.
