# make_desktop_shortcuts.ps1 - put "T-maze Rig" and "T-maze Records Manager"
# shortcuts on the current user's desktop.
#
#     .\host\make_desktop_shortcuts.ps1                 # from the repo root
#     .\host\make_desktop_shortcuts.ps1 -Port COM5
#     .\host\make_desktop_shortcuts.ps1 -RepoRoot C:\...\os_code_t_maze
#
# start_rig.bat needs the drieu_t_maze conda env already active (see
# docs/decisions/0004), so each shortcut runs conda's activate.bat first and then
# the program, from <repo>\host so that checkout's tmaze package is the one
# imported. Re-running replaces the two shortcuts. If PowerShell refuses to run
# scripts, start it with: powershell -ExecutionPolicy Bypass

param(
    [string]$RepoRoot = (Split-Path -Parent $PSScriptRoot),
    [string]$CondaRoot = "C:\Users\Celine\anaconda3",
    [string]$CondaEnv = "drieu_t_maze",
    [string]$Port = "COM3"
)

$ErrorActionPreference = "Stop"

$RepoRoot = (Resolve-Path $RepoRoot).Path
$hostDir = Join-Path $RepoRoot "host"
$startRig = Join-Path $hostDir "start_rig.bat"
$activate = Join-Path $CondaRoot "Scripts\activate.bat"

if (-not (Test-Path $startRig)) { throw "start_rig.bat not found: $startRig" }
if (-not (Test-Path $activate)) { throw "conda activate.bat not found: $activate" }
if (-not (Test-Path (Join-Path $CondaRoot "envs\$CondaEnv"))) { throw "conda env not found: $CondaEnv" }

$branch = (git -C $RepoRoot rev-parse --abbrev-ref HEAD 2>$null)
if ($branch -ne "restructure-tmaze") {
    Write-Host "WARNING: $RepoRoot is on branch '$branch', not the live branch restructure-tmaze." -ForegroundColor Yellow
}

$desktop = [Environment]::GetFolderPath("Desktop")
$shell = New-Object -ComObject WScript.Shell

# cmd /c strips the outer pair of quotes, so the inner quoted paths survive.
# "|| pause" keeps the window open if activation or the program fails.
function New-Shortcut([string]$name, [string]$command, [int]$windowStyle, [string]$description) {
    $path = Join-Path $desktop "$name.lnk"
    $lnk = $shell.CreateShortcut($path)
    $lnk.TargetPath = $env:ComSpec
    $lnk.Arguments = "/c `"`"$activate`" $CondaEnv && $command || pause`""
    $lnk.WorkingDirectory = $hostDir
    $lnk.WindowStyle = $windowStyle   # 1 = normal, 7 = minimized
    $lnk.Description = $description
    $lnk.Save()
    Write-Host "Created $path"
}

New-Shortcut "T-maze Rig" "`"$startRig`" $Port" 1 `
    "Start the T-maze rig (broker, Lick Tuner, Experiment Control) on $Port"
New-Shortcut "T-maze Records Manager" "python -m tmaze.ui.records_manager" 7 `
    "Open the T-maze Records Manager"

Write-Host "Shortcuts point at $RepoRoot (branch $branch)."
