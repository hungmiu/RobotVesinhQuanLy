# Nho Codex review mot nhanh (so voi -Base), chay trong clone rieng cua reviewer de khong dung toi thu muc dang lam viec.
# Dung: scripts\codex_review.ps1 -Branch claude/T0-4 [-Base origin/main] [-Extra "yeu cau them"] [-CodexDir ...]
# Ket qua: docs/reviews/<ten-nhanh>.md trong thu muc review (khong sua code, khong merge).
param(
  [Parameter(Mandatory)][string]$Branch,
  [string]$Base = 'origin/main',
  [string]$Extra = '',
  [string]$CodexDir = 'D:\Works\QuanlyRobotVesinh\codex-review'
)
$ErrorActionPreference = 'Continue'
git -C $CodexDir fetch origin *> $null
if ($LASTEXITCODE -ne 0) { throw 'git fetch origin that bai' }
git -C $CodexDir checkout -q -B ("review/" + $Branch.Replace('/', '-')) "origin/$Branch" *> $null
if ($LASTEXITCODE -ne 0) { throw "Khong checkout duoc origin/$Branch" }
$out = Join-Path $CodexDir ("docs/reviews/" + $Branch.Replace("/", "-") + ".md")
New-Item -ItemType Directory -Force (Split-Path $out) | Out-Null
$prompt = "Review nhanh hien tai so voi $Base (git diff $Base...HEAD) theo AGENTS.md va docs/spec: dung UC, phan quyen 10 vai tro, nguoi lam khong tu duyet, test, bao mat. Chay pytest (cd backend) va npx vitest run (cd frontend) neu duoc. Liet ke BLOCKING va ADVISORY kem file:dong, chi bao loi da xac minh. Khong sua code. $Extra"
$ErrorActionPreference = 'Continue'
$OutputEncoding = [System.Text.UTF8Encoding]::new($false)
$prompt | & codex exec -C $CodexDir -s read-only -o $out -
if (-not (Test-Path $out)) { throw "Codex khong tao ket qua review ($out): kiem tra credit/dang nhap" }
Write-Host "Review xong: $out"
