# Nho Codex review mot nhanh cua Claude (so voi origin/main), chay trong thu muc clone cua Codex.
# Dung: scripts\codex_review.ps1 -Branch claude/T0-4 [-CodexDir D:\Works\QuanlyRobotVesinh\codex]
# Ket qua luu o docs/reviews/<ten-nhanh>.md (khong tu merge, khong tu sua code cua Claude).
param(
  [Parameter(Mandatory)][string]$Branch,
  [string]$CodexDir = 'D:\Works\QuanlyRobotVesinh\codex'
)
$ErrorActionPreference = 'Continue'
git -C $CodexDir fetch origin *> $null
git -C $CodexDir checkout -q -B ("review/" + $Branch.Replace('/', '-')) "origin/$Branch" *> $null
if ($LASTEXITCODE -ne 0) { throw "Khong checkout duoc origin/$Branch" }
$out = Join-Path $CodexDir ("docs/reviews/" + $Branch.Replace("/", "-") + ".md")
New-Item -ItemType Directory -Force (Split-Path $out) | Out-Null
codex exec -C $CodexDir -s read-only -o $out "Review nhanh hien tai so voi origin/main theo AGENTS.md va docs/spec: dung UC, phan quyen 10 vai tro, nguoi lam khong tu duyet, test, bao mat. Liet ke BLOCKING va ADVISORY kem file:dong. Khong sua code."
if (-not (Test-Path $out)) { throw "Codex khong tao ket qua review ($out): kiem tra credit/dang nhap" }
Write-Host "Review xong: $out"
