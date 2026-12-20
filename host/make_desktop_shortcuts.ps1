# make_desktop_shortcuts.ps1 - create the shared profile chooser (ADR-0343)
# or the previous direct shortcuts on the current user's desktop.
#
#     .\host\make_desktop_shortcuts.ps1 -Launcher       # one T-maze shortcut
#     .\host\make_desktop_shortcuts.ps1 -Profile GY     # from the repo root
#     .\host\make_desktop_shortcuts.ps1 -Profile GY -Port COM5
#     .\host\make_desktop_shortcuts.ps1                 # shared folders, "No profile"
#     .\host\make_desktop_shortcuts.ps1 -RepoRoot C:\...\os_code_t_maze
#
# start_rig.bat needs the drieu_t_maze conda env already active (see
# docs/decisions/0004), so each shortcut runs conda's activate.bat first and then
# start_rig.bat / start_records.bat, from <repo>\host so that checkout's tmaze
# package is the one imported. With -Profile both launchers get
# "--profile <initials>" and the shortcut names end in "(<initials>)"; the
# launcher refuses to open until host\experimenter_profiles\<initials>.json is
# valid and the initials are in host\operators.json (docs/decisions/0319).
# Re-running replaces that set of shortcuts. If PowerShell refuses to run
# scripts, start it with: powershell -ExecutionPolicy Bypass

param(
    [Alias("Profile")]
    [string]$Initials = "",
    [string]$RepoRoot = (Split-Path -Parent $PSScriptRoot),
    [string]$CondaRoot = "C:\Users\Celine\anaconda3",
    [string]$CondaEnv = "drieu_t_maze",
    [string]$Port = "COM3",
    [string]$Desktop = [Environment]::GetFolderPath("Desktop"),
    [switch]$Launcher
)

$ErrorActionPreference = "Stop"

if ($Launcher -and $Initials) { throw "Choose the profile in the launcher, not with -Profile." }
if ($Port -notmatch '^COM[0-9]+$') { throw "Expected a COM port, e.g. COM3." }
if ($Initials -and $Initials -notmatch '^[A-Za-z0-9]+$') {
    throw "-Profile must be initials (letters and digits), got '$Initials'"
}

$RepoRoot = (Resolve-Path $RepoRoot).Path
$hostDir = Join-Path $RepoRoot "host"
$startRig = Join-Path $hostDir "start_rig.bat"
$startRecords = Join-Path $hostDir "start_records.bat"
$activate = Join-Path $CondaRoot "Scripts\activate.bat"

if (-not (Test-Path $startRig)) { throw "start_rig.bat not found: $startRig" }
if (-not (Test-Path $startRecords)) { throw "start_records.bat not found: $startRecords" }
if (-not (Test-Path $activate)) { throw "conda activate.bat not found: $activate" }
if (-not (Test-Path (Join-Path $CondaRoot "envs\$CondaEnv"))) { throw "conda env not found: $CondaEnv" }
if (-not (Test-Path $Desktop)) { throw "desktop folder not found: $Desktop" }

$branch = (git -C $RepoRoot rev-parse --abbrev-ref HEAD 2>$null)
if ($branch -ne "restructure-tmaze") {
    Write-Host "WARNING: $RepoRoot is on branch '$branch', not the live branch restructure-tmaze." -ForegroundColor Yellow
}

$profileArg = ""
$suffix = ""
if ($Initials) {
    $profileArg = " --profile $Initials"
    $suffix = " ($Initials)"
    $profileFile = Join-Path $hostDir "experimenter_profiles\$Initials.json"
    if (-not (Test-Path $profileFile)) {
        Write-Host "WARNING: $profileFile does not exist yet; both shortcuts will refuse to start until it does." -ForegroundColor Yellow
    }
}

$shell = New-Object -ComObject WScript.Shell

# cmd /c strips the outer pair of quotes, so the inner quoted paths survive.
# "|| pause" keeps the window open if activation or the program fails.
function New-Shortcut([string]$name, [string]$command, [int]$windowStyle, [string]$description) {
    $path = Join-Path $Desktop "$name.lnk"
    $lnk = $shell.CreateShortcut($path)
    $lnk.TargetPath = $env:ComSpec
    $lnk.Arguments = "/c `"`"$activate`" $CondaEnv && $command || pause`""
    $lnk.WorkingDirectory = $hostDir
    $lnk.WindowStyle = $windowStyle   # 1 = normal, 7 = minimized
    $lnk.Description = $description
    $lnk.Save()
    Write-Host "Created $path"
}

if ($Launcher) {
    if (-not (Test-Path (Join-Path $hostDir "tmaze\ui\launcher.py"))) {
        throw "This checkout has no T-maze launcher."
    }
    New-Shortcut "T-maze" "python -m tmaze.ui.launcher --port $Port" 1 `
        "Choose an experimenter profile, rig layout and applications"
    return
}

$who = if ($Initials) { "$Initials's profile" } else { "the shared folders (no profile)" }
New-Shortcut "T-maze Rig$suffix" "`"$startRig`"$profileArg $Port" 1 `
    "Start the T-maze rig (broker, Lick Tuner, Experiment Control) on $Port with $who"
New-Shortcut "T-maze Records Manager$suffix" "`"$startRecords`"$profileArg" 1 `
    "Open the T-maze Records Manager with $who"

Write-Host "Shortcuts point at $RepoRoot (branch $branch)."
