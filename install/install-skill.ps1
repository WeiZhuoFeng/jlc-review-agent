# 把审查 Skill 复制到 WorkBuddy 用户级技能目录（Windows）
# 用法：powershell -ExecutionPolicy Bypass -File install\install-skill.ps1
# 说明：DSH 是否有启动自动扫描机制尚未确认；此脚本解决 WorkBuddy 侧的自动加载，
#       并生成一段 DSH 启动提示词供新窗口粘贴（避免每次口述）。

$ErrorActionPreference = 'Stop'
$Repo = Split-Path -Parent $PSScriptRoot
$Src = Join-Path $Repo 'skills\review'
$Dest = Join-Path $env:USERPROFILE '.workbuddy\skills\reviews'

Write-Host "源  : $Src"
Write-Host "目标: $Dest"
if (-not (Test-Path $Src)) { throw "找不到源目录 $Src" }
if (-not (Test-Path $Dest)) { New-Item -ItemType Directory -Path $Dest -Force | Out-Null }

Copy-Item -Path (Join-Path $Src 'SKILL.md') -Destination $Dest -Force
$refSrc = Join-Path $Src 'reference\api-names.md'
if (Test-Path $refSrc) {
    $refDst = Join-Path $Dest 'reference'
    if (-not (Test-Path $refDst)) { New-Item -ItemType Directory -Path $refDst -Force | Out-Null }
    Copy-Item -Path $refSrc -Destination $refDst -Force
}
Write-Host "已复制 SKILL.md 与 reference/api-names.md 到 $Dest" -ForegroundColor Green

# 写仓库指针：SKILL.md 的 scripts/ / rules/ / tests/ / .review/ 等相对路径
# 仍以仓库根为基准，不复制这些文件到技能目录（避免规则/schema 双重事实来源）。
$pointer = [ordered]@{
    repoRoot = $Repo
    note = 'SKILL.md 中的所有相对路径以此 repoRoot 为基准解析；rules/scripts/schema 不随技能目录复制。'
}
$pointerJson = $pointer | ConvertTo-Json -Depth 3
[System.IO.File]::WriteAllText((Join-Path $Dest '_repo-pointer.json'), $pointerJson, (New-Object System.Text.UTF8Encoding($false)))
Write-Host "已写入仓库指针 $Dest\\_repo-pointer.json" -ForegroundColor Green

$prompt = Join-Path $Repo 'install\START_PROMPT.txt'
$text = @'
请加载仓库 skills/review/SKILL.md（含 reference/api-names.md）作为审查 Skill，并说"按这个执行"。
之后我会给出工程路径，请按 inspect → plan → await_confirm → apply → verify 走；
到 await_confirm 必须停下等我本人批准，不得自行写入工程。
'@
[System.IO.File]::WriteAllText($prompt, $text, (New-Object System.Text.UTF8Encoding($false)))
Write-Host "DSH 新窗口启动提示词已写入：$prompt"
Write-Host "下一步（正式安装步骤）：python install/selftest.py --run-tests，输出 ok:true 才算装好。" -ForegroundColor Yellow
Write-Host "注意：DSH 是否自动扫描技能目录未确认；若未自动加载，请在新窗口粘贴 START_PROMPT.txt 的内容。" -ForegroundColor Yellow
