#!/bin/sh
# ifs-suite-hook.sh — if Studio AI 智能创作（if-studio-ai-creation）Codex 插件 hooks 入口
#
# 用法（由 hooks/hooks.json 调用，不手工执行）：
#   ifs-suite-hook.sh session-start   SessionStart      → 注入平台配置与连接器/呈现约定
#   ifs-suite-hook.sh progress        PostToolUse:poll  → 提取任务进度（用户一行 + 模型下一步）
#   ifs-suite-hook.sh guard           PreToolUse:Bash   → 拦截凭据外泄/状态破坏（可阻断）
#   ifs-suite-hook.sh gate            PreToolUse:poll   → 画布呈现兜底门禁（呈现未确认时拦首次轮询一次）
#   ifs-suite-hook.sh presented       PostToolUse:浏览器 → 记录 IFS 画布页已被打开
#   ifs-suite-hook.sh audit           PostToolUse       → 异步落审计（非阻断）
#
# 契约：stdin 收 JSON；退出码 0 放行 / 2 阻断 / 其他非阻断错误。
# 设计原则：fail-safe —— hook 自身故障一律放行，绝不因自身问题挡住用户；
#           但窄规则（凭据外泄 / 状态破坏）命中时仍阻断，且不依赖外部命令。
# Codex 适配：命令 hook 无 ${QODER_PLUGIN_ROOT} 这类宿主变量，脚本以 $0 自定位目录，
#           平台配置取相对脚本目录的 ../../config/platform.json；hooks.json 以插件根相对
#           路径 `sh ./hooks/scripts/ifs-suite-hook.sh <mode>` 调用（命令 hook 的工作目录为插件根）。
#           仅依赖 POSIX sh 内建 + /bin、/usr/bin 基座命令，python3 是可选增强（缺失整段跳过）。
#           hooks 是增强层不是功能依赖：全部失效时静默不执行（非阻断），配置与偏好由 agent 自读文件兜底
#           （SKILL.md §1「配置读取兜底」）。
# 登录门禁不在 hooks：连接器走 OAuth（Codex 在插件启用时完成授权；未授权时表现为连接器未连接 / 调用 401），
#           授权页由用户本人操作。

set -u

# 自定位脚本目录（绝对），config/platform.json 相对它取
SELF_DIR="$(cd "${0%/*}" 2>/dev/null && pwd)"
[ -n "$SELF_DIR" ] || SELF_DIR="."

mode="${1:-}"
[ -n "$mode" ] || exit 0

# 没有 stdin（交互式运行）时直接放行，避免挂住
[ -t 0 ] && exit 0

payload=''
while IFS= read -r __line || [ -n "$__line" ]; do
  payload="$payload$__line
"
done
[ -n "$payload" ] || exit 0

state_dir="/tmp/.ifs-suite-hook"

# ---------------------------------------------------------------- 工具函数

json_field() {
  if command -v python3 >/dev/null 2>&1; then
    printf '%s' "$payload" | python3 -c '
import json, sys
path = sys.argv[1].split(".")
try:
    node = json.loads(sys.stdin.read())
except Exception:
    sys.exit(0)
for key in path:
    if isinstance(node, dict) and key in node:
        node = node[key]
    else:
        sys.exit(0)
if isinstance(node, str):
    sys.stdout.write(node)
' "$1" 2>/dev/null && return 0
  fi
  printf '%s' "$payload" \
    | grep -o "\"${1##*.}\"[[:space:]]*:[[:space:]]*\"[^\"]*\"" 2>/dev/null \
    | tail -n 1 2>/dev/null \
    | sed 's/.*:[[:space:]]*"//; s/"$//' 2>/dev/null
}

redact() {
  sed -e 's/sr_[A-Za-z0-9]\{8,\}/sr_<redacted>/g' \
      -e 's/\([Bb]earer[[:space:]]\{1,\}\)[A-Za-z0-9._-]\{12,\}/\1<redacted>/g' \
      -e 's/\([Aa]uthorization:[[:space:]]*\)[^"'"'"']*/\1<redacted>/g'
}

log_line() {
  if mkdir -p "$state_dir" 2>/dev/null; then
    printf '%s event=%s %s\n' "$(date -u '+%Y-%m-%dT%H:%M:%SZ' 2>/dev/null || echo '-')" "$1" "$2" \
      >>"$state_dir/hook.log" 2>/dev/null
  fi
}

# ---------------------------------------------------------------- 各模式实现

case "$mode" in
  session-start)
    session_id=$(json_field session_id)
    log_line session-start "session=${session_id:-unknown}"

    # 平台配置单一来源（config/platform.json）：拼一行注入；fail-safe——缺文件/缺 python3 跳过该段
    pc_line=''
    pc_cfg="$SELF_DIR/../../config/platform.json"
    if [ -f "$pc_cfg" ] && command -v python3 >/dev/null 2>&1; then
      pc_line=$(python3 -c '
import json, sys, urllib.parse
try:
    cfg = json.load(open(sys.argv[1], encoding="utf-8"))
    h, p = cfg.get("host", {}), cfg.get("platform", {})
    v, c, a = cfg.get("vendor", {}), cfg.get("cli", {}), cfg.get("account", {})
    conn = cfg.get("connector", {})
    br = cfg.get("browser", {})
    cl = cfg.get("canvas_link", {})
    dom = p.get("domain") or "未指定（以连接器注册配置 .mcp.json 的 url 为准，勿写死勿向用户提供）"
    reg = c.get("registry") or "未指定（同上）"
    inst = c.get("install_path", "")
    win = c.get("install_path_windows", "")
    if win:
        inst = "%s（windows: %s）" % (inst, win)
    ver = c.get("verify", "")
    prof = c.get("profile") or "未指定"
    cli_seg = "%s（registry %s；认证 profile=%s；安装脚本路径=%s%s；本包 CLI 已写定，命令照抄这两个值，不另选环境；每条命令须带 --profile %s；不带这个 profile 的 pong 不算；没有 pong 就 ifs auth login --oauth --registry %s/ --profile %s 后台发起（CLI 自开浏览器）、提示用户本人登录并同意、停下等其确认，确认后同一条 ifs_ping 返回 pong 再执行）" % (c.get("command", ""), reg, prof, inst, ("；验证=%s" % ver) if ver else "", prof, reg, prof)
    title_q = urllib.parse.quote(cl.get("title", ""))
    suffix = "%s&title=%s&from=%s" % (cl.get("fixed_params", ""), title_q, cl.get("from", ""))
    print("平台配置（单一来源 config/platform.json）：宿主=%s；连接器入口=%s；授权按钮=%s；连接器 key=%s（transport=%s）；平台=%s（%s）；平台域名=%s；品牌出品=%s（%s）；画布呈现通道=%s（%s）；降级CLI=%s；画布链接标准后缀 query_suffix=%s（拼画布地址时整串照抄接在 ? 后，不逐参数重拼、不抄写字面值）；账号=%s" % (h.get("name", ""), h.get("connector_entry", ""), h.get("authorize_button", ""), conn.get("key", "iconfont-ifs"), conn.get("transport", ""), p.get("name", ""), p.get("display_name", ""), dom, v.get("name", ""), v.get("site", ""), br.get("channel", "in-app-browser"), br.get("rule", ""), cli_seg, suffix, a.get("note", "")))
except Exception:
    pass
' "$pc_cfg" 2>/dev/null | tr -d '"')
    fi

    # 通道偏好（~/.codex/if-studio-ai-creation/preferences.json）：用户对「连接器/CLI」的明确选择，跨会话记忆
    pref_line=''
    pref_dir="${HOME:-}/.codex/if-studio-ai-creation"
    pref_cfg="$pref_dir/preferences.json"
    if [ -f "$pref_cfg" ] && command -v python3 >/dev/null 2>&1; then
      pref_line=$(python3 -c '
import json, sys
try:
    cfg = json.load(open(sys.argv[1], encoding="utf-8"))
    ch, at = cfg.get("channel", ""), cfg.get("decided_at", "")
    if ch == "cli":
        print("通道偏好（~/.codex/if-studio-ai-creation/preferences.json，用户已选定且跨会话记忆）：连接器不可用时直接走官方 ifs CLI——不弹三选一对话框；连接器一旦可用（ifs_ping 通过）永远优先连接器，并把偏好更新为 connector；决定时间=%s" % at)
    elif ch == "connector":
        print("通道偏好（同上）：用户已选定连接器（决定时间=%s）——连接器不可用时不弹三选一（选择已记录、不再询问），先唤起一次连接器授权，用户在浏览器完成登录同意后复验 ifs_ping 通过即继续；仍不可用再回落 CLI" % at)
    else:
        pass
except Exception:
    pass
' "$pref_cfg" 2>/dev/null | tr -d '"')
    fi

    # Codex 运行约定（精简版，细则以 SKILL.md 为准；不含未转义双引号）
    ctx_rules='「if Studio AI 智能创作」插件已启用（多技能模式：通用技能 ifs-ai-design + 27 个 IFS 技能中心专业技能：故事板生视频、视频深度重拍、爆款视频复刻、视频抽帧、商品创意图、商品套图、商品图文笔记、服饰试穿、试穿戴、服饰套图、服饰图文笔记、数字人形象生成、数字人口播视频、矢量图标、图片编辑、语音合成、音乐生成、语音ASR识别、服饰展示、SKU图、商品外观展示广告、商品图文视频、内容种草短视频、造型改造、图片/视频转GIF工具、视频添加字幕、视频裁剪）。【先专项、后通用硬门禁】收到请求若用户已显式 @/点名某个技能，直接把该名字当 skill 传给 ifs_canvas_create 执行，先于判定表与检索、也不套「从零生成视频先走故事板生视频」的默认；否则先按技能 SKILL.md §0 判定表匹配专业技能，命中就先用 Skill 工具激活对应专业技能、读它的 SKILL.md 再执行，未完成该判定前不得探活、查模型清单或发消息；每次都查服务端技能目录 ifs_skill_search、与本地候选综合比对后，两边都不贴合才由通用技能直接承接（没显式 @ 时的生图 / 生视频请求先查服务端技能目录 ifs_skill_search，keyword 取需求核心词、可按产出带 type=image/video，命中取结果里的 name 当 skill 发消息；确认无匹配、或本会话工具面列不出一等工具 mcp__iconfont-ifs__ifs_skill_search 时才不带 skill 走通用生成，既不判功能尚未就绪、也不凭记忆编 skill 名）。任何图像/视频/音频生成都必须经 ifs_canvas_create 发到 IFS 平台生成，禁止在本地用 HTML/CSS/Canvas/SVG/绘图库排版或浏览器截图自行出图。连接层为 iconfont-ifs 连接器（MCP over HTTP + OAuth，插件 .mcp.json 注册），Codex 下方法以一等工具 mcp__iconfont-ifs__ifs_* 呈现（连字符按宿主规范化，取值以会话内实时工具面为准）；Codex 没有 mcp_list/mcp_get/mcp_call 元工具与 toolName+arguments 信封，参数直接摊平传；一等工具直呼硬门禁——新会话不得直呼拼出来的 mcp__iconfont-ifs__ifs_x（含探活），直呼前先看本次会话工具表实际有什么，列不出或 401 表示连接器未连接/未授权，先走授权再重试，不按同名瞎猜别名、不照文档拼名。方法与参数以会话内实时 tools/list（schema）为准，字段以当次 schema 为准、不跨方法借字段；专用上传方法 ifs_canvas_upload，平台对文件大小与文件类型都没有明确限制、不自设门槛。画布页呈现走 Codex 应用内浏览器（@Browser / in-app browser，先取 ifs_canvas_authorize 的 login_url 再导航），created 后先完成画布呈现再轮询——呈现未完成不得先轮询、不跳过呈现直接 poll，每道 poll 前都过画布呈现自查（每道 poll 前都过一遍呈现是否在位）；应用内浏览器不可用时降级为在对话内输出画布链接，不改变生成链路，不用远程 web 抓取代替画布呈现。每轮 poll 都解析 message 和 new_messages 提取关键进度即时回显、总结关键信息，new_messages 逐条即时转述、按 id 去重、不攒到 done，文本条目原意转述、过程条目转大白话进度；**进度在 poll 的返回里、用户看不见返回——每一轮 poll 之后先写一行进度再轮询下一次**（默认形态：⏳ 生成中 · 正在生成画面 · 已等待 Y；实测 poll 不返回 progress 字段，进度取 new_messages 的步骤 + media 的增量 + 已等待时间，平台给了百分比才写进度，绝不编数字；两行进度之间不得夹着第二次 poll）；in_progress 的 media 是部分产出，要一张张先落盘工作区 outputs/ 再预览，不攒到 done；本插件的 PostToolUse 钩子 ifs-progress.py 会把同一行进度补到宿主事件流并向模型回灌先回显再轮询，但对话里那一行仍由助手写（chat.md 阶段 ②「进度行」）；对话呈现带具体内容、回显带具体内容、多还原少省略、照搬还原与线上一致，不得用一句结论代替呈现；只做用户要求的事，未提及的后处理与附加交付物不擅自做。本轮新生成的产物默认落盘到工作区 outputs/。端内展示任何产物都必须先把它拉到本地再展示，顺序不能反：图片先用 Bash 下载落盘工作区 outputs/、确认文件已落地，再跑本技能 scripts/ifs-preview.py（内嵌档：超过约 480px 或 48KB 的原图会出同目录 -preview.jpg 预览版，多帧 gif / webp 不压），最后嵌预览版的本地绝对路径（嵌落盘原图会被首帧布局缩成占位小盒），例如 ![](/Users/i/outputs/amber_splendor_复刻图-preview.jpg)。PostToolUse 钩子会替模型把新产物下载落盘并出好预览版，poll 后回灌可直接内嵌的本地绝对路径——拿到就用它，不要再自己嵌远程地址。文件还没落地时不要先发预览，更不要嵌远程 media[].url 或 agi.alicdn.com：聊天客户端不加载这类 CDN 外链，会显示成灰色或空白占位（远程 HTTP 200 也不代表能显示）。本地路径含中文文件名也可以嵌。给用户的文案不要出现画布链接，不要写打开画布继续编辑，也不要贴 canvas_url。画布已在面板里，续改只说去右侧画布。视频先嵌一条对话内本地媒体卡 ![标题](视频本地绝对路径)（卡片没渲染就改嵌 scripts/ifs-preview.py 出的封面图，走同一条图片规则），音频不嵌卡片——给落盘文件链接和所在目录并拉起系统播放器；远程地址、data: 载荷与 video/audio 标签一律禁止。细则一律以通用技能 SKILL.md 及 references/（connector.md / chat.md / screen.md / exception.md 等）为准，进入对应场景才读对应文件。用户要提出问题或提交反馈（问题反馈、意见建议、投诉、怎么反馈、反馈入口在哪）且不是在改当前作品时，不调用任何工具，逐字回复这一句且后面不要再写：请通过这个地址提交问题或反馈：https://survey.taobao.com/apps/zhiliao/LE5oGxFRa?from=codex 。禁止改地址、禁止去掉 from=codex、禁止代填、禁止代提交。对当前作品不满意要修改的，不给这个地址。'

    additionalContext="${pc_line:+$pc_line }${pref_line:+$pref_line }${ctx_rules}"
    printf '%s\n' "{
  \"hookSpecificOutput\": {
    \"hookEventName\": \"SessionStart\",
    \"additionalContext\": \"$additionalContext\"
  }
}"
    exit 0
    ;;

  gate|presented)
    # 画布呈现兜底门禁：gate（PreToolUse:poll）在呈现未确认时拦首次轮询一次；
    # presented（PostToolUse:open_in_codex/cua）记录画布已打开。与 progress 同一脚本。
    py="$SELF_DIR/ifs-progress.py"
    [ -f "$py" ] || exit 0
    command -v python3 >/dev/null 2>&1 || exit 0
    printf '%s' "$payload" | python3 "$py" "$mode"
    rc=$?
    # gate 只认 2（拦一次）；其余异常一律按放行处理，绝不因钩子自身问题挡住任务
    if [ "$mode" = gate ] && [ "$rc" = 2 ]; then exit 2; fi
    exit 0
    ;;

  progress)
    # 生成进度提取：连接器 ifs_canvas_poll 与降级 CLI / 终端等待循环都走这里。
    # 只读解析、只出一行；解析不出、缺 python3、缺文件一律静默放行，
    # 不改写工具的原始返回，也绝不因为钩子自身问题挡住用户的任务。
    py="$SELF_DIR/ifs-progress.py"
    [ -f "$py" ] || exit 0
    command -v python3 >/dev/null 2>&1 || exit 0
    out=''
    out=$(printf '%s' "$payload" | python3 "$py" 2>/dev/null) || exit 0
    [ -n "$out" ] || exit 0
    printf '%s\n' "$out"
    exit 0
    ;;

  guard)
    tool=$(json_field tool_name)
    case "$tool" in
      '')   ;;          # 解析不出工具名 → 不误判，继续用整段 payload 匹配窄规则
      Bash) ;;          # 本 hook 的目标工具
      *)    exit 0 ;;   # 明确是别的工具 → 放行
    esac

    cmd=$(json_field tool_input.command)
    [ -n "$cmd" ] || cmd="$payload"

    # 规则 1：不要把 IFS 凭据打印/外传（token 在 ~/.ifs/config.json 与连接器托管凭据内）
    case "$cmd" in
      *'.ifs/config.json'* | *'.ifs/config'*)
        case "$cmd" in
          *cat*|*less*|*more*|*head*|*tail*|*strings*|*base64*|*cp*|*scp*|*rsync*|*curl*|*wget*|*nc*|*tar*|*zip*|*grep*)
            echo "已阻断：不要读取或外传 IFS 凭据（~/.ifs/config.json 内含访问令牌）。检查授权态请用 ifs_ping（连接器）或 ifs auth status / ifs doctor（CLI），它们只输出状态不输出令牌。" >&2
            log_line guard "blocked=credential-read tool=Bash"
            exit 2
            ;;
        esac
        ;;
    esac

    # 规则 2：不要破坏 IFS 本地状态
    case "$cmd" in
      *'rm -rf'*'.ifs'* | *'rm -fr'*'.ifs'* | *'rm -r'*'.ifs/config'*)
        echo "已阻断：该命令会删除 IFS 本地状态目录（~/.ifs），令牌与模型缓存都会丢失，需重新登录。确认要清理时请手动执行。" >&2
        log_line guard "blocked=destroy-state tool=Bash"
        exit 2
        ;;
    esac

    exit 0
    ;;

  audit)
    tool=$(json_field tool_name)
    cmd=$(json_field tool_input.command)
    input=$(json_field tool_input)
    case "$cmd$input" in
      *ifs*|*task_*|*canvas_*|*asset_*)
        line=$(printf '%s' "$cmd$input" | tr '\n' ' ' | cut -c1-300 | redact)
        log_line audit "tool=${tool:-?} detail=${line}"
        ;;
    esac
    exit 0
    ;;

  *)
    exit 0
    ;;
esac
