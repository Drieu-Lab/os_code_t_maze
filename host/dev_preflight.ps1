# dev_preflight.ps1 - set up and check a shell for work in the dev worktree.
#
# DOT-SOURCE it so the settings stay in your shell (note the leading ". "):
#
#     . .\host\dev_preflight.ps1               # start of a work package: tree must be clean
#     . .\host\dev_preflight.ps1 -AllowDirty   # a later shell, mid-package
#
# It sets the isolation variables (see AGENTS.md "Working in the dev worktree"
# and docs/decisions/0259), puts the drieu_t_maze interpreter first on PATH, and
# stops with a clear message if any check fails. It changes no tracked files; it
# only creates the scratch derived-data folder if missing. If PowerShell refuses
# to run scripts, start it with: powershell -ExecutionPolicy Bypass

param(
    [switch]$AllowDirty,
    [string]$CondaEnv = "C:\Users\Celine\anaconda3\envs\drieu_t_maze"
)

function Fail([string]$why) {
    Write-Host "PREFLIGHT FAILED: $why" -ForegroundColor Red
    $global:LASTEXITCODE = 1
    throw "preflight failed"
}

$repo = Split-Path -Parent $PSScriptRoot
$scratch = Join-Path (Split-Path -Parent $repo) "_dev_scratch"
$resources = Join-Path $scratch "os_code_t_maze_resources"
$recordings = Join-Path $scratch "recordings"
$derivatives = Join-Path $scratch "derivatives"

# 1. Never run against the live checkout: it lives on restructure-tmaze.
$branch = (git -C $repo rev-parse --abbrev-ref HEAD 2>$null)
if (-not $branch) { Fail "$repo is not a git checkout." }
if ($branch -eq "restructure-tmaze") {
    Fail "$repo is on restructure-tmaze, the LIVE training branch. Use the dev worktree."
}

# 2. Scratch copies must exist, or records edits / test bundles would go nowhere safe.
if (-not (Test-Path (Join-Path $resources ".git"))) { Fail "scratch records clone missing: $resources" }
if (-not (Test-Path $recordings)) { Fail "scratch recordings folder missing: $recordings" }

# 3. The isolation variables, plus the env's interpreter first on PATH
#    (a plain 'python' on this PC can be a different Python). The tracked
#    host/recordings_roots.json and host/derivatives_root.json name the live Z:
#    folders, so the archive list is blanked (= no archives) and derived data
#    goes to scratch; OS_CODE_T_MAZE points the scratch records builders at this
#    worktree (docs/decisions/0259). The archive list is ";" (one empty entry),
#    not "": PowerShell deletes a variable set to "", which would bring Z: back.
$env:PYTHONPATH = Join-Path $repo "host"
$env:OS_CODE_T_MAZE_RESOURCES = $resources
$env:TMAZE_RECORDINGS_DIR = $recordings
$env:TMAZE_RECORDINGS_ARCHIVES = ";"
$env:TMAZE_DERIVATIVES_DIR = $derivatives
$env:OS_CODE_T_MAZE = $repo
# An experimenter profile names its own folders (docs/decisions/0319); the dev
# shell starts without one. The launchers' --profile sets it for their windows.
Remove-Item Env:TMAZE_EXPERIMENTER_PROFILE -ErrorAction SilentlyContinue
if (-not (Test-Path $derivatives)) { New-Item -ItemType Directory -Path $derivatives | Out-Null }
$python = Join-Path $CondaEnv "python.exe"
if (-not (Test-Path $python)) { Fail "conda env interpreter not found: $python" }
$envPaths = @($CondaEnv, (Join-Path $CondaEnv "Scripts"), (Join-Path $CondaEnv "Library\bin"))
$env:PATH = (($envPaths + ($env:PATH -split ";" | Where-Object { $_ -and ($envPaths -notcontains $_) })) -join ";")

# 4. tmaze must come from this worktree.
$tmazeFile = & $python -c "import tmaze; print(tmaze.__file__)" 2>$null
if (-not $tmazeFile -or -not $tmazeFile.StartsWith($repo, [System.StringComparison]::OrdinalIgnoreCase)) {
    Fail "tmaze resolves to '$tmazeFile', not inside $repo."
}

# 5. host/rig_prefs.json outranks TMAZE_RECORDINGS_DIR, so it must agree.
$prefs = Join-Path $repo "host\rig_prefs.json"
if (Test-Path $prefs) {
    $base = (Get-Content $prefs -Raw | ConvertFrom-Json).recordings_base
    if ($base -and ([System.IO.Path]::GetFullPath($base) -ne [System.IO.Path]::GetFullPath($recordings))) {
        Fail "host/rig_prefs.json recordings_base is '$base', not the scratch folder $recordings."
    }
}

# 6. Every location the tools would read or write must be in this worktree or
#    in _dev_scratch (catches a primary scan folder set in recordings_roots.json,
#    a variable that did not take, or a future setting nobody isolated).
$checkCode = "import sys; from tmaze import paths; from tmaze.core.records import animals; " +
    "locs = [('scan', p) for p in paths.phase3_recordings_roots()] + [('write', paths.phase3_recordings_root()), " +
    "('derived', paths.derivatives_root()), ('records', animals.resources_root())]; " +
    "print('\n'.join(n + ': ' + str(p) for n, p in paths.paths_outside(locs, sys.argv[1:])))"
$checkOut = & $python -c $checkCode $repo $scratch 2>&1
if ($LASTEXITCODE -ne 0) { Fail "could not resolve the tool locations:`n$($checkOut -join "`n")" }
# Only stdout lists locations; a stray warning on stderr must not read as one.
$outside = @($checkOut | Where-Object {
    $_ -isnot [System.Management.Automation.ErrorRecord] -and "$_".Trim() })
if ($outside.Count -gt 0) {
    Fail "these locations are outside the dev worktree and _dev_scratch:`n$($outside -join "`n")"
}

# 7. A work package starts from a clean tree (AGENTS.md "Check the working tree").
$dirty = git -C $repo status --porcelain
if ($dirty -and -not $AllowDirty) {
    Write-Host ($dirty -join "`n")
    Fail "the working tree is not clean (re-run with -AllowDirty only mid-package)."
}

Write-Host "PREFLIGHT OK" -ForegroundColor Green
Write-Host "  branch:     $branch"
Write-Host "  python:     $python"
Write-Host "  tmaze:      $tmazeFile"
Write-Host "  records:    $resources"
Write-Host "  recordings: $recordings (no archives)"
Write-Host "  derived:    $derivatives"
Write-Host "  code repo:  $repo (OS_CODE_T_MAZE)"
if ($dirty) { Write-Host "  tree:       has uncommitted changes (-AllowDirty)" }
