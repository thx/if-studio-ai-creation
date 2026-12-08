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

RUNNING = "in_progress"
KNOWN = {RUNNING, "timeout", "done", "summary_feedback", "ask_user",
         "quota_exceeded", "canceled", "created", "submitted"}
TERMINAL = {"done", "quota_exceeded", "canceled"}
INTERRUPTS = {"summary_feedback", "ask_user"}
LABELS = {RUNNING: "生成中", "timeout": "仍在生成", "done": "生成完成",
          "summary_feedback": "方案已给出，等待确认", "ask_user": "在等你补充信息",
          "quota_exceeded": "算力不足", "canceled": "已取消"}
ICONS = {RUNNING: "⏳", "timeout": "⏳", "done": "✅", "summary_feedback": "⏸",
         "ask_user": "⏸", "quota_exceeded": "⚠", "canceled": "⏹"}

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


def build_context(status, progress, elapsed, produced, unseen, message, stuck, budget_out, step=None):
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
                "部分产物先落盘 outputs/ 再内嵌预览；"
                "不提工具名与参数，不给画布链接。" % line)
        if unseen:
            body += " 本轮有未转述的新消息，先转述再轮询。"
        if stuck:
            body += (" 已连续 3 轮没有任何增量（回执文本、new_messages、media 都没动）："
                     "按卡住判定停止轮询，先用 ifs_assets 核实产物，有就交付（chat.md 阶段 ②）。")
        if budget_out:
            body += " 等待预算用尽不等于任务结束：报一行进度后再跑同一循环。"
    elif status in INTERRUPTS:
        body = ("这是中断，不是错误也不是终态：先在对话里逐项呈现方案 / 分镜 / "
                "表单字段的原文，再用 request_user_input（设计模式提问工具；非设计模式没有时回退正文编号选项）收集确认；"
                "确认后按同一会话续聊答复，然后回到轮询。")
    elif status == "done":
        body = ("终态已到：停止轮询，不要重发消息。按阶段 ⑤ 先把本轮产物"
                "（图片 / 视频 / 音频 / 文本）保存到工作区 outputs/，"
                "再交付——图片先落盘再嵌本地绝对路径，视频与音频给文件链接并拉起播放器；"
                "返回里的文案与说明逐项呈现，不给画布链接。")
    elif status == "quota_exceeded":
        body = ("算力不足：先用 ifs_balance 核实余额，再按充值口径给入口；"
                "不要重发消息，不要编造余额，支付与兑换由用户本人完成。")
    elif status == "canceled":
        body = "已取消：停止轮询，如实说明已取消，除非用户要求否则不自动重开。"
    else:
        body = "按 exception.md 排障表处理；只说用户能听懂的结论和下一步。"
    if message:
        # 平台的固定回执（「已轮询 N 次；请再次调用 ifs_canvas_poll…」）是给执行侧看的，
        # 原样回灌只会诱导助手把工具名念给用户——压成一句中性说明。
        if "请再次调用" in message or "已轮询" in message:
            body = "平台回执：仍在生成中（回执里的轮询次数不是任务进度）。｜" + body
        else:
            body = "平台本轮说法：%s｜%s" % (message[:120].replace("\n", " "), body)
    return (head + "\n" + body)[:1200]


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
            business, _ = find_business(tool_response)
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
                                  "seen_ids": [], "channel": "create"})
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

    output = {"hookSpecificOutput": {
        "hookEventName": "PostToolUse",
        "additionalContext": build_context(status, progress, elapsed, produced,
                                           unseen, message, stuck, budget_out, step)}}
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
                      "rounds": rounds,
                      "channel": "connector" if is_poll else "cli"})

    sys.stdout.write(json.dumps(output, ensure_ascii=False))
    sys.stdout.write("\n")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception:
        # fail-safe：钩子自身任何问题都不能挡住用户的任务
        sys.exit(0)
