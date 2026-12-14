# commit-by-date.ps1  --  group files by LastWriteTime.Date, commit one day per commit
# Usage (from any directory):
#   powershell -ExecutionPolicy Bypass -File .\xlly-harness\scripts\commit-by-date.ps1
#   powershell -ExecutionPolicy Bypass -File .\xlly-harness\scripts\commit-by-date.ps1 -DryRun
#
# [2026-10-16 fix -- this script was moved into xlly-harness/scripts/]
# It used to derive $RepoRoot from the script's own directory (it lived at the USB root
# back then). The root now keeps only launch scripts + config, so it moved here.
# The old logic would point the repo root at xlly-harness/scripts and init/commit in the
# WRONG place. Now it asks git (rev-parse --show-toplevel) and falls back to walking up
# looking for .git -- correct no matter where the file sits.
# Also added -DryRun: print the groups and planned commits only, never commit.
#
# NOTE: keep this file ASCII-only. Windows PowerShell 5.1 reads a BOM-less .ps1 as ANSI,
# so CJK comments/strings here turn into mojibake and break parsing at runtime
# (hit exactly that while adding -DryRun).

param(
    [switch]$DryRun
)

$ErrorActionPreference = 'Continue'

$Here = Split-Path -Parent $MyInvocation.MyCommand.Path
# Take the TOPMOST ancestor that contains .git, NOT the nearest one:
# this USB tree has NESTED repos (root / xlly-harness / xlly-saas).
# This helper's job is the OUTERMOST (root) repo -- it used to live at the root.
# `git rev-parse` alone would stop at the inner xlly-harness repo and commit there. (hit it)
$RepoRoot = $null
$d = $Here
while ($d) {
    if (Test-Path (Join-Path $d '.git')) { $RepoRoot = $d }
    $parent = Split-Path -Parent $d
    if (-not $parent -or $parent -eq $d) { break }
    $d = $parent
}
if (-not $RepoRoot) {
    try {
        $RepoRoot = (& git -C "$Here" rev-parse --show-toplevel 2>$null | Select-Object -First 1)
    } catch { $RepoRoot = $null }
}
if (-not $RepoRoot) {
    Write-Host "[ERROR] git repo root not found: walked up from $Here, no .git" -ForegroundColor Red
    exit 1
}
Set-Location $RepoRoot

# CJK paths, two traps (both hit in this tree):
#   1) git quotes non-ASCII paths as octal escapes by default (core.quotepath=true)
#      -> `Test-Path` gets a bogus path and throws "Illegal characters in path".
#      Fixed by passing `-c core.quotepath=false` to the ls-files call below.
#   2) Windows PowerShell 5.1 decodes a native command's stdout as ANSI, so UTF-8
#      filenames come back as mojibake. Pin the console encoding for this run.
try { [Console]::OutputEncoding = New-Object System.Text.UTF8Encoding $false } catch { }

Write-Host "=== XLLY Git Date-Grouped Commit ===" -ForegroundColor Cyan
Write-Host "Repo: $RepoRoot"
if ($DryRun) { Write-Host "Mode: DRY RUN (print only, no commits)" -ForegroundColor Yellow }
Write-Host ""

# Step 1: init + config
if (-not (Test-Path '.git')) {
    Write-Host "[1/4] git init ..." -ForegroundColor Yellow
    & git init 2>&1 | Out-Null
    if ($LASTEXITCODE -ne 0) { throw "git init failed" }
} else {
    Write-Host "[1/4] .git exists, skip init" -ForegroundColor Gray
}
& git config user.name  "XLLY Dev" 2>&1 | Out-Null
& git config user.email "xilly-dev@local" 2>&1 | Out-Null

# Step 2: collect untracked files
Write-Host ""
Write-Host "[2/4] collecting untracked non-ignored files ..." -ForegroundColor Yellow

& git add .gitignore 2>&1 | Out-Null
$untracked = @(& git -c core.quotepath=false ls-files --others --exclude-standard 2>&1) | Where-Object { $_ -and ($_ -notmatch 'warning|fatal|error') }

if (-not $untracked -or $untracked.Count -eq 0) {
    Write-Host "Nothing to commit." -ForegroundColor Green
    & git log --oneline --decorate -20 2>&1 | Out-Null
    exit 0
}

Write-Host "    files to stage: $($untracked.Count)"

# Step 3: group by date string
Write-Host ""
Write-Host "[3/4] grouping by LastWriteTime (date only) ..." -ForegroundColor Yellow

$groups = @{}
foreach ($rel in $untracked) {
    $full = Join-Path $RepoRoot $rel
    if (-not (Test-Path $full -PathType Leaf)) { continue }
    $dt = (Get-Item $full).LastWriteTime
    $key = $dt.ToString('yyyy-MM-dd')
    if (-not $groups.ContainsKey($key)) { $groups[$key] = @() }
    $groups[$key] += $rel
}

$sortedKeys = $groups.Keys | Sort-Object
Write-Host "    date groups: $($sortedKeys.Count)"
foreach ($k in $sortedKeys) {
    Write-Host "      $k -> $($groups[$k].Count) files"
}

# Step 4: commit per day
Write-Host ""
if ($DryRun) {
    Write-Host "[4/4] DRY RUN -- no commits. Planned:" -ForegroundColor Yellow
    foreach ($k in $sortedKeys) {
        $n = $groups[$k].Count
        Write-Host "      $k  feat: $k snapshot ($n files)"
    }
    Write-Host ""
    Write-Host "(drop -DryRun to actually commit)" -ForegroundColor Gray
    exit 0
}
Write-Host "[4/4] committing day by day (oldest first) ..." -ForegroundColor Yellow

$commitCount = 0
foreach ($day in $sortedKeys) {
    $files = $groups[$day]
    Write-Host ""
    Write-Host "--- $day : staging $($files.Count) files ---" -ForegroundColor Cyan

    foreach ($f in $files) {
        & git add -- "$f" 2>&1 | Out-Null
    }

    $msg = "feat: $day snapshot ($($files.Count) files)"
    & git commit -m $msg 2>&1 | Out-Null
    if ($LASTEXITCODE -eq 0) {
        $commitCount++
        Write-Host "    committed OK" -ForegroundColor Green
    } else {
        Write-Host "    commit FAILED (exit $LASTEXITCODE)" -ForegroundColor Red
    }
}

Write-Host ""
Write-Host "==================================" -ForegroundColor Green
Write-Host "Done! $commitCount commits created." -ForegroundColor Green
Write-Host "==================================" -ForegroundColor Green
Write-Host ""
Write-Host "--- Recent 20 commits ---" -ForegroundColor Cyan
& git log --oneline --decorate -20
Write-Host ""
Write-Host "--- Status ---" -ForegroundColor Cyan
& git status --short
