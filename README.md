# thx/if-studio-ai-creation-cx

IF Studio —— Codex / ChatGPT 桌面插件的 GitHub 分发源（marketplace）。
托管方：`thx/if-studio-ai-creation-cx`；本目录即 marketplace 根（本地目录名 `if-studio-ai-creation-codex`）。

## 安装（外部用户）

### 第 0 步：先装 Codex CLI（只需一次）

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

### 第 1 步：接入分发源并安装插件（macOS 与 Windows 命令完全一致）

```bash
codex plugin marketplace add thx/if-studio-ai-creation-cx
codex plugin add if-studio-ai-creation@if-studio
```

要把版本钉死在某个发布上，用 tag 接入（此后 upgrade 不会漂到新版）：

```bash
codex plugin marketplace add thx/if-studio-ai-creation-cx@v1.0.0
```

### 第 2 步：启用并完成授权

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
plugins/if-studio-ai-creation/       插件本体（清单 .codex-plugin/plugin.json、hooks/、skills/、config/、assets/、.mcp.json、LICENSE、NOTICE）
```

## 说明

- 当前发布版本：1.0.0。外部用户只从本 GitHub 分发源安装，不提交 Codex 官方插件目录。
- 插件携带 lifecycle hooks：会话开始注入平台配置，执行命令前拦截凭证泄露和本地状态破坏，调用后写审计日志。
  Windows 上钩子脚本依赖 Git Bash，缺少时自动跳过，技能改为直接读插件目录内的 config/platform.json，功能链路不受影响。
- 端点固定为线上环境，本仓库不含任何内部域名或内部构建参数。
- 仓库若设为私有，用户自己的 git 凭据（SSH key 或 gh auth login）必须能读取本仓库；
  面向公众自助安装请使用公开仓库。
- 分发源名与插件标识会影响接入命令：@if-studio 后缀、用户机器上的插件缓存目录、
  以及配置文件（macOS/Linux 为 ~/.codex/config.toml，Windows 为 %USERPROFILE%\.codex\config.toml）
  里的开关键都由它们派生。改标识等于换一个插件，老用户需要重装。
