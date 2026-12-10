# =====================================================================
#  workspace backup / restore tool (project name = this folder's name)
#
#  NOTE: This file is intentionally ASCII-only.
#        Windows PowerShell 5.1 misreads UTF-8 files that have no BOM,
#        and the BOM is stripped in transit. ASCII avoids the problem.
#
#  USAGE
#    .\backup.ps1                        backup (tagged with current git commit)
#    .\backup.ps1 -Note "before build"   backup with a note
#    .\backup.ps1 -Version v1.3          set version manually
#    .\backup.ps1 -List                  list backups
#    .\backup.ps1 -Restore <folder>      roll back to that backup
#    .\backup.ps1 -Dest D:\backup\x      change backup location
#
#  DEFAULT LOCATION
#    %USERPROFILE%\Documents\<folder name>-backup
#
#  FOLDER NAME
#    <folder name>_2026-10-22_1030_a1b2c3d
#    (date + time + git commit, so same-day backups never collide)
# =====================================================================
param(
    [string]$Version,
    [string]$Note = '',
    [string]$Dest = '',
    [switch]$List,
    [string]$Restore
)

$ErrorActionPreference = 'Stop'

$Repo = $PSScriptRoot
if (-not $Repo) { $Repo = Split-Path -Parent $MyInvocation.MyCommand.Path }
$Proj = Split-Path -Leaf $Repo
if (-not $Dest) { $Dest = "$env:USERPROFILE\Documents\$Proj-backup" }

# Keys live in .env and every .env.* file. Keep them out of backup, list size, snapshot AND restore (restore is /MIR,
# so a missing exclude there would DELETE the live file). Only .env.example is kept (it is a template).
# prod.env.example does not match .env.* so it is kept too. robocopy cannot negate, so we list the
# actual file names found now and pass them to /XF - all three places use the same list.
function Get-SkipFiles([string[]]$Roots) {
    $n = @('.env')
    foreach ($r in $Roots) {
        if (-not (Test-Path $r)) { continue }
        $n += Get-ChildItem $r -Recurse -Force -File -Filter '.env.*' -ErrorAction SilentlyContinue |
              Where-Object { $_.Name -ne '.env.example' } | ForEach-Object { $_.Name }
    }
    return @($n | Select-Object -Unique)
}
$SkipFiles = Get-SkipFiles @($Repo)

# A backup folder inside the repo would copy itself forever. Block it.
if ($Dest.ToLower().StartsWith($Repo.ToLower())) {
    throw "Backup location must be OUTSIDE the repo. Given: $Dest"
}

function Get-DocVersion {
    # Tag with the current git commit so a snapshot maps back to history.
    # A new folder has no git (or no commit) yet: git writes to stderr, which would stop the script.
    try {
        $h = git -C $Repo rev-parse --short HEAD 2>$null
        if ($LASTEXITCODE -eq 0 -and $h) { return $h }
    } catch {}
    return 'nocommit'
}

function Show-Size([long]$b) {
    if ($b -ge 1MB) { return "$([math]::Round($b/1MB,1)) MB" }
    return "$([math]::Round($b/1KB,1)) KB"
}

# ------------------------------------------------------------ LIST
if ($List) {
    if (-not (Test-Path $Dest)) { Write-Host "No backups yet: $Dest"; exit 0 }
    $dirs = Get-ChildItem $Dest -Directory | Sort-Object Name -Descending
    if (-not $dirs) { Write-Host "No backups yet: $Dest"; exit 0 }

    $rows = foreach ($d in $dirs) {
        $mf   = Join-Path $d.FullName '_manifest.txt'
        $note = ''
        if (Test-Path $mf) {
            $hit = Select-String -Path $mf -Pattern '^Note\s*:\s*(.*)$' | Select-Object -First 1
            if ($hit) { $note = $hit.Matches[0].Groups[1].Value }
        }
        $sz = (Get-ChildItem $d.FullName -Recurse -Force -File | Measure-Object Length -Sum).Sum
        [pscustomobject]@{
            'Backup' = $d.Name
            'Size'   = (Show-Size $sz)
            'Note'   = $note
        }
    }
    $rows | Format-Table -AutoSize
    Write-Host "Location : $Dest"
    Write-Host "Restore  : .\backup.ps1 -Restore $($rows[0].Backup)"
    exit 0
}

# ------------------------------------------------------------ RESTORE
if ($Restore) {
    $srcDir = Join-Path $Dest $Restore
    if (-not (Test-Path $srcDir)) { throw "No such backup: $srcDir" }

    Write-Host ''
    Write-Host '  RESTORE' -ForegroundColor Yellow
    Write-Host "  from : $Restore"
    Write-Host "  to   : $Repo"
    Write-Host '  The repo will be made identical to that backup.' -ForegroundColor Yellow
    Write-Host '  Files not present in the backup will be DELETED.' -ForegroundColor Yellow
    $ans = Read-Host '  Type yes to proceed'
    if ($ans -ne 'yes') { Write-Host '  Cancelled.'; exit 0 }

    # Snapshot current state first, so the restore itself can be undone.
    $stamp  = Get-Date -Format 'yyyy-MM-dd_HHmm'
    $safety = Join-Path $Dest "${Proj}_${stamp}_before-restore"
    Write-Host "  Snapshotting current state: $(Split-Path -Leaf $safety)"
    robocopy $Repo $safety /E /XF $SkipFiles /NFL /NDL /NJH /NJS /nc /ns /np | Out-Null
    if ($LASTEXITCODE -ge 8) { throw "Snapshot failed (robocopy $LASTEXITCODE)" }

    $SkipFiles = @($SkipFiles + (Get-SkipFiles @($srcDir)) | Select-Object -Unique)
    robocopy $srcDir $Repo /MIR /XF '_manifest.txt' $SkipFiles /NFL /NDL /NJH /NJS /nc /ns /np | Out-Null
    if ($LASTEXITCODE -ge 8) { throw "Restore failed (robocopy $LASTEXITCODE)" }

    Write-Host ''
    Write-Host "  Restored: $Restore" -ForegroundColor Green
    Write-Host "  Pre-restore state saved as: $(Split-Path -Leaf $safety)"
    Write-Host ''
    exit 0
}

# ------------------------------------------------------------ BACKUP
if (-not $Version) { $Version = Get-DocVersion }
$stamp  = Get-Date -Format 'yyyy-MM-dd_HHmm'
$name   = "${Proj}_${stamp}_${Version}"
$target = Join-Path $Dest $name

if (Test-Path $target) { throw "Backup already exists: $name" }
New-Item -ItemType Directory -Path $target -Force | Out-Null

Write-Host ''
Write-Host "  Backup : $name"
Write-Host "  Dest   : $Dest"

# robocopy copies hidden folders (.git_disabled) that Copy-Item would skip.
robocopy $Repo $target /E /XD .venv node_modules __pycache__ .pytest_cache /XF $SkipFiles /NFL /NDL /NJH /NJS /nc /ns /np | Out-Null
if ($LASTEXITCODE -ge 8) { throw "Backup failed (robocopy $LASTEXITCODE)" }

# ---- manifest: what was captured, and whether it is intact ----
$files = Get-ChildItem $target -Recurse -Force -File |
         Where-Object { $_.FullName -notmatch '\\\.git' }
$total = (Get-ChildItem $target -Recurse -Force -File | Measure-Object Length -Sum).Sum

$mf = New-Object System.Text.StringBuilder
[void]$mf.AppendLine("=== $Proj backup ===")
[void]$mf.AppendLine("Name    : $name")
[void]$mf.AppendLine("Date    : $(Get-Date -Format 'yyyy-MM-dd HH:mm:ss')")
[void]$mf.AppendLine("Version : $Version")
[void]$mf.AppendLine("Source  : $Repo")
[void]$mf.AppendLine("Note    : $Note")
[void]$mf.AppendLine("Size    : $(Show-Size $total)")
[void]$mf.AppendLine('')
[void]$mf.AppendLine('--- files (git internals excluded) ---')
foreach ($f in ($files | Sort-Object FullName)) {
    $rel  = $f.FullName.Substring($target.Length + 1)
    $hash = (Get-FileHash -LiteralPath $f.FullName -Algorithm SHA256).Hash.Substring(0, 12)
    [void]$mf.AppendLine(('{0,-46} {1,10}  {2}' -f $rel, $f.Length, $hash))
}
[System.IO.File]::WriteAllText(
    (Join-Path $target '_manifest.txt'),
    $mf.ToString(),
    (New-Object System.Text.UTF8Encoding $true))

Write-Host "  Files  : $($files.Count) (git internals excluded) - $(Show-Size $total)"
if ($Note) { Write-Host "  Note   : $Note" }
Write-Host ''
Write-Host '  Done.' -ForegroundColor Green
Write-Host "  List    : .\backup.ps1 -List"
Write-Host "  Restore : .\backup.ps1 -Restore $name"
Write-Host ''
