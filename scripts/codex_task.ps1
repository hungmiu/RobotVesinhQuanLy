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
$ErrorActionPreference = 'Continue'   # git ghi thông báo ra stderr; kiểm tra bằng $LASTEXITCODE
git -C $CodexDir fetch origin *> $null
if ($LASTEXITCODE -ne 0) { throw 'git fetch origin that bai: khong tao nhanh tu base cu' }
git -C $CodexDir rev-parse --verify origin/main *> $null
$base = if ($LASTEXITCODE -eq 0) { 'origin/main' } else { 'main' }
git -C $CodexDir rev-parse --verify $branch *> $null
if ($LASTEXITCODE -eq 0) { git -C $CodexDir checkout -q $branch *> $null }
else { git -C $CodexDir checkout -q -b $branch $base *> $null }
if ($LASTEXITCODE -ne 0) { throw "Không chuyển được sang nhánh $branch" }
$ErrorActionPreference = 'Stop'
$log = Join-Path $CodexDir ".codex-runs\$TaskId.md"
New-Item -ItemType Directory -Force (Split-Path $log) | Out-Null
$full = "Đọc AGENTS.md, docs/COLLABORATION.md, docs/TASKS.md rồi thực hiện task $TaskId. Chỉ sửa file trong phạm vi sở hữu của Codex. Chạy test xanh, commit trên nhánh $branch, KHÔNG push main.`n`n$Prompt"
$cargs = @('exec','-C',$CodexDir,'-s','workspace-write','-o',$log)
if ($Model) { $cargs += @('-m',$Model) }
$cargs += $full
$ErrorActionPreference = 'Continue'
& codex @cargs
if (-not (Test-Path $log)) { throw "Codex không tạo báo cáo ($log): xem lỗi ở trên (hết credit / chưa đăng nhập?)" }
Write-Host "Xong. Nhánh: $branch  Thư mục: $CodexDir  Báo cáo: $log"
