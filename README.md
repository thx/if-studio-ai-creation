# thx/if-studio-ai-creation

IF Studio AI 智能创作 —— Codex / ChatGPT 桌面插件的 GitHub 分发源（marketplace）。

## 插件能做什么

依托 iconfont 出品的 [IFS（if Studio）](https://ifs.iconfont.cn/) 智能体工作台，像聊天一样完成设计与创作：
用自然语言描述需求，即可生成图片、编辑图像、创作视频；AI 先梳理需求、规划方案，确认后分步生成，
并在同一画布上多轮修改、持续完善，成果统一沉淀为可管理、可回看、可导出的设计资产。

- **图片**：商品创意图 / 商品套图 / 商品图文笔记、SKU 图、矢量图标、图片编辑（抠图、去背景、扩图、换脸、高清放大）、
  服饰试穿与套图、服饰图文笔记、造型改造。
- **视频**：故事板生视频、爆款视频复刻、视频深度重拍、内容种草短视频、商品外观展示广告、
  视频抽帧 / 裁剪 / 加字幕、图片视频转 GIF。
- **数字人**：数字人形象生成、数字人口播视频。
- **音频**：语音合成、音乐生成、语音 ASR 识别。

采用「通用技能 + 27 个垂直专业技能」的多技能架构：通用技能负责通用任务执行与专业技能的任务代理，
专业技能只准备专项业务规则与素材，统一经平台 Chat 主循环提交、轮询与呈现。可用模型与技能以平台实时展示为准。

## 连接与授权

- 连接层为 `iconfont-ifs` 连接器（MCP over HTTP + OAuth），端点固定为线上环境 `https://ifs.iconfont.cn/openapi/v1/mcp`。
  安装或启用插件时由 Codex 连接器完成 OAuth 授权，**登录与同意必须你本人完成**。
- 连接器不可用（未授权 / 过期 / 网络不可达）时，插件可降级到官方 `ifs` CLI（内置 MCP 直通，工具名与参数一致）继续任务。

## 安装（外部用户）

### 一键安装（推荐）

分发仓自带安装脚本，自动完成：环境检测 → Codex CLI 检测与安装 → git 检测与安装 → 接入分发源 → 安装插件（已装过的步骤自动跳过）。

**macOS / Linux**

```bash
curl -fsSL https://raw.githubusercontent.com/thx/if-studio-ai-creation/HEAD/scripts/install.sh | sh
```

**Windows**（在新的 PowerShell 窗口里执行）

```powershell
powershell -ExecutionPolicy ByPass -c "irm https://raw.githubusercontent.com/thx/if-studio-ai-creation/HEAD/scripts/install.ps1 | iex"
```

只想检测不改动：加 `--dry-run`（PowerShell 用 `-DryRun`）。仓库是私有仓时 git 凭据必须能读它，脚本不支持代登。

### 手动安装

#### 第 0 步：先装 Codex CLI（只需一次）

**macOS / Linux**

```bash
curl -fsSL https://chatgpt.com/codex/install.sh | sh
# 或：brew install --cask codex    或    npm install -g @openai/codex
```

**Windows**（在新的 PowerShell 窗口里执行）

```powershell
powershell -ExecutionPolicy ByPass -c "irm https://chatgpt.com/codex/install.ps1 | iex"
```

Windows 还需要 Git：接入 GitHub 分发源时由 git 拉取仓库内容。

```powershell
winget install --id Git.Git
```

确认装好：`codex --version`。首次运行 `codex` 时按提示登录 ChatGPT 账号。

#### 第 1 步：接入分发源并安装插件（macOS 与 Windows 命令完全一致）

```bash
codex plugin marketplace add thx/if-studio-ai-creation
codex plugin add if-studio-ai-creation@if-studio
```

要把版本钉死在某个发布上，用 tag 接入（此后 upgrade 不会漂到新版；一键脚本对应 `PIN=v1.0.0` / `-Pin v1.0.0`）：

```bash
codex plugin marketplace add thx/if-studio-ai-creation@v1.0.0
```

#### 第 2 步：启用并完成授权

重启 ChatGPT / Codex 桌面应用，在「设置 → 插件与连接器」里确认插件已启用，并完成 iconfont 授权
（连接器在安装/启用时走 OAuth，需要你自己的 IFS 账号）。

## 自检、更新与卸载

```bash
codex plugin list
codex plugin marketplace list
codex plugin marketplace upgrade if-studio
codex plugin remove if-studio-ai-creation@if-studio
codex plugin marketplace remove if-studio
```

自上而下分别是：看已装插件与状态、看已接入的分发源与其本地快照根目录、拉取本仓库最新内容、
卸载插件、撤销分发源接入。

## 目录结构

```text
.agents/plugins/marketplace.json   marketplace 清单（本仓库对外暴露的插件列表）
plugins/if-studio-ai-creation/       插件本体（清单 .codex-plugin/plugin.json、hooks/、skills/、config/、assets/、.mcp.json、CONNECTORS.md、LICENSE、NOTICE）
scripts/install.sh   macOS / Linux 一键安装脚本
scripts/install.ps1  Windows 一键安装脚本
```

## 说明

- 当前发布版本：1.0.0。外部用户只从本 GitHub 分发源安装，不提交 Codex 官方插件目录。
- 插件携带 lifecycle hooks：会话开始注入平台配置，执行命令前拦截凭证泄露和本地状态破坏，
  调用后异步写审计日志，并在生成任务后回显可见进度。
  Windows 上钩子脚本依赖 Git Bash，缺少时自动跳过，技能改为直接读插件目录内的 config/platform.json，功能链路不受影响。
- 端点固定为线上环境，本仓库不含任何内部域名或内部构建参数。
- 仓库若设为私有，用户自己的 git 凭据（SSH key 或 gh auth login）必须能读取本仓库；
  面向公众自助安装请使用公开仓库。
- 分发源名与插件标识会影响接入命令：@if-studio 后缀、用户机器上的插件缓存目录、
  以及配置文件（macOS/Linux 为 ~/.codex/config.toml，Windows 为 %USERPROFILE%\.codex\config.toml）
  里的开关键都由它们派生。改标识等于换一个插件，老用户需要重装。
