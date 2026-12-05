# flash_due.ps1 - build (and optionally upload) the cue-guided-task firmware
# with its git commit stamped in, keeping every built binary.
#
#   .\firmware\flash_due.ps1 -CompileOnly                 # build + archive, no upload
#   .\firmware\flash_due.ps1 -Port COM3                   # build + archive + upload
#   .\firmware\flash_due.ps1 -Port COM3 -InputFile <bin>  # upload a saved build (rollback)
#
# The commit id goes in as a build flag (-DFW_GIT_SHA), so flashing never edits
# a tracked file; the Due then reports it in its VERSION line. "-dirty" is
# appended when firmware/ has uncommitted edits. Each build is kept under
# firmware/builds/<date>_<sha>/ (git-ignored) with a README holding its SHA-256
# and the command to re-flash it. A saved build is only a trusted rollback once
# a dummy 000 session has run on it; keep that one outside the checkout too. Upload needs the rig GUI and rig_broker closed
# (they hold the serial port). see docs/decisions/0247

param(
    [string]$Port,
    [switch]$CompileOnly,
    [string]$InputFile,
    [string]$OutDir = (Join-Path $PSScriptRoot "builds"),
    [string]$Fqbn = "arduino:sam:arduino_due_x_dbg"
)

$ErrorActionPreference = "Stop"
# Windows PowerShell 5.1 passes the \" below through verbatim; 7.3+ would
# re-escape it unless argument passing is set back to Legacy.
if ($PSVersionTable.PSVersion.Major -ge 7) { $PSNativeCommandArgumentPassing = "Legacy" }

function Fail([string]$why) {
    Write-Host "FLASH FAILED: $why" -ForegroundColor Red
    exit 1
}

$repo = Split-Path -Parent $PSScriptRoot
$sketch = Join-Path $PSScriptRoot "cue-guided-task"

# arduino-cli: on PATH, else the copy bundled with the Arduino IDE.
$cli = (Get-Command arduino-cli -ErrorAction SilentlyContinue).Source
if (-not $cli) {
    $bundled = Join-Path $env:LOCALAPPDATA "Programs\Arduino IDE\resources\app\lib\backend\resources\arduino-cli.exe"
    if (Test-Path $bundled) { $cli = $bundled }
}
if (-not $cli) { Fail "arduino-cli not found (install the Arduino IDE or put arduino-cli on PATH)." }

if (-not $CompileOnly -and -not $Port) { Fail "give -Port (e.g. COM3; 'arduino-cli board list' shows it) or use -CompileOnly." }
if ($CompileOnly -and $InputFile) { Fail "-CompileOnly and -InputFile don't go together." }

if ($InputFile) {
    if (-not (Test-Path $InputFile)) { Fail "no such file: $InputFile" }
    $bin = (Resolve-Path $InputFile).Path
} else {
    # ---- Build ----
    $sha = (git -C $repo rev-parse --short=7 HEAD).Trim()
    if (-not $sha) { Fail "could not read the git commit of $repo." }
    if (git -C $repo status --porcelain -- firmware) { $sha = "$sha-dirty" }

    $build = Join-Path $OutDir ("{0}_{1}" -f (Get-Date -Format "yyyyMMdd_HHmmss"), $sha)
    $shaFlag = '--build-property=compiler.cpp.extra_flags=-DFW_GIT_SHA=\"' + $sha + '\"'
    Write-Host "Building $sketch at $sha ..."
    & $cli compile --fqbn $Fqbn --output-dir $build $shaFlag $sketch
    if ($LASTEXITCODE -ne 0) { Fail "compile failed." }

    $bin = Join-Path $build "cue-guided-task.ino.bin"
    if (-not (Test-Path $bin)) { Fail "compile produced no $bin" }
    # The stamped id must be inside the binary, or VERSION would say "unknown".
    $text = [System.Text.Encoding]::ASCII.GetString([System.IO.File]::ReadAllBytes($bin))
    if (-not $text.Contains($sha)) { Fail "'$sha' is not in the binary: the FW_GIT_SHA flag did not reach the compiler." }

    $hash = (Get-FileHash $bin -Algorithm SHA256).Hash
    $cliVersion = (& $cli version) -join " "
    @(
        "cue-guided-task firmware built $(Get-Date -Format 'yyyy-MM-dd HH:mm') by firmware/flash_due.ps1",
        "",
        "Commit      $sha",
        "Board       $Fqbn",
        "Tool        $cliVersion",
        "Binary      cue-guided-task.ino.bin",
        "SHA-256     $hash",
        "",
        "VERSION reports: <ms>,VERSION,<proto>,$sha,<build time>",
        "",
        "Re-flash this build (rig GUI and rig_broker closed), from the repo root:",
        "  .\firmware\flash_due.ps1 -Port COM3 -InputFile `"$bin`""
    ) | Set-Content -Path (Join-Path $build "README.txt") -Encoding ASCII
    Write-Host "Built $bin"
    Write-Host "  SHA-256 $hash"
}

if ($CompileOnly) { exit 0 }

# ---- Upload ----
$rig = Get-CimInstance Win32_Process -Filter "Name like 'python%'" |
    Where-Object { $_.CommandLine -match "rig_broker|experiment_control" }
if ($rig) { Fail "close the rig GUI / rig_broker first (they hold the serial port): PID $($rig.ProcessId -join ', ')." }

$previous = Get-ChildItem $OutDir -Directory -ErrorAction SilentlyContinue |
    Where-Object { (Test-Path (Join-Path $_.FullName "cue-guided-task.ino.bin")) -and -not $bin.StartsWith($_.FullName) } |
    Sort-Object Name | Select-Object -Last 1
if ($previous) {
    Write-Host "Most recent other build (not necessarily what is on the Due, nor trusted):"
    Write-Host "  $(Join-Path $previous.FullName 'cue-guided-task.ino.bin')"
}
Write-Host "To roll back, re-run with -InputFile <a binary that has passed a dummy 000 session>." -ForegroundColor Yellow

Write-Host "Uploading $bin to $Port ..."
& $cli upload --fqbn $Fqbn -p $Port --input-file $bin
if ($LASTEXITCODE -ne 0) { Fail "upload failed. The Due may be half-flashed: re-run with a trusted -InputFile before the next session." }
Write-Host "UPLOAD OK. Next: start the rig and run a dummy 000 session; check its VERSION line." -ForegroundColor Green
