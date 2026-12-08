# if Studio AI 智能创作 Codex 插件一键安装（Windows PowerShell 5.1+）
#
# 安装来源：GitHub 分发源 thx/if-studio-ai-creation（marketplace 名 if-studio，插件 if-studio-ai-creation@if-studio）
# 在「Windows PowerShell」里执行；建议右键「以管理员身份运行」，否则 winget 装 git 可能失败。
#
# 可选参数与变量：
#   .\install.ps1 -DryRun              只检测不改动
#   .\install.ps1 -Repo <owner/name>  换仓库（默认 thx/if-studio-ai-creation）
#   .\install.ps1 -Pin v1.0.0   把分发源钉在某个版本 tag 上
param(
    [string]$Repo = 'thx/if-studio-ai-creation',
    [string]$Pin = '',
    [switch]$DryRun
)
$ErrorActionPreference = 'Stop'
$PluginName = 'if-studio-ai-creation'
$MpName = 'if-studio'
$PluginDisplay = 'if Studio AI 智能创作'
$Version = '1.0.0'

function Log($m) { Write-Host "==> $m" -ForegroundColor Magenta }
function Ok($m)  { Write-Host "  ✓" -ForegroundColor Green -NoNewline; Write-Host " $m" }
function Warn($m){ Write-Host "  ! $m" -ForegroundColor Yellow }
function Die($m) { Write-Host "✗ $m" -ForegroundColor Red; exit 1 }
function Hint($m){ Write-Host "  $m" }

function Brand-Header {
    Write-Host ''
    Write-Host ' ██╗ ███████╗   ████████╗ ████████╗ ██╗   ██╗ ███████╗  ██╗  ██████╗ ' -ForegroundColor DarkYellow
    Write-Host '███║ ██╔════╝   ██╔═════╝ ╚══██╔══╝ ██║   ██║ ██╔════╝ ███║ ██╔═══██╗' -ForegroundColor Red
    Write-Host '╚██║ █████╗     ╚██████╗     ██║    ██║   ██║ ██║  ███╗ ╚██║ ██║   ██║' -ForegroundColor Magenta
    Write-Host ' ██║ ██╔══╝     ╚════██║     ██║    ██║   ██║ ██║   ██║  ██║ ██║   ██║' -ForegroundColor Magenta
    Write-Host ' ██║ ██║        ███████╔╝    ██║    ╚██████╔╝ ╚██████╔╝  ██║ ╚██████╔╝' -ForegroundColor DarkMagenta
    Write-Host ' ╚═╝ ╚═╝        ╚══════╝     ╚═╝     ╚═════╝   ╚═════╝   ╚═╝   ╚═════╝ ' -ForegroundColor DarkMagenta
    Write-Host '  powered by iconfont   灵感皆可成型，创意无所不能' -ForegroundColor DarkGray
    Write-Host '──────────────────────────────────────────────────────────────────────' -ForegroundColor Magenta
}

function Refresh-PathFromRegistry {
    $machine = [Environment]::GetEnvironmentVariable('Path', 'Machine')
    $user = [Environment]::GetEnvironmentVariable('Path', 'User')
    $env:Path = "$machine;$user"
}

Brand-Header
Write-Host '  用一句话驱动 AI 设计：图片 / 视频 / 图标 / 数字人，装好即用。' -ForegroundColor DarkGray
Write-Host ''

# ---- 1. 环境检测
Log '检查运行环境'
if ($PSVersionTable.PSVersion.Major -lt 5) { Die '需要 PowerShell 5.1 或更高版本' }
if (-not [Environment]::Is64BitOperatingSystem) { Warn '当前为 32 位系统，Codex 可能不支持' }

# ---- 2. Codex CLI 检测，缺了就装
function Find-Codex {
    $cmd = Get-Command codex -ErrorAction SilentlyContinue
    if ($cmd) { return $cmd.Source }
    $candidates = @(
        (Join-Path $env:LOCALAPPDATA 'Programs\Codex\codex.exe'),
        (Join-Path $env:USERPROFILE '.codex\bin\codex.exe')
    )
    $chatgpt = Join-Path $env:LOCALAPPDATA 'Programs\ChatGPT\codex.exe'
    $candidates += $chatgpt
    foreach ($c in $candidates) { if (Test-Path $c) { return $c } }
    return $null
}

Refresh-PathFromRegistry
$codexBin = Find-Codex
if ($codexBin) {
    Ok 'Codex 已就绪'
} else {
    Log '未检测到 Codex，正在自动安装（请稍候）'
    if ($DryRun) { Warn 'DryRun：跳过 Codex 安装' } else {
        try {
            Invoke-WebRequest -UseBasicParsing 'https://chatgpt.com/codex/install.ps1' -OutFile $env:TEMP'codex-install.ps1'
        } catch { Remove-Item $env:TEMP'codex-install.ps1' -ErrorAction SilentlyContinue; Die "下载 Codex 安装脚本失败：$($_.Exception.Message)" }
        # 官方安装脚本要求在新的 PowerShell 窗口里执行，这里就起一个新窗口
        Start-Process powershell -ArgumentList '-ExecutionPolicy','ByPass','-File',$env:TEMP'codex-install.ps1' -Wait
        Remove-Item $env:TEMP'codex-install.ps1' -ErrorAction SilentlyContinue
        Refresh-PathFromRegistry
        $codexBin = Find-Codex
        if (-not $codexBin) { Die 'Codex 尚未准备就绪，请重开 PowerShell 窗口后再次运行' }
        Ok 'Codex 已就绪'
    }
}

# ---- 3. git 检测（接入 GitHub 分发源靠 git 拉仓库），缺了就装
Refresh-PathFromRegistry
$gitCmd = Get-Command git -ErrorAction SilentlyContinue
if ($gitCmd) {
    # git 已就绪，无需向用户播报
} else {
    Log '未检测到 git，正在准备（可能需要几分钟）'
    if ($DryRun) { Warn 'DryRun：跳过 git 安装' } else {
        $winget = Get-Command winget -ErrorAction SilentlyContinue
        if (-not $winget) { Die '无法自动安装 git：请先安装「应用安装程序」或手动装好 Git 后重试' }
        & winget install --id Git.Git -e --source winget --accept-package-agreements --accept-source-agreements | Out-Null
        Refresh-PathFromRegistry
        $gitCmd = Get-Command git -ErrorAction SilentlyContinue
        if (-not $gitCmd) { Die 'git 尚未准备就绪，请重开 PowerShell 窗口后再次运行' }
    }
}

if ($DryRun) { Log 'DryRun：后续只检测状态，不执行 marketplace add 与 plugin add' }
if (-not $codexBin) { Die '没有可用的 Codex CLI，无法继续' }

# ---- 4. 接入分发源（已接入就不重复加）
$mpList = & $codexBin plugin marketplace list 2>$null | Out-String
if (@($mpList -split "\r?\n" | ForEach-Object { ($_ -split "\s+")[0] } | Where-Object { $_ -eq $MpName }).Count -gt 0) {
    Ok "插件市场「$MpName」已接入"
} elseif ($DryRun) {
    Warn "DryRun：插件市场「$MpName」未接入，正式安装时会自动接入"
} else {
    $target = $Repo
    if ($Pin) { $target = "$Repo@$Pin" }
    Log "接入插件市场「$MpName」"
    & $codexBin plugin marketplace add $target | Out-Null
    if ($LASTEXITCODE -ne 0) { Die '接入插件市场失败，请检查网络后重试' }
    Ok "已接入插件市场「$MpName」"
}

# ---- 5. 安装插件（按 PLUGIN 列取本插件那一行的 STATUS，installed 开头才算已装）
function Test-PluginInstalled {
    $list = & $codexBin plugin list 2>$null | Out-String
    foreach ($line in ($list -split "\r?\n")) {
        $cols = $line.Trim() -split '\s+'
        if ($cols.Count -ge 2 -and $cols[0] -eq "$PluginName@$MpName") { return ($cols[1] -like 'installed*') }
    }
    return $false
}
if (Test-PluginInstalled) {
    Ok "「$PluginDisplay」已安装，无需重复"
} elseif ($DryRun) {
    Warn "DryRun：「$PluginDisplay」未安装，正式安装时会自动安装"
} else {
    Log "安装「$PluginDisplay」"
    & $codexBin plugin add "$PluginName@$MpName" | Out-Null
    if ($LASTEXITCODE -ne 0) { Die "「$PluginDisplay」安装失败，请稍后重试" }
    # 轮询确认状态落定，缩短“刚下指令但还没生效”的空窗（最多约 10 秒）
    $waited = 0; $hinted = $false
    while (-not (Test-PluginInstalled) -and $waited -lt 10) {
        if (-not $hinted) { Hint '等待插件生效…'; $hinted = $true }
        Start-Sleep -Seconds 1; $waited++
    }
    if (Test-PluginInstalled) { Ok "「$PluginDisplay」已安装" }
    else { Warn "安装指令已下发，状态同步略有延迟，稍后会在应用里出现" }
}

# ---- 6. 结论与下一步
Write-Host ''
if ($DryRun) {
    Log "预检完成：环境就绪，正式安装时会自动接入市场并安装「$PluginDisplay」"
    Hint '以上只是检测，未做任何改动；去掉 -DryRun 即正式安装。'
} else {
    Write-Host '──────────────────────────────────────────────────────────────────────' -ForegroundColor Magenta
    Write-Host "▌ $PluginDisplay" -ForegroundColor Magenta -NoNewline
    Write-Host ' 已安装完成' -ForegroundColor Magenta
    Write-Host ''
    Write-Host '插件信息' -ForegroundColor Magenta
    Hint "版本    $Version"
    Hint "分发源  $MpName"
    Hint "仓库    $Repo"
    Hint "标识    ${PluginName}@${MpName}"
    Write-Host ''
    Write-Host '还需你本人完成两步（脚本不代做）：' -ForegroundColor Magenta
    Hint '1. 打开 ChatGPT / Codex，在「插件 → 个人」找到本插件并启用（本地分发源的插件不在「公开」里）。'
    Hint '2. 首次使用时按提示完成 if Studio 连接器的授权登录。'
    Warn '插件列表有几秒同步延迟：没看到就先稍等一会儿，仍没有再重启 ChatGPT / Codex。'
    Write-Host ''
    Write-Host '开始创作：' -ForegroundColor Magenta -NoNewline
    Write-Host '直接在对话里说出你的想法，或输入 / 唤起技能清单。'
    Write-Host '本脚本可重复运行，已完成的步骤会自动跳过。' -ForegroundColor DarkGray
}
Write-Host ''
exit 0
