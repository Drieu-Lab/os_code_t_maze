# dev_preflight.ps1 - set up and check a shell for work in the dev worktree.
#
# DOT-SOURCE it so the settings stay in your shell (note the leading ". "):
#
#     . .\host\dev_preflight.ps1               # start of a work package: tree must be clean
#     . .\host\dev_preflight.ps1 -AllowDirty   # a later shell, mid-package
#
# It sets the three isolation variables (see AGENTS.md "Working in the dev
# worktree"), puts the drieu_t_maze interpreter first on PATH, and stops with a
# clear message if any check fails. It changes no files. If PowerShell refuses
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

# 1. Never run against the live checkout: it lives on restructure-tmaze.
$branch = (git -C $repo rev-parse --abbrev-ref HEAD 2>$null)
if (-not $branch) { Fail "$repo is not a git checkout." }
if ($branch -eq "restructure-tmaze") {
    Fail "$repo is on restructure-tmaze, the LIVE training branch. Use the dev worktree."
}

# 2. Scratch copies must exist, or records edits / test bundles would go nowhere safe.
if (-not (Test-Path (Join-Path $resources ".git"))) { Fail "scratch records clone missing: $resources" }
if (-not (Test-Path $recordings)) { Fail "scratch recordings folder missing: $recordings" }

# 3. The three isolation variables, plus the env's interpreter first on PATH
#    (a plain 'python' on this PC can be a different Python).
$env:PYTHONPATH = Join-Path $repo "host"
$env:OS_CODE_T_MAZE_RESOURCES = $resources
$env:TMAZE_RECORDINGS_DIR = $recordings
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

# 6. A work package starts from a clean tree (AGENTS.md "Check the working tree").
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
Write-Host "  recordings: $recordings"
if ($dirty) { Write-Host "  tree:       has uncommitted changes (-AllowDirty)" }
