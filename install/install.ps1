# 一键安装（Windows / PowerShell）
# 用法：在仓库目录里执行  powershell -ExecutionPolicy Bypass -File install\install.ps1
# 做什么：探测 node 与 lceda-pro 绝对路径 → 下载两个嘉立创官方 Skill → doctor 自检 → 生成 env.json
# 不做什么：不装 lceda-pro 客户端（必须用户自己安装并登录，GUI 授权无法脚本化）、不改工程、不写 registry。

$ErrorActionPreference = 'Stop'
$Repo = Split-Path -Parent $PSScriptRoot
$ToolsDir = Join-Path $Repo 'tools'
$EnvPath = Join-Path $Repo 'env.json'

Write-Host "== 1/4 探测工具路径 ==" -ForegroundColor Cyan

function Find-Exe {
    param([string[]]$Names, [string[]]$ExtraDirs)
    foreach ($n in $Names) {
        $cmd = Get-Command $n -ErrorAction SilentlyContinue
        if ($cmd) { return $cmd.Source }
    }
    # 只探测标准位置，不写死任何机器的绝对路径。
    $roots = @(
        "$env:ProgramFiles", "${env:ProgramFiles(x86)}", "$env:LOCALAPPDATA",
        "$env:USERPROFILE\.workbuddy\binaries\node\versions",
        "$env:USERPROFILE\AppData\Roaming\nvm"
    ) + $ExtraDirs
    foreach ($root in $roots) {
        if (-not $root -or -not (Test-Path $root)) { continue }
        foreach ($n in $Names) {
            $hit = Get-ChildItem -Path $root -Filter $n -Recurse -File -ErrorAction SilentlyContinue |
                   Select-Object -First 1
            if ($hit) { return $hit.FullName }
        }
    }
    return $null
}

# 允许用环境变量补充自定义安装位置（不写死在脚本里）
$extraRoots = @()
if ($env:LCEDA_PRO_DIR)  { $extraRoots += $env:LCEDA_PRO_DIR }
if ($env:NODE_EXE_DIR)   { $extraRoots += $env:NODE_EXE_DIR }

$nodeExe = Find-Exe -Names @('node.exe') -ExtraDirs $extraRoots
$cliExe  = Find-Exe -Names @('lceda-pro.exe', 'lceda-pro.cmd') -ExtraDirs $extraRoots

if (-not $nodeExe)  { Write-Warning "未找到 node.exe；请装 Node.js >=18 后重跑，或手动写 env.json" }
if (-not $cliExe)   { Write-Warning "未找到 lceda-pro；请安装嘉立创 EDA 专业版 >=4.1.116 并登录后重跑" }
Write-Host "node    : $nodeExe"
Write-Host "lceda   : $cliExe"

Write-Host "== 2/4 下载官方 Skill ==" -ForegroundColor Cyan
if (-not (Get-Command git -ErrorAction SilentlyContinue)) {
    Write-Warning "未找到 git，跳过官方 Skill 下载。请安装 git 后重跑，或手动把官方 Skill 放到 tools\\ 目录。"
} else {
if (-not (Test-Path $ToolsDir)) { New-Item -ItemType Directory -Path $ToolsDir | Out-Null }
$skills = @(
    @{ Name = 'easyeda-cli';    Url = 'https://github.com/easyeda/easyeda-cli-skill' },
    @{ Name = 'easyeda-eprj3';  Url = 'https://github.com/easyeda/easyeda-eprj3-skill' },
    @{ Name = 'easyeda-format'; Url = 'https://github.com/easyeda/easyeda-format-skill' }
)
$skillCommits = [ordered]@{}
$pinMap = @{}
foreach ($item in ($env:EASYEDA_SKILL_PINS -split '[;,]')) {
    if ($item -match '^([^=]+)=(.+)$') { $pinMap[$Matches[1]] = $Matches[2] }
}
foreach ($s in $skills) {
    $dst = Join-Path $ToolsDir $s.Name
    if (Test-Path (Join-Path $dst '.git')) {
        Write-Host "$($s.Name): 已存在，跳过"
    } else {
        Write-Host "$($s.Name): git clone $($s.Url)"
        git clone --depth 1 $s.Url $dst
        if ($LASTEXITCODE -ne 0) { Write-Warning "$($s.Name) 下载失败（网络？）；稍后手动放到 tools\$($s.Name)" }
    }
    $pin = if ($pinMap.ContainsKey($s.Name)) { $pinMap[$s.Name] } else { $env:EASYEDA_SKILL_COMMIT }
    if ($pin -and (Test-Path (Join-Path $dst '.git'))) {
        git -C $dst cat-file -e "$pin^{commit}" 2>$null
        if ($LASTEXITCODE -ne 0) { git -C $dst fetch --depth 1 origin $pin 2>$null | Out-Null }
        git -C $dst checkout -q $pin
        if ($LASTEXITCODE -ne 0) { Write-Warning "$($s.Name): 无法锁定到 $pin" }
    }
    $rev = (git -C $dst rev-parse HEAD 2>$null)
    if ($LASTEXITCODE -eq 0 -and $rev) {
        Write-Host "$($s.Name): commit $rev"
        $skillCommits[$s.Name] = $rev
    }
}
}  # /else（git 可用时）

Write-Host "== 3/4 doctor 自检 ==" -ForegroundColor Cyan
$doctorOk = $false
if ($cliExe) {
    # 捕获输出并校验关键字段，不把失败打印当成"自检通过"。
    $doctorOut = (& $cliExe doctor 2>&1 | Out-String)
    & $cliExe mode query
    if ($doctorOut -match '"ok"\s*:\s*true' -and $doctorOut -match '"connected"\s*:\s*true') {
        $doctorOk = $true
        Write-Host "doctor: ok=true / connected=true，客户端连接正常" -ForegroundColor Green
    } else {
        Write-Warning "doctor 未返回 ok/connected 均为 true，客户端可能未登录或版本不匹配。原始输出："
        Write-Host $doctorOut
        Write-Warning "请确保嘉立创 EDA 专业版已启动并登录，再重跑本脚本。"
    }
} else {
    Write-Warning "跳过 doctor：客户端未找到"
}

Write-Host "== 4/4 写 env.json ==" -ForegroundColor Cyan
$envObj = [ordered]@{
    node = $nodeExe
    client = $cliExe
    bridge = if ($nodeExe) { Join-Path $ToolsDir 'easyeda-eprj3\scripts\eda.js' } else { $null }
    skillsDir = $ToolsDir
    doctorOk = $doctorOk
    officialSkillCommits = $skillCommits
    generatedAt = (Get-Date).ToUniversalTime().ToString('o')
}
# PS 5.1 的 Set-Content -Encoding UTF8 会写 BOM，Python json.load 读 BOM 会崩
# （本仓库已被 BOM 坑过两次）。用 UTF8Encoding(false) 显式写无 BOM UTF-8。
$json = $envObj | ConvertTo-Json -Depth 4
[System.IO.File]::WriteAllText($EnvPath, $json, (New-Object System.Text.UTF8Encoding($false)))
Write-Host "已写入 $EnvPath（无 BOM UTF-8）"
Write-Host "下一步：按 README 第二层，把 skills/review/SKILL.md 加载进 DSH/WorkBuddy。install\install-skill.ps1 可自动复制。" -ForegroundColor Green
