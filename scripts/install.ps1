# if Studio AI 智能创作 Codex 插件一键安装（Windows PowerShell 5.1+）
#
# 安装来源：GitHub 分发源 thx/if-studio-ai-creation（marketplace 名 if-studio，插件 if-studio-ai-creation@if-studio）
# 在「Windows PowerShell」里执行；建议右键「以管理员身份运行」，否则 winget 装 git 可能失败。
#
# 可选参数与变量：
#   .\install.ps1 -DryRun              只检测不改动
#   .\install.ps1 -Repo <owner/name>  首次接入时使用指定仓库（默认 thx/if-studio-ai-creation）
#   .\install.ps1 -Pin <tag>          首次接入时固定分发源版本
param(
    [string]$Repo = 'thx/if-studio-ai-creation',
    [string]$Pin = '',
    [switch]$DryRun
)
$ErrorActionPreference = 'Stop'
if (Test-Path 'Variable:PSNativeCommandUseErrorActionPreference') {
    $PSNativeCommandUseErrorActionPreference = $false
}
$PluginName = 'if-studio-ai-creation'
$MpName = 'if-studio'
$PluginDisplay = 'if Studio AI 智能创作'

function Log($m) { Write-Host "==> $m" -ForegroundColor Magenta }
function Ok($m)  { Write-Host '  [OK]' -ForegroundColor Green -NoNewline; Write-Host " $m" }
function Warn($m){ Write-Host "  ! $m" -ForegroundColor Yellow }
function Die($m) { Write-Host "[ERROR] $m" -ForegroundColor Red; exit 1 }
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
    $machine = (Get-ItemProperty -LiteralPath 'HKLM:\SYSTEM\CurrentControlSet\Control\Session Manager\Environment' -Name Path -ErrorAction SilentlyContinue).Path
    $user = (Get-ItemProperty -LiteralPath 'HKCU:\Environment' -Name Path -ErrorAction SilentlyContinue).Path
    $env:Path = (((($env:Path, $machine, $user) -join ';') -split ';') | Where-Object { $_ } | Select-Object -Unique) -join ';'
}

function Invoke-CodexJson([string[]]$CliArgs, [string]$ExpectedProperty) {
    $text = & $codexBin @CliArgs | Out-String
    $code = $LASTEXITCODE
    if ($code -ne 0) { Die "Codex 状态查询失败（退出码 $code）：codex $($CliArgs -join ' ')。如果不支持这些参数，请先更新 Codex CLI。" }
    try { $result = ConvertFrom-Json -InputObject $text }
    catch { Die "Codex 状态查询未返回有效 JSON：$($_.Exception.Message)" }
    if (-not $result -or -not $result.PSObject.Properties[$ExpectedProperty]) {
        Die "Codex 状态查询缺少 $ExpectedProperty 字段，已停止安装。"
    }
    return $result
}

Brand-Header
Write-Host '  用一句话驱动 AI 设计：图片 / 视频 / 图标 / 数字人，装好即用。' -ForegroundColor DarkGray
Write-Host ''

# ---- 1. 环境检测
Log '检查运行环境'
# 受限语言模式（ConstrainedLanguage）下不能用 [Environment] 等非核心类型，
# 版本比较改读 Major/Minor 数值，位数判断改用环境变量，保证管控机器上也能跑。
if ($PSVersionTable.PSVersion.Major -lt 5 -or ($PSVersionTable.PSVersion.Major -eq 5 -and $PSVersionTable.PSVersion.Minor -lt 1)) { Die '需要 PowerShell 5.1 或更高版本' }
if ($env:PROCESSOR_ARCHITECTURE -eq 'x86' -and -not $env:PROCESSOR_ARCHITEW6432) { Warn '当前为 32 位系统，Codex 可能不支持' }

# ---- 2. Codex CLI 检测，缺了就装
function Find-Codex {
    $cmd = Get-Command codex -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($cmd) { return $cmd.Source }
    $candidates = @(
        "$env:LOCALAPPDATA\Programs\Codex\codex.exe",
        "$env:USERPROFILE\.codex\bin\codex.exe",
        "$env:USERPROFILE\.codex\bin\codex.cmd",
        "$env:LOCALAPPDATA\Programs\ChatGPT\codex.exe",
        "$env:APPDATA\npm\codex.cmd"
    )
    foreach ($c in $candidates) { if (Test-Path -LiteralPath $c -PathType Leaf) { return $c } }
    $storeBin = Join-Path $env:LOCALAPPDATA 'OpenAI\Codex\bin'
    $storeCodex = Get-ChildItem -LiteralPath $storeBin -Directory -ErrorAction SilentlyContinue |
        Sort-Object LastWriteTime -Descending |
        ForEach-Object { Join-Path $_.FullName 'codex.exe' } |
        Where-Object { Test-Path -LiteralPath $_ -PathType Leaf } |
        Select-Object -First 1
    return $storeCodex
}

if (-not $DryRun) { Refresh-PathFromRegistry }
$codexBin = Find-Codex
if ($codexBin) {
    Ok 'Codex 已就绪'
} else {
    if ($DryRun) { Warn 'DryRun：未检测到 Codex，跳过安装' } else {
        Log '未检测到 Codex，正在自动安装（请稍候）'
        $installer = Join-Path $env:TEMP ('codex-install-{0}.ps1' -f [guid]::NewGuid())
        try {
            if ($PSVersionTable.PSEdition -eq 'Desktop' -and $ExecutionContext.SessionState.LanguageMode -eq 'FullLanguage' -and [Net.ServicePointManager]::SecurityProtocol -ne [Net.SecurityProtocolType]::SystemDefault) {
                [Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12
            }
            Invoke-WebRequest -UseBasicParsing 'https://chatgpt.com/codex/install.ps1' -OutFile $installer
            $psExe = if ($PSVersionTable.PSEdition -eq 'Desktop') { 'powershell.exe' } else { 'pwsh.exe' }
            & (Join-Path $PSHOME $psExe) -NoProfile -File $installer
            if ($LASTEXITCODE -ne 0) { throw "官方安装脚本退出码：$LASTEXITCODE。请查看上方输出，必要时手动安装 Codex CLI。" }
        } catch { Die "自动安装 Codex 失败：$($_.Exception.Message)" }
        finally { Remove-Item -LiteralPath $installer -ErrorAction SilentlyContinue }
        Refresh-PathFromRegistry
        $codexBin = Find-Codex
        if (-not $codexBin) { Die 'Codex 尚未准备就绪，请重开 PowerShell 窗口后再次运行' }
        Ok 'Codex 已就绪'
    }
}

# ---- 3. git 检测（接入 GitHub 分发源靠 git 拉仓库），缺了就装
$gitCmd = Get-Command git -CommandType Application -ErrorAction SilentlyContinue
if (-not $gitCmd) {
    if ($DryRun) { Warn 'DryRun：未检测到 git，跳过安装' } else {
        Log '未检测到 git，正在准备（可能需要几分钟）'
        $winget = Get-Command winget -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1
        if (-not $winget) { Die '无法自动安装 git：请先安装「应用安装程序」或手动装好 Git 后重试' }
        & $winget.Source install --id Git.Git -e --source winget --accept-package-agreements --accept-source-agreements
        if ($LASTEXITCODE -ne 0) { Die "winget 安装 Git 失败（退出码 $LASTEXITCODE），请查看上方输出或手动安装 Git。" }
        Refresh-PathFromRegistry
        $gitCmd = Get-Command git -CommandType Application -ErrorAction SilentlyContinue
        if (-not $gitCmd) { Die 'git 尚未准备就绪，请重开 PowerShell 窗口后再次运行' }
    }
}

if (-not $codexBin) {
    if ($DryRun) {
        Warn 'DryRun：没有可用的 Codex CLI，无法检查插件状态；未执行安装。'
        exit 0
    }
    Die '没有可用的 Codex CLI，无法继续'
}
if ($DryRun) { Log 'DryRun：后续只检测状态，不执行 marketplace add 与 plugin add' }

# ---- 4. 接入分发源（已接入就不重复加）
$mpList = Invoke-CodexJson -CliArgs @('plugin', 'marketplace', 'list', '--json') -ExpectedProperty 'marketplaces'
$marketplace = $mpList.marketplaces | Where-Object { $_.name -eq $MpName } | Select-Object -First 1
if ($marketplace) {
    Ok "插件市场「$MpName」已接入"
    if ($Pin) { Warn '已接入的分发源不会重新固定版本；-Pin 只在首次接入时生效。' }
    if (-not $Pin -and -not $DryRun) {
        Log "更新分发源「$MpName」到最新"
        & $codexBin plugin marketplace upgrade $MpName
        if ($LASTEXITCODE -ne 0) { Warn '分发源更新失败，本次沿用本地已有内容' }
    }
} elseif ($DryRun) {
    Warn "DryRun：插件市场「$MpName」未接入，正式安装时会自动接入"
} else {
    Log "接入插件市场「$MpName」"
    # 用 --ref 传版本：owner/repo@ref 写法对 SSH / HTTPS 完整 URL 不生效。
    # 不吞输出，失败时用户能看到具体原因。
    if ($Pin) { & $codexBin plugin marketplace add $Repo --ref $Pin }
    else { & $codexBin plugin marketplace add $Repo }
    if ($LASTEXITCODE -ne 0) { Die '接入插件市场失败，请检查网络后重试' }
    Ok "已接入插件市场「$MpName」"
}

# ---- 5. 安装插件
function Test-PluginInstalled {
    $list = Invoke-CodexJson -CliArgs @('plugin', 'list', '--marketplace', $MpName, '--json') -ExpectedProperty 'installed'
    $entry = $list.installed | Where-Object { $_.pluginId -eq "$PluginName@$MpName" -and $_.installed -eq $true } | Select-Object -First 1
    return [bool]$entry
}
if (Test-PluginInstalled) {
    Ok "「$PluginDisplay」已安装，无需重复"
} elseif ($DryRun) {
    Warn "DryRun：「$PluginDisplay」未安装，正式安装时会自动安装"
} else {
    Log "安装「$PluginDisplay」"
    & $codexBin plugin add "$PluginName@$MpName"
    if ($LASTEXITCODE -ne 0) { Die "「$PluginDisplay」安装失败（退出码 $LASTEXITCODE），请查看上方输出。" }
    $installed = Test-PluginInstalled
    if (-not $installed) {
        Hint '等待插件生效…'
        for ($attempt = 0; $attempt -lt 10 -and -not $installed; $attempt++) {
            Start-Sleep -Seconds 1
            $installed = Test-PluginInstalled
        }
    }
    if (-not $installed) { Die '安装命令已返回，但仍无法确认插件状态。请打开 Codex 检查插件列表。' }
    Ok "「$PluginDisplay」已安装"
}

# ---- 6. 结论与下一步
Write-Host ''
if ($DryRun) {
    Log '预检完成'
    Hint '以上只是检测，未做任何改动；去掉 -DryRun 即正式安装。'
} else {
    Write-Host '──────────────────────────────────────────────────────────────────────' -ForegroundColor Magenta
    Write-Host "▌ $PluginDisplay" -ForegroundColor Magenta -NoNewline
    Write-Host ' 已安装完成' -ForegroundColor Magenta
    Write-Host ''
    Write-Host '插件信息' -ForegroundColor Magenta
    if ($Pin -and -not $marketplace) { Hint "分发源版本  $Pin" }
    Hint "分发源  $MpName"
    if (-not $marketplace) { Hint "仓库    $Repo" }
    Hint "标识    ${PluginName}@${MpName}"
    Write-Host ''
    Write-Host '还需你本人完成两步（脚本不代做）：' -ForegroundColor Magenta
    Hint '1. 打开 ChatGPT / Codex，在「插件 → 个人」找到本插件并启用（本地分发源的插件不在「公开」里）。'
    Hint '2. 首次使用时按提示完成 if Studio 连接器的授权登录。'
    Warn '插件列表有几秒同步延迟：没看到就先稍等一会儿，仍没有再重启 ChatGPT / Codex。'
    Write-Host ''
    Write-Host '开始创作：' -ForegroundColor Magenta -NoNewline
    Write-Host '直接在对话里说出你的想法，或输入 / 唤起技能清单。'
    Write-Host '本脚本可重复运行：已完成的步骤自动跳过，未钉版本时分发源每次更新到最新。' -ForegroundColor DarkGray
}
Write-Host ''
exit 0
