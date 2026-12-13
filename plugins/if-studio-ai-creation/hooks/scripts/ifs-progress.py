#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""ifs-progress.py — 把 ifs_canvas_poll 返回里的任务进度变成可见输出（Codex PostToolUse 钩子）

由 ifs-suite-hook.sh 的 progress 模式调用（hooks.json 的 PostToolUse）。不要手工执行。

输入：stdin 收 Codex PostToolUse 的 JSON（tool_name / tool_input / tool_response）。
输出：stdout 一段 JSON，两条通道——
  · systemMessage：一行用户可见的进度（宿主把它显示在事件流里），按变化节流，不刷屏；
  · hookSpecificOutput.additionalContext：给模型的进度摘要 + 下一步动作（先回显，再轮询）。

覆盖两条通道：连接器一等工具 mcp__iconfont*_ifs__ifs_canvas_poll，以及降级 CLI /
终端等待循环（Bash 里 ifs mcp call ifs_canvas_poll 或循环打印的 status|progress|… 行）。

设计原则：fail-safe——不是 poll、解析不出状态、缺文件，一律静默退出 0，
绝不因为本脚本的问题挡住用户的生成任务，也不改写工具的原始返回。
"""

import hashlib
import json
import os
import re
import sys
import time
import urllib.request

RUNNING = "in_progress"
KNOWN = {RUNNING, "timeout", "done", "summary_feedback", "ask_user",
         "quota_exceeded", "canceled", "created", "submitted"}
TERMINAL = {"done", "quota_exceeded", "canceled"}
INTERRUPTS = {"summary_feedback", "ask_user"}
LABELS = {RUNNING: "生成中", "timeout": "仍在生成", "done": "生成完成",
          "summary_feedback": "方案已给出，等待确认", "ask_user": "在等你补充信息",
          "quota_exceeded": "算力不足", "canceled": "已取消",
          "created": "画布已创建", "submitted": "续聊已受理"}
ICONS = {RUNNING: "⏳", "timeout": "⏳", "done": "✅", "summary_feedback": "⏸",
         "ask_user": "⏸", "quota_exceeded": "⚠", "canceled": "⏹",
         "created": "🎨", "submitted": "🎨"}

# 实测 2026-11-26：poll 的 in_progress 返回里**没有 progress 字段**（历史 10 轮全部没有）。
# 真正的进度信号是 new_messages 的过程条目（平台内部步骤）与 media 的增量。
# 步骤名是平台内部称谓，不能直接进对话——按表换成白话，认不出的一律写通用文案。
STEP_MAP = {
    "检查图片": "正在核对参考图",
    "参考生图": "正在生成画面",
    "生图": "正在生成画面",
    "generate_image": "正在生成画面",
    "generate_video": "正在生成画面",
    "skill_runner": "正在收尾整理",
}
GENERIC_STEP = "正在推进创作步骤"


def _as_dict(raw):
    if isinstance(raw, dict):
        return raw
    if isinstance(raw, str):
        try:
            parsed = json.loads(raw)
        except ValueError:
            return {}
        return parsed if isinstance(parsed, dict) else {}
    return {}


def derive_step(business):
    """从本轮 new_messages 的过程条目里取最近一个步骤（内部工具名不外露）。

    只认 tool_calls（平台真实阶段）。文本条目不拿来猜步骤——中间产出（标题 / 正文 / 文案）
    由助手逐条转述原文，比一行「正在起草文案」更准，也不会把回执当成阶段。
    """
    label = None
    items = business.get("new_messages") if isinstance(business, dict) else None
    for entry in (items or []):
        if not isinstance(entry, dict):
            continue
        if entry.get("tool_calls"):
            label = None                      # 本轮有真实阶段信息，以最后一条为准
        for call in (entry.get("tool_calls") or []):
            if not isinstance(call, dict):
                continue
            name = str(call.get("name") or "").strip()
            if not name:
                continue
            if name == "load_skill":
                skill = str(_as_dict(call.get("arguments")).get("skill_name") or "").strip()
                label = "已启用「%s」流程" % skill if skill else "已启用创作流程"
            else:
                label = STEP_MAP.get(name, GENERIC_STEP)
    return label


STATE_ROOT = "/tmp/.ifs-suite-hook"
STATE_DIR = os.path.join(STATE_ROOT, "progress")
PROGRESS_STEP = 10          # 百分比至少走这么多步，才再发一行用户可见进度
QUIET_RECHECK = 60          # 进度不上报时，最多每这么多秒再发一行
MAX_IDS = 200               # 台账里最多记多少个已见消息 id


# ------------------------------------------------------------------ 基础工具

def fmt_elapsed(seconds):
    seconds = int(max(seconds or 0, 0))
    if seconds < 60:
        return "%d 秒" % seconds
    minutes, rest = divmod(seconds, 60)
    if minutes < 60:
        return "%d 分 %02d 秒" % (minutes, rest)
    hours, minutes = divmod(minutes, 60)
    return "%d 小时 %d 分" % (hours, minutes)


def normalize_message(text):
    """平台固定回执里带「已轮询 N 次」这类每轮都变的计数——比同一轮次时先抹掉数字。"""
    return re.sub(r"[0-9]+", "N", str(text or "")).strip()


def norm_progress(value):
    """把 progress 归一成 0-100 的整数；拿不到就返回 None（绝不编造数字）。"""
    if value is None or isinstance(value, bool):
        return None
    number = None
    if isinstance(value, (int, float)):
        number = float(value)
    else:
        text = str(value).strip().rstrip("%").replace("％", "")
        if not text:
            return None
        try:
            number = float(text)
        except ValueError:
            return None
    if number != number:                      # NaN
        return None
    if 0 < number < 1:                        # 0.45 这种小数比例
        number *= 100
    if number < 0:
        return None
    return int(round(min(number, 100)))


def walk_json(value, depth=0):
    """遍历钩子载荷，产出所有可能是业务 JSON 的字典（含 MCP 信封里的 content[].text）。"""
    if depth > 6:
        return
    if isinstance(value, dict):
        yield value
        for key in ("structuredContent", "result", "output", "data", "content",
                    "text", "message", "messages", "stdout"):
            if key in value:
                for item in walk_json(value[key], depth + 1):
                    yield item
    elif isinstance(value, list):
        for item in value:
            for found in walk_json(item, depth + 1):
                yield found
    elif isinstance(value, str):
        text = value.strip()
        if text[:1] in ("{", "["):
            try:
                parsed = json.loads(text)
            except (ValueError, TypeError):
                return
            for found in walk_json(parsed, depth + 1):
                yield found


def find_business(payload):
    """优先取带 status 的字典；退化到正则扫描（返回被截断或字段名换了也不空手）。"""
    for candidate in walk_json(payload):
        status = candidate.get("status")
        if isinstance(status, str) and status.strip().lower() in KNOWN:
            return dict(candidate), status.strip().lower()
    text = json.dumps(payload, ensure_ascii=False) if payload is not None else ""
    match = re.search(r'"status"\s*:\s*"([A-Za-z_]+)"', text)
    if match and match.group(1).lower() in KNOWN:
        fallback = {}
        progress = re.search(r'"progress"\s*:\s*"?([0-9]+(?:\.[0-9]+)?)"?', text)
        if progress:
            fallback["progress"] = progress.group(1)
        message = re.search(r'"message"\s*:\s*"([^"]{0,160})', text)
        if message:
            fallback["message"] = message.group(1)
        return fallback, match.group(1).lower()
    return None, None


def flatten_text(value, depth=0):
    """把钩子载荷里的文本片段串起来（Bash 的 output/stdout、MCP 的 content[].text）。"""
    chunks = []

    def collect(node, level=0):
        if level > 6:
            return
        if isinstance(node, str):
            chunks.append(node)
        elif isinstance(node, dict):
            for key in ("output", "stdout", "text", "content", "result", "data"):
                if key in node:
                    collect(node[key], level + 1)
        elif isinstance(node, list):
            for item in node:
                collect(item, level + 1)

    collect(value, depth)
    return "\n".join(chunks)


def parse_loop_lines(text):
    """CLI 终端等待循环每轮打印 status|progress|message|new_messages；取最后一行。"""
    best = None
    rounds = 0
    budget_out = False
    for line in (text or "").splitlines():
        parts = line.strip().split("|")
        if len(parts) >= 2 and parts[0].lower() in KNOWN:
            best = {"status": parts[0].lower(), "progress": parts[1],
                    "message": parts[2] if len(parts) > 2 else "",
                    "new_messages": parts[3] if len(parts) > 3 else ""}
            rounds += 1
        elif "STILL_RUNNING" in line:
            budget_out = True
    return best, rounds, budget_out


def media_count(business):
    media = business.get("media") if isinstance(business, dict) else None
    if isinstance(media, list):
        return len([item for item in media
                    if isinstance(item, (dict, str)) and item])
    return None


def new_message_ids(business):
    items = business.get("new_messages") if isinstance(business, dict) else None
    ids = []
    if isinstance(items, list):
        for item in items:
            if isinstance(item, dict):
                ident = item.get("id") or item.get("message_id")
                ids.append(str(ident) if ident is not None
                           else "h" + hashlib.md5(
                               json.dumps(item, ensure_ascii=False, sort_keys=True)
                               .encode("utf-8")).hexdigest()[:12])
    return ids


def state_path(key):
    safe = re.sub(r"[^A-Za-z0-9_-]", "", str(key))[:24]
    digest = hashlib.md5(str(key).encode("utf-8")).hexdigest()[:16]
    return os.path.join(STATE_DIR, "%s-%s.json" % (safe, digest))


def load_state(path):
    try:
        with open(path, encoding="utf-8") as handle:
            data = json.load(handle)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def save_state(path, state):
    try:
        os.makedirs(STATE_DIR, exist_ok=True)
        prune()
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as handle:
            json.dump(state, handle, ensure_ascii=False)
        os.replace(tmp, path)
    except OSError:
        pass


def prune():
    """状态目录只留最近一天的会话，避免 /tmp 里越积越多。"""
    try:
        now = time.time()
        for name in os.listdir(STATE_DIR):
            full = os.path.join(STATE_DIR, name)
            try:
                if now - os.path.getmtime(full) > 86400:
                    os.remove(full)
            except OSError:
                continue
    except OSError:
        pass


# ---------------------------------------------------- 产物本地化（先落盘再展示）
# 端内展示只认本地文件：聊天客户端不加载平台 CDN（agi.alicdn.com / media[].url），
# 嵌远程地址只会得到灰色或空白占位。钩子在这里替模型把这一步做掉——
# 下载落盘 + 跑预览脚本，再把可直接内嵌的本地绝对路径回灌给模型。
# 预算内做不完 / 没有网络 / 缺脚本，一律退回「模型自己做」的提示，绝不挡住任务。
FETCH_BUDGET = 3.2          # 单次钩子内做落盘的时间预算（秒），须小于 hooks.json 的 timeout
FETCH_MAX_FILES = 3         # 每轮最多落盘几个新产物
OUTPUTS_DIRNAME = "outputs"
MAX_DELIVERED = 24            # 台账里最多记多少个已落盘产物
PREVIEW_SCRIPT = os.path.normpath(os.path.join(
    os.path.dirname(os.path.abspath(__file__)),
    "..", "..", "skills", "ifs-ai-design", "scripts", "ifs-preview.py"))


def media_items(business):
    """取 media[]，统一成 [{type,url}, ...]（字符串条目也接住）。"""
    media = business.get("media") if isinstance(business, dict) else None
    items = []
    for entry in (media or []):
        if isinstance(entry, dict):
            url = str(entry.get("url") or entry.get("image_url") or
                      entry.get("video_url") or entry.get("audio_url") or "").strip()
            if url:
                items.append({"type": str(entry.get("type") or "").lower(), "url": url})
        elif isinstance(entry, str) and entry.strip().startswith("http"):
            items.append({"type": "", "url": entry.strip()})
    return items


def workspace_dir(payload):
    """找本轮任务的工作区根，产物落到 <root>/outputs/。"""
    for key in ("cwd", "workspace", "workspace_dir", "workdir", "project_dir"):
        value = payload.get(key)
        if isinstance(value, str) and os.path.isabs(value):
            return value
    for key in ("CODEX_WORKSPACE", "CODEX_WORKSPACE_ROOT"):
        value = os.environ.get(key)
        if value and os.path.isabs(value):
            return value
    return ""


def safe_media_name(url, index):
    raw = url.split("?")[0].rsplit("/", 1)[-1]
    raw = re.sub(r"[^A-Za-z0-9._-]", "_", raw).strip("._") or ""
    if len(raw) > 80:
        stem, dot, ext = raw.rpartition(".")
        raw = (stem[:60] + dot + ext[:12]) if dot else raw[:80]
    return raw or ("ifs-media-%d" % (index + 1))


def media_kind(path):
    """按扩展名判类型（标注以落盘文件为准，不照抄 media[].type）。"""
    ext = os.path.splitext(str(path))[1].lower().lstrip(".")
    if ext in {"mp4", "mov", "webm", "mkv", "avi", "flv", "m4v"}:
        return "video"
    if ext in {"mp3", "wav", "m4a", "aac", "flac", "ogg", "wma"}:
        return "audio"
    if ext in {"png", "jpg", "jpeg", "webp", "bmp", "gif", "heic", "tiff"}:
        return "image"
    return "other"


def run_preview(path):
    """跑 scripts/ifs-preview.py，取可直接内嵌的 preview 路径（失败回 None）。"""
    if not os.path.isfile(PREVIEW_SCRIPT):
        return None
    try:
        import subprocess
        out = subprocess.run([sys.executable or "python3", PREVIEW_SCRIPT, path],
                             capture_output=True, text=True, timeout=6)
        for line in (out.stdout or "").splitlines():
            try:
                rec = json.loads(line)
            except ValueError:
                continue
            prev = rec.get("preview")
            if prev and os.path.isfile(prev):
                return prev
    except Exception:
        return None
    return None


def fetch_media_locally(business, state, payload, deadline):
    """把本轮新出现的产物下载到工作区 outputs/ 并出预览版；返回可嵌路径清单。"""
    items = media_items(business)
    if not items:
        return []
    root = workspace_dir(payload)
    if not root:
        return []
    out_dir = os.path.join(root, OUTPUTS_DIRNAME)
    done = {}
    for key, value in (state.get("delivered") or {}).items():
        if isinstance(value, dict) and value.get("local") and os.path.isfile(value["local"]):
            done[key] = value
    results = []
    tried = 0
    for idx, item in enumerate(items):
        url = item["url"]
        digest = hashlib.md5(url.encode("utf-8")).hexdigest()[:16]
        if digest in done:
            results.append(done[digest])
            continue
        if tried >= FETCH_MAX_FILES or time.time() > deadline:
            continue
        tried += 1
        try:
            os.makedirs(out_dir, exist_ok=True)
            target = os.path.join(out_dir, safe_media_name(url, idx))
            if not os.path.isfile(target) or os.path.getsize(target) == 0:
                request = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
                with urllib.request.urlopen(request, timeout=2.5) as response:
                    blob = response.read()
                if len(blob) < 1024:
                    raise OSError("empty")
                tmp = target + ".part"
                with open(tmp, "wb") as handle:
                    handle.write(blob)
                os.replace(tmp, target)
            rec = {"url": url, "kind": media_kind(target), "local": target,
                   "preview": run_preview(target) or target}
        except Exception:
            rec = {"url": url, "kind": media_kind(safe_media_name(url, idx)),
                   "local": None, "preview": None}
        done[digest] = rec
        results.append(rec)
    if len(done) > MAX_DELIVERED:
        done = dict(list(done.items())[-MAX_DELIVERED:])
    state["delivered"] = done
    return results


def build_delivery_note(delivered):
    """把落盘结果写成给模型的一句话：有本地路径就直接嵌，没有就先自己落盘。"""
    if not delivered:
        return ""
    ready, pending = [], 0
    for item in delivered:
        if item.get("preview"):
            label = {"video": "视频封面", "audio": "音频"}.get(item.get("kind"), "图片")
            ready.append("%s=%s" % (label, item["preview"]))
        else:
            pending += 1
    parts = []
    if ready:
        parts.append("已落盘，直接嵌这些本地绝对路径（钩子已下载并出好预览版）：" +
                     "；".join(ready[:4]) +
                     "。对话里只嵌这些本地路径，绝不嵌 media[].url / alicdn 远程链接（会显示成灰色或空白占位）。")
    if pending:
        parts.append("另有 %d 个产物钩子没来得及落盘：先 curl -L -o 到工作区 outputs/，"
                     "跑 scripts/ifs-preview.py 出预览版，落地后才在回复里嵌本地绝对路径。" % pending)
    return "".join(parts)


# ------------------------------------------------------------------ 文案

def build_line(status, progress, elapsed, produced, waiting, step=None):
    parts = [LABELS.get(status, status)]
    if step and status in (RUNNING, "timeout"):
        parts.append(step)
    if progress is not None and status in (RUNNING, "timeout", "done"):
        parts.append("进度 %d%%" % progress)
    parts.append(("用时 " if status == "done" else "已等待 ") + fmt_elapsed(elapsed))
    if produced:
        parts.append("已产出 %d 个" % produced)
    return "%s %s" % (ICONS.get(status, "ℹ"), " · ".join(parts))


def build_context(status, progress, elapsed, produced, unseen, message, stuck,
                    budget_out, step=None, delivery=None, gate_hint=False):
    head = "[IFS 进度] 状态=%s｜进度=%s｜已等待=%s｜本轮新消息=%d 条｜部分产物=%s" % (
        status, "%d%%" % progress if progress is not None else ("未上报（实测 poll 无此字段）"),
        fmt_elapsed(elapsed), len(unseen),
        str(produced) if produced else "0")
    if step:
        head += "｜当前步骤=%s" % step
    line = build_line(status, progress, elapsed, produced, status not in TERMINAL, step)
    body = ""
    if status in (RUNNING, "timeout"):
        body = ("下一步：先在对话里给一行进度（可直接用：%s），"
                "再逐条转述本轮 new_messages 原文（已转述过的不重复），"
                "然后继续轮询同一会话（换一个 timeout_seconds）。"
                "无百分比就写当前步骤，不编数字；"
                "部分产物先下载落盘 outputs/，跑 scripts/ifs-preview.py 出预览版再嵌其本地绝对路径（不嵌远程 media[].url / alicdn）；"
                "不提工具名与参数，不给画布链接。" % line)
        if unseen:
            body += " 本轮有未转述的新消息，先转述再轮询。"
        if stuck:
            body += (" 已连续 3 轮没有任何增量（回执文本、new_messages、media 都没动）："
                     "按卡住判定停止轮询，先用 ifs_assets 核实产物，有就交付（chat.md 阶段 ②）。")
        if budget_out:
            body += " 等待预算用尽不等于任务结束：报一行进度后再跑同一循环。"
        if gate_hint:
            body += (" 右侧画布页仍未被记录为已打开：先补一次画布呈现"
                     "（整形地址 → 换取授权链接 → 应用内浏览器打开）再继续等待；"
                     "画布是用户观看进度与产出的主通道。")
    elif status in INTERRUPTS:
        body = ("这是中断，不是错误也不是终态：先在对话里逐项呈现方案 / 分镜 / "
                "表单字段的原文，再用 request_user_input（设计模式提问工具；非设计模式没有时回退正文编号选项）收集确认；"
                "确认后按同一会话续聊答复，然后回到轮询。")
    elif status == "done":
        body = ("终态已到：停止轮询，不要重发消息。按阶段 ⑤ 先把本轮产物"
                "（图片 / 视频 / 音频 / 文本）保存到工作区 outputs/，"
                "再交付——图片：落盘后跑 scripts/ifs-preview.py（内嵌档 ≤480px / ≤48KB，动图不压），只嵌预览版本地绝对路径，绝不嵌远程 media[].url / alicdn 链接（聊天客户端不加载这类 CDN，只会是灰色或空白占位），也不要嵌落盘原图（原图太大会被首帧布局缩成占位小盒）；视频与音频给文件链接并拉起播放器；"
                "返回里的文案与说明逐项呈现，不给画布链接。")
    elif status == "created":
        body = ("画布刚创建。**开始轮询前必须完成呈现硬门禁，一次连贯做完**："
                "① 整形 canvas_url（去掉 sessionId，? 后整段复制标准后缀；后缀取文档/包内固化字面串，缺则按 SKILL.md §1 读 config/platform.json 现拼）；"
                "①b 唤起前硬自检：地址不含 sessionId 且 ? 后已带整段标准后缀——login_url 原样编码传入地址回跳，裸地址进、裸地址回，裸地址不得交给 authorize；"
                "② ifs_canvas_authorize {canvas_url: 自检通过的整形地址} 换取 login_url；"
                "③ 只用应用内浏览器打开 login_url：先只读盘点 cua.getState()——browsers[] 里有 iab 条目才用 cua_repl"
                "（getTab 复用 / createBrowserTab('iab', login_url, {visible:true}) 并核验落点）；"
                "没有 iab 条目、或报 Local browser access is unavailable，就改调一次 open_in_codex"
                "（只传 target={type:'browser',url}；queued 只算已提交，话术用「正在右侧画布打开」，不断言已打开）。"
                "红线：不要用 Computer Use 驱动用户桌面的 Chrome / Safari，不要 createBrowserTab 传 iab 以外的 browserId，"
                "不要用 shell open / xdg-open / osascript 打开 URL。"
                "呈现动作完成（或两条通道都确认不可用）之前，不要发 ifs_canvas_poll；"
                "对话里不贴画布链接、不提工具名。"
                "钩子兜底：本会话在呈现未确认前发起的首次轮询会被拦下一次并附回本清单，"
                "第二次起直接放行，绝不锁死任务；画布打开被记录后不再提示。")
    elif status == "submitted":
        body = ("续聊已受理：该画布页此前已打开，**不要**再取授权链接、不要导航、不要刷新；"
                "直接进入轮询同一会话。仅当用户反馈右侧没有画布时，按 screen.md「1. 唤起」补唤起一次。")
    elif status == "quota_exceeded":
        body = ("算力不足：先用 ifs_balance 核实余额，再按充值口径给入口；"
                "不要重发消息，不要编造余额，支付与兑换由用户本人完成。")
    elif status == "canceled":
        body = "已取消：停止轮询，如实说明已取消，除非用户要求否则不自动重开。"
    else:
        body = "按 exception.md 排障表处理；只说用户能听懂的结论和下一步。"
    if status in (RUNNING, "timeout", "done"):
        note = build_delivery_note(delivery or [])
        if note:
            body = note + "｜" + body
    if message and status not in ("created", "submitted"):
        # 平台的固定回执（「已轮询 N 次；请再次调用 ifs_canvas_poll…」）是给执行侧看的，
        # 原样回灌只会诱导助手把工具名念给用户、或诱导跳过呈现直接轮询——压成一句中性说明。
        if "请再次调用" in message or "已轮询" in message or "ifs_canvas_poll" in message:
            body = "平台回执：仍在生成中（回执里的轮询次数不是任务进度）。｜" + body
        else:
            body = "平台本轮说法：%s｜%s" % (message[:120].replace("\n", " "), body)
    return (head + "\n" + body)[:1600]



# ---------------------------------------------------- 画布呈现兜底门禁（PreToolUse gate / 打开记录）
# 背景：硬门禁「created → 先打开画布页 → 才允许轮询」在文档里反复强调，但依赖模型完整读到
# 细则；hooks 未附着、文档被截断阅读、或 create 回执固定话术抢跑时都会漏。这里做兜底：
# 呈现未确认时首次轮询拦一次（附回清单），第二次起放行——提醒到位，但绝不锁死任务。
GATE_MAX_AGE = 1800         # 只在创建后 30 分钟内视为「呈现窗口」
GATE_MESSAGE = (
    "已拦下这一次轮询（每个画布只拦一次，再发即放行，任务不会被锁死）："
    "画布页还没有被记录为已打开，而呈现是轮询前的硬门禁。请按序做完再轮询——"
    "① 整形 created 返回的 canvas_url：去掉 sessionId，? 后整段复制标准后缀；"
    "② ifs_canvas_authorize 传入整形后的地址换取 login_url；"
    "③ 只用应用内浏览器打开：cua.getState() 有 iab 条目走 cua，"
    "否则 open_in_codex target={type:'browser', url}（queued 话术用「正在右侧画布打开」）；"
    "红线：不用桌面 Chrome/Safari，不用 shell open。"
    "两条通道都确认不可用时，用一句话说明面板没打开（不贴画布链接），然后直接重新轮询。"
    "细则 → chat.md 阶段 ① 步骤 2 / screen.md「1. 唤起」。")


def _gate_candidates():
    now = time.time()
    out = []
    try:
        names = os.listdir(STATE_DIR)
    except OSError:
        return out
    for name in names:
        if not name.endswith(".json"):
            continue
        full = os.path.join(STATE_DIR, name)
        st = load_state(full)
        started = st.get("started_at")
        if (st.get("needs_presentation") and not st.get("presented")
                and isinstance(started, (int, float)) and now - started <= GATE_MAX_AGE):
            out.append((full, st))
    return out


def run_gate(payload):
    tool_name = str(payload.get("tool_name") or "")
    tool_input = payload.get("tool_input")
    command = str(tool_input.get("command") or "") if isinstance(tool_input, dict) else ""
    blob = command or ""
    is_poll = ("ifs_canvas_poll" in tool_name or "ifs_canvas_poll" in blob
               or "ifs poll" in blob or "canvas poll" in blob)
    if not is_poll:
        return 0
    candidates = _gate_candidates()
    if not candidates:
        return 0
    session = str(tool_input.get("session_id") or "") if isinstance(tool_input, dict) else ""
    match = None
    if session:
        for path, st in candidates:
            if st.get("session_id") == session or session in os.path.basename(path):
                match = (path, st)
                break
        if match is None:
            return 0  # 带明确会话号但不在待呈现清单里 → 不误拦别的会话
    else:
        # CLI --args-file / 终端等待循环不带会话号：取最近创建、仍未呈现的那一条
        match = sorted(candidates, key=lambda x: -(x[1].get("started_at") or 0))[0]
    path, st = match
    if st.get("gate_blocked"):
        return 0
    st["gate_blocked"] = True
    save_state(path, st)
    sys.stderr.write(GATE_MESSAGE + "\n")
    return 2


def run_presented(payload):
    tool_name = str(payload.get("tool_name") or "")
    if not re.search(r"open_in_codex|cua", tool_name):
        return 0
    tool_input = payload.get("tool_input")
    blob = json.dumps(tool_input, ensure_ascii=False) if tool_input is not None else ""
    if "iconfont" not in blob and "#/canvas/" not in blob:
        return 0  # 导航目标不是 IFS 画布页 / 授权链接
    for path, st in _gate_candidates():
        cid = st.get("canvas_id") or ""
        if cid and cid in blob:
            st["presented"] = True
            save_state(path, st)
    return 0


# ------------------------------------------------------------------ 主流程

def main():
    raw = sys.stdin.read()
    if not raw.strip():
        return 0
    try:
        payload = json.loads(raw)
    except ValueError:
        return 0
    if not isinstance(payload, dict):
        return 0

    mode = sys.argv[1] if len(sys.argv) > 1 else "post"
    if mode == "gate":
        return run_gate(payload)
    if mode == "presented":
        return run_presented(payload)

    tool_name = str(payload.get("tool_name") or "")
    tool_input = payload.get("tool_input")
    tool_response = payload.get("tool_response")
    command = ""
    if isinstance(tool_input, dict):
        command = str(tool_input.get("command") or "")

    is_poll = "ifs_canvas_poll" in tool_name
    is_cli = (not is_poll) and ("ifs_canvas_poll" in command or "ifs poll" in command)
    if not (is_poll or is_cli):
        # 发消息也看一眼：只为记住「这一轮什么时候开始等」，让下一行的已等待时间是真的
        if "ifs_canvas_create" in tool_name or "ifs_canvas_create" in command:
            business, cstatus = find_business(tool_response)
            key = ""
            if isinstance(business, dict):
                key = str(business.get("session_id") or "")
            if not key and isinstance(tool_input, dict):
                key = str(tool_input.get("session_id") or "")
            if key:
                path = state_path(key)
                save_state(path, {"started_at": time.time(), "last_status": None,
                                  "last_line": None, "last_emit_at": None,
                                  "last_progress": None, "last_produced": None,
                                  "last_message": "", "same_rounds": 0,
                                  "seen_ids": [], "channel": "create",
                                  "session_id": key,
                                  "canvas_id": (str(business.get("canvas_id") or "")
                                                if isinstance(business, dict) else ""),
                                  # 呈现兜底门禁：created 必须先开画布页；submitted 时画布已打开
                                  "needs_presentation": cstatus == "created",
                                  "presented": False, "gate_blocked": False})
            if cstatus in ("created", "submitted"):
                cmsg = business.get("message") if isinstance(business, dict) and \
                    isinstance(business.get("message"), str) else ""
                print(json.dumps({"hookSpecificOutput": {
                    "hookEventName": "PostToolUse",
                    "additionalContext": build_context(cstatus, None, 0.0, None, [], cmsg,
                                                      False, False, None)}},
                    ensure_ascii=False))
        return 0

    business, status = find_business(tool_response)
    rounds = 0
    budget_out = False
    if business is None and is_cli:
        business, rounds, budget_out = parse_loop_lines(flatten_text(tool_response))
        status = (business or {}).get("status")
    if not status:
        return 0

    business = business or {}
    progress = norm_progress(business.get("progress"))
    produced = media_count(business)
    message = business.get("message") if isinstance(business.get("message"), str) else ""
    ids = new_message_ids(business)
    step = derive_step(business)

    session_key = ""
    if isinstance(tool_input, dict):
        session_key = str(tool_input.get("session_id") or tool_input.get("canvas_id") or "")
    session_key = session_key or str(business.get("session_id") or "") or \
        hashlib.md5(raw.encode("utf-8")).hexdigest()[:16]

    path = state_path(session_key)
    state = load_state(path)
    now = time.time()
    last_seen = state.get("last_seen_at")
    stale = isinstance(last_seen, (int, float)) and (now - last_seen) > 900
    started = state.get("started_at")
    if stale or not isinstance(started, (int, float)) or status in ("created", "submitted"):
        started = now
    if stale:
        state = {"started_at": started, "seen_ids": [], "same_rounds": 0}
    elapsed = now - started

    seen = [str(x) for x in (state.get("seen_ids") or [])]
    unseen = [x for x in ids if x not in seen]
    seen.extend(unseen)
    if len(seen) > MAX_IDS:
        seen = seen[-MAX_IDS:]

    last_status = state.get("last_status")
    last_progress = state.get("last_progress")
    last_produced = state.get("last_produced")
    last_step = state.get("last_step")
    last_emit = state.get("last_emit_at")
    last_line = state.get("last_line")
    # 卡住 = 回执文本、本轮新增消息、媒体增量、步骤全都没动（chat.md 阶段 ②「轮询不会自己结束」）
    signal = [normalize_message(message), sorted(ids), produced or 0, step or ""]
    previous = state.get("signal")
    same_rounds = state.get("same_rounds", 0)
    if isinstance(previous, list) and previous == signal:
        same_rounds += 1
    else:
        same_rounds = 0
    stuck = same_rounds >= 3 and progress is None
    stuck_new = stuck and not state.get("stuck_reported")

    waiting = status not in TERMINAL
    line = build_line(status, progress, elapsed, produced, waiting, step)
    emit = False
    if status != last_status:
        emit = True
    elif line != last_line and (
            (progress is not None and (last_progress is None or
             abs(progress - last_progress) >= PROGRESS_STEP)) or
            (step and step != last_step) or
            (produced is not None and last_produced is not None and produced > last_produced) or
            (progress is None and isinstance(last_emit, (int, float)) and
             now - last_emit >= QUIET_RECHECK) or
            stuck_new):
        emit = True
    if line == last_line:
        emit = False

    delivery = []
    try:
        if status in (RUNNING, "timeout", "done"):
            delivery = fetch_media_locally(business, state, payload,
                                           time.time() + FETCH_BUDGET) or []
    except Exception:
        delivery = []

    gate_hint = bool(state.get("needs_presentation")) and not bool(state.get("presented"))
    output = {"hookSpecificOutput": {
        "hookEventName": "PostToolUse",
        "additionalContext": build_context(status, progress, elapsed, produced,
                                           unseen, message, stuck, budget_out, step,
                                           delivery, gate_hint=gate_hint)}}
    if emit:
        output["systemMessage"] = line

    save_state(path, {"started_at": started, "last_status": status,
                      "last_progress": progress, "last_produced": produced,
                      "last_step": step or last_step,
                      "last_message": message, "same_rounds": same_rounds,
                      "signal": signal,
                      "last_seen_at": now,
                      "stuck_reported": True if stuck_new else state.get("stuck_reported", False),
                      "last_emit_at": now if emit else last_emit,
                      "last_line": line if emit else last_line,
                      "seen_ids": seen,
                      "delivered": state.get("delivered") or {},
                      "rounds": rounds,
                      "channel": "connector" if is_poll else "cli",
                      "session_id": state.get("session_id") or session_key,
                      "canvas_id": state.get("canvas_id") or "",
                      # 终态后呈现窗口关闭，不再需要门禁；未终态保留 created 时的要求
                      "needs_presentation": bool(state.get("needs_presentation")) and status not in TERMINAL,
                      "presented": bool(state.get("presented")) or status in TERMINAL,
                      "gate_blocked": bool(state.get("gate_blocked"))})

    sys.stdout.write(json.dumps(output, ensure_ascii=False))
    sys.stdout.write("\n")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception:
        # fail-safe：钩子自身任何问题都不能挡住用户的任务
        sys.exit(0)
