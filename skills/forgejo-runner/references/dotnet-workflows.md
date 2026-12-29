# C# / .NET Workflows for a Windows Forgejo Runner

Ready-to-copy workflows for `.forgejo/workflows/` targeting a native Windows host runner (`windows:host`). Everything here uses free tools (the .NET SDK and, for `.NET Framework 4.8` WPF, free Visual Studio Build Tools) with no Docker Desktop requirement.

## Host-runner hygiene for .NET on Windows

Put these environment variables at workflow level on a persistent `:host` runner:

```yaml
env:
  DOTNET_NOLOGO: "1"
  DOTNET_CLI_TELEMETRY_OPTOUT: "1"
  DOTNET_SKIP_FIRST_TIME_EXPERIENCE: "1"
  MSBUILDDISABLENODEREUSE: "1"
```

Why each matters on a Windows host runner:

- **One native command per step (measured 2026-12-29):** In a PowerShell step with multiple native commands, the runner checks the **last** exit code alone (a failing `dotnet test` followed by a succeeding command leaves the job green). Keep one native command per step, or write `if ($LASTEXITCODE) { exit $LASTEXITCODE }` after every native command.
- `MSBUILDDISABLENODEREUSE=1` (and `-nr:false` on `msbuild.exe`): stops MSBuild worker nodes from staying resident after a job and locking `.dll` files in `bin/` or `obj/` during the next checkout or clean.
- `-p:UseSharedCompilation=false` (optional): disables the persistent `VBCSCompiler.exe` server if you still observe intermittent file locks on `obj/` between consecutive runs.
- NuGet cache: `%USERPROFILE%\.nuget\packages` persists on the host runner across jobs without needing `actions/cache` (so `cache.enabled` in `config.yaml` can stay `false`).
- Default shell: set `defaults.run.shell: pwsh` when PowerShell 7 is installed so scripts run with UTF-8 encoding and `RemoteSigned` defaults.

## Forgejo 17.0.5 workflow differences from GitHub (source-read, 2026-12-29)

Items below were verified from Forgejo `17.0.5` source and documentation rather than separate runtime probes:

- **One workflow directory wins:** Forgejo reads the first existing directory of `.forgejo/workflows`, `.gitea/workflows`, `.github/workflows`. Creating `.forgejo/workflows` (even empty) causes Forgejo to ignore `.github/workflows`.
- **Short `uses:` defaults to `data.forgejo.org`:** `uses: actions/checkout@v7` fetches from `[actions].DEFAULT_ACTIONS_URL` (`https://data.forgejo.org`), not GitHub.
- **`permissions:` and job-level `continue-on-error` have no effect:** Forgejo 16+ prints a warning for `permissions:`; step-level `continue-on-error` works.
- **Auto-cancel on push:** Without a `concurrency` block, a newer push or pull-request update cancels an older in-flight run of the same workflow on that branch (so `cancelled` after a second push is expected). Use `concurrency: { cancel-in-progress: false }` on release/deploy workflows.
- **`FORGEJO_TOKEN` in a job-level `env:` is overwritten** with the automatic token (measured on runner 13.3.0, 2026-12-29). Set your own token in the `env:` of the step, or under another name.
- **Waiting-job timeout:** A job with no matching runner is cancelled after 24 h; a running job times out after 3 h (server defaults, configurable).

## 1. Pure C# Blazor + ASP.NET Core (.NET 10 / .NET 11)

Builds and tests a modern pure-C# solution (Blazor frontend, ASP.NET Core backend, data/domain libraries, and MSTest / Microsoft.Testing.Platform tests).

```yaml
# .forgejo/workflows/ci-dotnet.yml
name: CI (.NET Windows)

on:
  push:
    branches: [main]
  pull_request:
  workflow_dispatch:

env:
  DOTNET_NOLOGO: "1"
  DOTNET_CLI_TELEMETRY_OPTOUT: "1"
  DOTNET_SKIP_FIRST_TIME_EXPERIENCE: "1"
  MSBUILDDISABLENODEREUSE: "1"

defaults:
  run:
    shell: pwsh

jobs:
  build-and-test:
    runs-on: windows
    steps:
      - name: Checkout
        uses: actions/checkout@v7

      - name: Show toolchain
        run: dotnet --info

      - name: Restore
        run: dotnet restore MyApp.slnx

      - name: Build (Release)
        run: dotnet build MyApp.slnx --configuration Release --no-restore -nr:false

      - name: Test (MSTest / Microsoft.Testing.Platform)
        run: dotnet test --solution MyApp.slnx --configuration Release --no-build --report-trx --results-directory TestResults

      - name: Publish Blazor Web (smoke check)
        if: github.event_name == 'push' && github.ref == 'refs/heads/main'
        run: dotnet publish src/MyApp.Web/MyApp.Web.csproj --configuration Release --no-restore -nr:false -o artifacts/web
```

Notes:

- Replace `MyApp.slnx` with `MyApp.sln` if the repository uses a classic solution file.
- `dotnet test --solution ... --report-trx --results-directory ...` (verified on `.NET 11.0.101`, 2026-12-29) requires `"test": { "runner": "Microsoft.Testing.Platform" }` in `global.json` and `MSTest.Sdk` 4.x.
- For classic VSTest test projects (without Microsoft.Testing.Platform in `global.json`), use:
  ```powershell
  dotnet test MyApp.sln --configuration Release --no-build --logger "trx;LogFileName=results.trx" --results-directory TestResults
  ```
- To archive TRX test results, `forgejo/upload-artifact@v5` (and `download-artifact@v7`) from `data.forgejo.org` passed on Forgejo `17.0.5` + Runner `13.3.0` on `windows-2025` (2026-12-29).
- If `actions/checkout@v7` fails on an isolated internal Forgejo instance without internet access to `data.forgejo.org`, mirror the checkout action on your Forgejo server (`https://forgejo.example.com/actions/checkout@v7`) or configure `actions.DEFAULT_ACTIONS_URL` in Forgejo's `app.ini`.

## 2. SDK-style WPF on Windows (`.NET 8/9/10/11-windows`)

SDK-style WPF projects targeting `net10.0-windows` (or `net8.0-windows`) build directly with the free .NET SDK on a Windows host runner — no Visual Studio IDE license is needed.

```yaml
# .forgejo/workflows/ci-wpf-sdk.yml
name: CI (WPF SDK-style)

on:
  push:
    branches: [main]
  pull_request:
  workflow_dispatch:

env:
  DOTNET_NOLOGO: "1"
  DOTNET_CLI_TELEMETRY_OPTOUT: "1"
  DOTNET_SKIP_FIRST_TIME_EXPERIENCE: "1"
  MSBUILDDISABLENODEREUSE: "1"

defaults:
  run:
    shell: pwsh

jobs:
  wpf:
    runs-on: windows
    steps:
      - name: Checkout
        uses: actions/checkout@v7

      - name: Restore
        run: dotnet restore src/MyApp.Desktop/MyApp.Desktop.csproj

      - name: Build WPF (Release)
        run: dotnet build src/MyApp.Desktop/MyApp.Desktop.csproj --configuration Release --no-restore -nr:false

      - name: Test ViewModels (headless)
        run: dotnet test tests/MyApp.Desktop.Tests/MyApp.Desktop.Tests.csproj --configuration Release -nr:false
```

Tip for headless CI: keep business logic and ViewModels decoupled from `Application.Current` / `Dispatcher` so unit tests run cleanly in a non-interactive Task Scheduler session without needing an interactive desktop window.

## 3. Legacy `.NET Framework 4.8` WPF via MSBuild

Classic non-SDK `.NET Framework 4.8` WPF projects (`.csproj` with `ToolsVersion`, `packages.config`, or XAML markup compilation requiring full MSBuild) do not compile with `dotnet build` alone. Install the free **Visual Studio Build Tools** with the `.NET desktop build tools` workload (note: Build Tools requires a one-time administrator install, whereas `.NET 10/11` Blazor and SDK-style WPF run completely without admin rights) and locate `MSBuild.exe` via `vswhere.exe`.

```yaml
# .forgejo/workflows/ci-wpf-net48.yml
name: CI (WPF .NET Framework 4.8)

on:
  push:
    branches: [main]
  pull_request:
  workflow_dispatch:

env:
  MSBUILDDISABLENODEREUSE: "1"

defaults:
  run:
    shell: pwsh

jobs:
  wpf-net48:
    runs-on: windows
    steps:
      - name: Checkout
        uses: actions/checkout@v7

      - name: Locate MSBuild and build WPF
        run: |
          $vswhere = "${env:ProgramFiles(x86)}\Microsoft Visual Studio\Installer\vswhere.exe"
          if (-not (Test-Path $vswhere)) {
            throw "vswhere.exe not found at $vswhere. Install Visual Studio Build Tools with the .NET desktop build tools workload."
          }
          $msbuild = & $vswhere -latest -products * -requires Microsoft.Component.MSBuild -find 'MSBuild\**\Bin\MSBuild.exe' | Select-Object -First 1
          if (-not $msbuild) {
            throw "MSBuild.exe not found via vswhere."
          }
          Write-Host "Using MSBuild: $msbuild"
          & $msbuild src/Legacy.Wpf/Legacy.Wpf.csproj /t:Restore,Build /p:Configuration=Release /m /nr:false /p:UseSharedCompilation=false
          if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
```

Note on `packages.config`: if the legacy project uses `packages.config` instead of `<PackageReference>`, run `nuget.exe restore Legacy.sln` before calling `MSBuild.exe /t:Build`.

## 4. Mixed solutions with uncompilable legacy projects

When a repository contains both clean new projects (for example, Blazor / ASP.NET Core / Domain) and legacy WPF projects that cannot compile on CI (missing proprietary third-party packages or retired SDKs):

- Maintain a dedicated clean solution file (such as `Neuland.slnx`) or a solution filter (`.slnf`) that includes **only** the buildable projects, and pass that file to `dotnet restore` / `dotnet build` / `dotnet test`.
- Avoid a bare `dotnet build` with no solution or project argument in the repository root, which fails if multiple `.sln`/`.slnx` files exist or tries to compile broken legacy projects.
- Keep `on.push.paths` / `on.pull_request.paths` scoped to the active directories so edits to documentation or read-only inventory files do not trigger unnecessary builds.

## 5. Passing values between steps safely (PowerShell 5.1 & 7)

Runner v13 removed `::set-output`, `::set-env`, and `::add-path`. Write outputs and environment variables with `.NET` UTF-8 without BOM so the step works identically in `pwsh` and Windows PowerShell 5.1:

```powershell
# Export a step output
[IO.File]::AppendAllText($env:FORGEJO_OUTPUT, "package_version=0.2.0`n")

# Export a job environment variable
[IO.File]::AppendAllText($env:FORGEJO_ENV, "BUILD_STAMP=$(Get-Date -Format 'yyyyMMdd-HHmm')`n")

# Prepend a tool directory to PATH for subsequent steps
[IO.File]::AppendAllText($env:FORGEJO_PATH, "C:\tools\bin`n")
```
