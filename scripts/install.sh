#!/bin/sh
# if Studio AI 智能创作 Codex 插件一键安装（macOS / Linux）
#
# 安装来源：GitHub 分发源 thx/if-studio-ai-creation（marketplace 名 if-studio，插件 if-studio-ai-creation@if-studio）
#
# 两种跑法：
#   sh scripts/install.sh                  # 分发源用 https://github.com/thx/if-studio-ai-creation
#   REPO=git@github.com:thx/if-studio-ai-creation sh scripts/install.sh   # 私有仓库走 SSH 时自己指定
# 可选：PIN=<tag> 把分发源钉在某个版本 tag 上；缺省总是安装分发源最新版。

set -eu

REPO="${REPO:-thx/if-studio-ai-creation}"
PKG="if-studio-ai-creation"
MP="if-studio"
PIN="${PIN:-}"
NAME="if Studio AI 智能创作"

# ---- 颜色（彩色终端才启用；重定向或设了 NO_COLOR 时自动退回纯文本）
if [ -t 1 ] && [ -z "${NO_COLOR:-}" ]; then
  BOLD=$(printf '\033[1m'); DIM=$(printf '\033[2m'); RST=$(printf '\033[0m')
  C_STEP=$(printf '\033[38;5;39m'); C_OK=$(printf '\033[38;5;42m')
  C_WARN=$(printf '\033[38;5;214m'); C_ERR=$(printf '\033[38;5;203m')
  # 品牌色参照 logo：橙→珊瑚→粉→品红→紫（无蓝）；C_BRAND 取品牌紫作关键文字/分隔线
  case "${COLORTERM:-}" in
    truecolor|24bit)
      C_BRAND=$(printf '\033[38;2;181;123;255m')   # 品牌紫（再提亮一档）
      C_R1=$(printf '\033[38;2;249;168;38m')    # 橙
      C_R2=$(printf '\033[38;2;249;115;22m')    # 珊瑚
      C_R3=$(printf '\033[38;2;236;68;153m')    # 粉
      C_R4=$(printf '\033[38;2;217;70;239m')    # 品红
      C_R5=$(printf '\033[38;2;168;85;247m')    # 紫罗兰
      C_R6=$(printf '\033[38;2;139;92;246m')    # 紫
      ;;
    *)
      C_BRAND=$(printf '\033[38;5;183m')
      C_R1=$(printf '\033[38;5;215m'); C_R2=$(printf '\033[38;5;208m')
      C_R3=$(printf '\033[38;5;205m'); C_R4=$(printf '\033[38;5;201m')
      C_R5=$(printf '\033[38;5;141m'); C_R6=$(printf '\033[38;5;129m')
      ;;
  esac
else
  BOLD=''; DIM=''; RST=''; C_BRAND=''; C_STEP=''; C_OK=''; C_WARN=''; C_ERR=''
  C_R1=''; C_R2=''; C_R3=''; C_R4=''; C_R5=''; C_R6=''
fi

log()  { printf '%s==>%s %s%s%s\n' "$C_BRAND$BOLD" "$RST" "$C_BRAND" "$*" "$RST"; }
ok()   { printf '  %s✓%s %s\n' "$C_OK" "$RST" "$*"; }
warn() { printf '  %s!%s %s\n' "$C_WARN$BOLD" "$RST" "$*" >&2; }
die()  { printf '%s✗ %s%s\n' "$C_ERR$BOLD" "$*" "$RST" >&2; exit 1; }
hint() { printf '  %s\n' "$*"; }

brand_header() {
  printf '\n'
  printf '%s%s%s\n' "$C_R1" ' ██╗ ███████╗   ████████╗ ████████╗ ██╗   ██╗ ███████╗  ██╗  ██████╗ ' "$RST"
  printf '%s%s%s\n' "$C_R2" '███║ ██╔════╝   ██╔═════╝ ╚══██╔══╝ ██║   ██║ ██╔════╝ ███║ ██╔═══██╗' "$RST"
  printf '%s%s%s\n' "$C_R3" '╚██║ █████╗     ╚██████╗     ██║    ██║   ██║ ██║  ███╗ ╚██║ ██║   ██║' "$RST"
  printf '%s%s%s\n' "$C_R4" ' ██║ ██╔══╝     ╚════██║     ██║    ██║   ██║ ██║   ██║  ██║ ██║   ██║' "$RST"
  printf '%s%s%s\n' "$C_R5" ' ██║ ██║        ███████╔╝    ██║    ╚██████╔╝ ╚██████╔╝  ██║ ╚██████╔╝' "$RST"
  printf '%s%s%s\n' "$C_R6" ' ╚═╝ ╚═╝        ╚══════╝     ╚═╝     ╚═════╝   ╚═════╝   ╚═╝   ╚═════╝ ' "$RST"
  printf '  %spowered by iconfont%s   %s灵感皆可成型，创意无所不能%s\n' "$DIM" "$RST" "$BOLD" "$RST"
  printf '%s──────────────────────────────────────────────────────────────────────%s\n' "$C_BRAND" "$RST"
}

SKIP_ONLY=0
for arg in "$@"; do
  case "$arg" in
    --dry-run) SKIP_ONLY=1 ;;
    -h|--help) echo "用法: sh install.sh [--dry-run]；环境变量 REPO=<owner/name> PIN=<tag>"; exit 0 ;;
    *) die "未知参数：${arg}（--dry-run 只检测不改动）" ;;
  esac
done

brand_header
printf '  %s用一句话驱动 AI 设计：图片 / 视频 / 图标 / 数字人，装好即用。%s\n\n' "$DIM" "$RST"

# ---- 1. 环境检测
case "$(uname -s)" in
  Darwin) OS=macos ;;
  Linux)  OS=linux ;;
  *) die "本脚本只支持 macOS / Linux（Windows 用 scripts\install.ps1），当前系统：$(uname -s)" ;;
esac
log "检查运行环境（${OS}）"
[ -n "${HOME:-}" ] || die "运行环境异常，请重试"
command -v curl >/dev/null 2>&1 || warn "缺少 curl，稍后可能改用 brew 或 npm 安装"

refresh_path() {
  [ -d "$HOME/.local/bin" ] && PATH="$HOME/.local/bin:$PATH"
  [ -d "$HOME/bin" ] && PATH="$HOME/bin:$PATH"
  [ -d /opt/homebrew/bin ] && PATH="/opt/homebrew/bin:$PATH"
  if command -v npm >/dev/null 2>&1; then
    NB="$(npm prefix -g 2>/dev/null)/bin"
    [ -d "$NB" ] && PATH="$NB:$PATH"
  fi
  export PATH
}
refresh_path

# ---- 2. Codex CLI 检测，缺了就装
detect_codex() {
  [ "$OS" = "macos" ] && [ -x "/Applications/ChatGPT.app/Contents/Resources/codex" ] && { echo "/Applications/ChatGPT.app/Contents/Resources/codex"; return 0; }
  command -v codex >/dev/null 2>&1 && { command -v codex; return 0; }
  return 1
}

install_codex() {
  [ "$SKIP_ONLY" -eq 1 ] && { warn "dry-run：跳过 Codex 安装"; return 1; }
  if command -v brew >/dev/null 2>&1; then
    brew install --cask codex >/dev/null 2>&1 && return 0
  fi
  if command -v npm >/dev/null 2>&1; then
    npm install -g @openai/codex >/dev/null 2>&1 && { refresh_path; return 0; }
  fi
  if command -v curl >/dev/null 2>&1; then
    curl -fsSL https://chatgpt.com/codex/install.sh | sh >/dev/null 2>&1 && { refresh_path; return 0; }
  fi
  die "Codex 自动安装失败，请先安装 brew 或 node/npm 后重试"
}

if CODEX_BIN="$(detect_codex)"; then
  ok "Codex 已就绪"
else
  log "未检测到 Codex，正在自动安装（请稍候）"
  CODEX_BIN="$(install_codex)" || CODEX_BIN="$(detect_codex || true)"
  [ -n "$CODEX_BIN" ] || die "Codex 尚未准备就绪，请重开终端后再次运行"
  ok "Codex 已就绪"
fi

# ---- 3. git 检测（接入 GitHub 分发源靠 git 拉仓库），缺了就装
if command -v git >/dev/null 2>&1; then
  :  # git 已就绪，无需向用户播报
else
  log "未检测到 git，正在准备（可能需要几分钟）"
  if [ "$SKIP_ONLY" -eq 1 ]; then
    warn "dry-run：跳过 git 安装"
  elif [ "$OS" = "macos" ] && command -v brew >/dev/null 2>&1; then
    brew install git >/dev/null 2>&1 || true
  elif [ "$OS" = "macos" ]; then
    xcode-select --install || true
    die "已触发系统开发工具安装，请装完后再次运行本脚本"
  elif command -v apt-get >/dev/null 2>&1; then
    sudo apt-get update -y >/dev/null 2>&1 && sudo apt-get install -y git >/dev/null 2>&1
  elif command -v dnf >/dev/null 2>&1; then
    sudo dnf install -y git >/dev/null 2>&1
  elif command -v yum >/dev/null 2>&1; then
    sudo yum install -y git >/dev/null 2>&1
  else
    die "无法自动安装 git，请先手动安装后重试"
  fi
  command -v git >/dev/null 2>&1 || die "git 尚未准备就绪，请重开终端后再次运行"
fi

# ---- 4. 接入分发源（已接入就不重复加；dry-run 只检测不执行）
refresh_path
if "$CODEX_BIN" plugin marketplace list 2>/dev/null | awk '{print $1}' | grep -qx "$MP"; then
  ok "插件市场「${MP}」已接入"
  # 脚本不写死版本号：未钉版本时每次运行都拉分发源最新内容，老脚本副本也能装到新版
  if [ -z "$PIN" ] && [ "$SKIP_ONLY" -eq 0 ]; then
    log "更新分发源「${MP}」到最新"
    "$CODEX_BIN" plugin marketplace upgrade "$MP" >/dev/null 2>&1 || warn "分发源更新失败，本次沿用本地已有内容"
  fi
elif [ "$SKIP_ONLY" -eq 1 ]; then
  warn "dry-run：插件市场「${MP}」未接入，正式安装时会自动接入"
else
  TARGET="$REPO"
  [ -n "$PIN" ] && TARGET="$REPO@$PIN"
  log "接入插件市场「${MP}」"
  "$CODEX_BIN" plugin marketplace add "$TARGET" >/dev/null 2>&1 || die "接入插件市场失败，请检查网络后重试"
  ok "已接入插件市场「${MP}」"
fi

# ---- 5. 安装插件（按 PLUGIN 列取本插件那一行的 STATUS，installed 开头才算已装；dry-run 只检测不执行）
plug_installed() {
  case "$("$CODEX_BIN" plugin list 2>/dev/null | awk -v p="$PKG@$MP" '$1==p {print $2; exit}')" in
    installed*) return 0 ;;
    *) return 1 ;;
  esac
}
if plug_installed; then
  ok "「${NAME}」已安装，无需重复"
elif [ "$SKIP_ONLY" -eq 1 ]; then
  warn "dry-run：「${NAME}」未安装，正式安装时会自动安装"
else
  log "安装「${NAME}」"
  "$CODEX_BIN" plugin add "$PKG@$MP" >/dev/null 2>&1 || die "「${NAME}」安装失败，请稍后重试"
  # 轮询确认状态落定，缩短“刚下指令但还没生效”的空窗（最多约 10 秒）
  _waited=0
  until plug_installed || [ "$_waited" -ge 10 ]; do
    [ "$_waited" -eq 0 ] && hint "等待插件生效…"
    sleep 1; _waited=$((_waited+1))
  done
  if plug_installed; then
    ok "「${NAME}」已安装"
  else
    warn "安装指令已下发，状态同步略有延迟，稍后会在应用里出现"
  fi
fi

# ---- 6. 结论与下一步
if [ "$SKIP_ONLY" -eq 1 ]; then
  printf '\n'
  log "预检完成：环境就绪，正式安装时会自动接入市场并安装「${NAME}」"
  hint "以上只是检测，未做任何改动；去掉 --dry-run 即正式安装。"
else
  printf '\n'
  printf '%s──────────────────────────────────────────────────────────────────────%s\n' "$C_BRAND" "$RST"
  printf '%s▌ %s 已安装完成%s\n' "$C_BRAND$BOLD" "$NAME" "$RST"
  printf '\n'
  printf '%s插件信息%s\n' "$C_BRAND$BOLD" "$RST"
  if [ -n "$PIN" ]; then hint "请求版本 ${PIN}"; else hint "版本    最新版（随分发源更新）"; fi
  hint "分发源  ${MP}"
  hint "仓库    ${REPO}"
  hint "标识    ${PKG}@${MP}"
  printf '\n'
  printf '%s还需你本人完成两步（脚本不代做）：%s\n' "$C_BRAND$BOLD" "$RST"
  hint "1. 打开 ChatGPT / Codex，在「插件 → 个人」找到本插件并启用（本地分发源的插件不在「公开」里）。"
  hint "2. 首次使用时按提示完成 if Studio 连接器的授权登录。"
  printf '\n'
  warn "插件列表有几秒同步延迟：没看到就先稍等一会儿，仍没有再重启 ChatGPT / Codex。"
  printf '\n'
  printf '%s开始创作：%s直接在对话里说出你的想法，或输入 / 唤起技能清单。\n' "$C_BRAND$BOLD" "$RST"
  printf '%s本脚本可重复运行：已完成的步骤自动跳过，未钉版本时分发源每次更新到最新。%s\n' "$DIM" "$RST"
fi
printf '\n'
exit 0
