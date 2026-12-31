# Nhờ Codex review nhánh hiện tại so với main. Dùng: scripts\codex_review.ps1 [-Base main]
param([string]$Base = 'main')
$ErrorActionPreference = 'Stop'
codex exec review --base $Base
