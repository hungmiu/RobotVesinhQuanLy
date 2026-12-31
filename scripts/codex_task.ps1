# Giao một task cho Codex, làm việc trong thư mục clone riêng của Codex, trên nhánh codex/<TaskId>.
# Dùng: scripts\codex_task.ps1 -TaskId P06 -Prompt "Triển khai phân hệ 06 theo docs/spec và docs/TASKS.md"
# Remote trong clone Codex: origin = GitHub, hub = clone của Claude (đồng bộ cục bộ khi chưa push GitHub).
param(
  [Parameter(Mandatory)][string]$TaskId,
  [Parameter(Mandatory)][string]$Prompt,
  [string]$Model,
  [string]$CodexDir = 'D:\Works\QuanlyRobotVesinh\codex'
)
$ErrorActionPreference = 'Stop'
$branch = "codex/$TaskId"
git -C $CodexDir fetch --all 2>$null
$base = if (git -C $CodexDir rev-parse --verify origin/main 2>$null) { 'origin/main' } else { 'hub/main' }
if (git -C $CodexDir rev-parse --verify $branch 2>$null) { git -C $CodexDir checkout $branch }
else { git -C $CodexDir checkout -b $branch $base }
$log = Join-Path $CodexDir ".codex-runs\$TaskId.md"
New-Item -ItemType Directory -Force (Split-Path $log) | Out-Null
$full = "Đọc AGENTS.md, docs/COLLABORATION.md, docs/TASKS.md rồi thực hiện task $TaskId. Chỉ sửa file trong phạm vi sở hữu của Codex. Chạy test xanh, commit trên nhánh $branch, KHÔNG push main.`n`n$Prompt"
$cargs = @('exec','-C',$CodexDir,'-s','workspace-write','-o',$log)
if ($Model) { $cargs += @('-m',$Model) }
$cargs += $full
& codex @cargs
Write-Host "Xong. Nhánh: $branch  Thư mục: $CodexDir  Báo cáo: $log"
