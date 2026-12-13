#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""ifs-preview.py — 对话内预览素材预处理（图片预览版 / 视频封面帧）。

用法：
  python3 ifs-preview.py <媒体绝对路径> [<媒体绝对路径> ...] \
      [--max-edge 480] [--max-bytes 49152] [--poster-width 1280]

约定（与 chat.md 阶段 ⑤ 对齐）：
- 图片：`preview` 是**对话内嵌档**（不是交付档，交付一律给落盘原图的文件链接）。
  原图超过内嵌上限（字节 > max_bytes 或长边 > max_edge）时，在同目录生成
  <原名>-preview.jpg（JPEG，长边 <= max_edge，尽量 <= max_bytes）；未超上限则直接回原图路径。
  内嵌上限默认取 480px / 48KB（2026-12-10 二次收紧，原为 900px / 128KB、更早 1600px / 1MB）：
  宿主把消息渲染出来时先做首帧布局、图片才解码完，尺寸测量赶不上就退成占位小盒
  （切走再回来命中缓存才恢复）。这是概率性首帧竞态，没有稳定诱因——文件名中英文、
  同消息内大文件链接、单消息多图张数都实测无关，高负载时段复现率更高；像素量与字节数
  越小输得越少（900px/128KB 档实测仍偶发复现，480px/48KB 档实测首帧正常）。
  宿主不支持 `![alt](path =WxH)` 尺寸提示与 HTML <img> 显式宽高（实测直接渲染失败），
  显式声明尺寸的修法一律不要尝试。
- 动图例外：多帧 gif / 动画 webp 不压缩（压成 JPEG 会丢动画），preview 直接回原图路径。
- 视频：尽力生成 <原名>-poster.jpg（默认取 1s 处画面，宽 <= poster-width）；
  preview 回封面路径，视频本体仍走文件链接交付。
- 音频 / 其他：preview 为 null。
- 尽力而为：任何一步失败都不抛错退出，只在 note 里说明；退出码恒为 0。
输出：每个输入一行 JSON：
  {"source": "...", "kind": "image|video|audio|other",
   "preview": "<可在对话内嵌入的本地绝对路径>|null", "note": "..."}
"""

import argparse
import json
import os
import shutil
import struct
import subprocess
import sys

IMAGE_EXT = {"png", "jpg", "jpeg", "webp", "bmp", "gif", "heic", "tiff"}
VIDEO_EXT = {"mp4", "mov", "webm", "mkv", "avi", "flv", "m4v"}
AUDIO_EXT = {"mp3", "wav", "m4a", "aac", "flac", "ogg", "wma"}


def kind_of(path):
    ext = os.path.splitext(path)[1].lower().lstrip(".")
    if ext in IMAGE_EXT:
        return "image"
    if ext in VIDEO_EXT:
        return "video"
    if ext in AUDIO_EXT:
        return "audio"
    return "other"


def image_size(path):
    """返回 (w, h) 或 None。优先 Pillow，其次 sips，再次读文件头。"""
    try:
        from PIL import Image  # type: ignore
        with Image.open(path) as im:
            return im.size
    except Exception:
        pass
    if sys.platform == "darwin" and shutil.which("sips"):
        try:
            out = subprocess.run(
                ["sips", "-g", "pixelWidth", "-g", "pixelHeight", path],
                capture_output=True, text=True, timeout=10).stdout
            ws = [int(l.split(":")[1]) for l in out.splitlines() if "pixelWidth" in l]
            hs = [int(l.split(":")[1]) for l in out.splitlines() if "pixelHeight" in l]
            if ws and hs:
                return ws[0], hs[0]
        except Exception:
            pass
    try:
        with open(path, "rb") as f:
            head = f.read(32)
            if head.startswith(b"\x89PNG\r\n\x1a\n") and len(head) >= 24:
                w, h = struct.unpack(">II", head[16:24])
                return w, h
            if head.startswith(b"GIF8"):
                w, h = struct.unpack("<HH", head[6:10])
                return w, h
    except Exception:
        pass
    return None


def is_animated(path):
    """多帧 gif / 动画 webp 返回 True（这类不做内嵌压缩）。判不出时：gif 保守按动图处理。"""
    ext = os.path.splitext(path)[1].lower().lstrip(".")
    if ext not in ("gif", "webp"):
        return False
    try:
        from PIL import Image  # type: ignore
        with Image.open(path) as im:
            return getattr(im, "n_frames", 1) > 1
    except Exception:
        return ext == "gif"


def make_image_preview(path, max_edge, max_bytes):
    size = image_size(path)
    nbytes = os.path.getsize(path)
    ext = os.path.splitext(path)[1].lower().lstrip(".")
    if is_animated(path):
        # 动图压成 JPEG 会丢帧，宁可回原图路径（宿主按原图渲染，动画保住）
        return path, "animated_keep_source"
    over = (nbytes > max_bytes) or (size is not None and max(size) > max_edge)
    if not over:
        return path, "within_cap"
    stem = os.path.splitext(path)[0]
    out = stem + "-preview.jpg"
    # 1) Pillow
    try:
        from PIL import Image  # type: ignore
        with Image.open(path) as im:
            im.load()
            if im.mode not in ("RGB", "L"):
                bg = Image.new("RGB", im.size, (255, 255, 255))
                rgba = im.convert("RGBA")
                bg.paste(rgba, mask=rgba.split()[-1])
                im = bg
            else:
                im = im.convert("RGB")
            im.thumbnail((max_edge, max_edge))
            q = 82
            while True:
                im.save(out, "JPEG", quality=q, optimize=True)
                if os.path.getsize(out) <= max_bytes or q <= 60:
                    break
                q -= 10
            return out, "pillow"
    except Exception:
        pass
    # 2) sips (macOS)
    if sys.platform == "darwin" and shutil.which("sips"):
        try:
            edge = size[0] if size else 0
            long_edge = max(size) if size else 0
            target = min(max_edge, long_edge) if long_edge else max_edge
            subprocess.run(["sips", "-s", "format", "jpeg", "-s", "formatOptions", "82",
                            "--resampleWidth", str(target), path, "--out", out],
                           capture_output=True, timeout=30)
            if os.path.exists(out):
                if os.path.getsize(out) > max_bytes:
                    subprocess.run(["sips", "-s", "format", "jpeg", "-s", "formatOptions", "68",
                                    "--resampleWidth", str(max(240, target // 2)), path, "--out", out],
                                   capture_output=True, timeout=30)
                return out, "sips"
        except Exception:
            pass
    # 3) ImageMagick
    for tool in ("magick", "convert"):
        if shutil.which(tool):
            try:
                subprocess.run([tool, path, "-background", "white", "-flatten",
                                "-resize", "%dx%d>" % (max_edge, max_edge),
                                "-quality", "82", out], capture_output=True, timeout=60)
                if os.path.exists(out):
                    return out, "imagemagick"
            except Exception:
                pass
    return None, "no_backend"


def make_video_poster(path, poster_width):
    stem = os.path.splitext(path)[0]
    out = stem + "-poster.jpg"
    if shutil.which("ffmpeg"):
        for ss in ("1", "0.5", "0"):
            try:
                r = subprocess.run(
                    ["ffmpeg", "-y", "-ss", ss, "-i", path, "-frames:v", "1",
                     "-vf", "scale=%d:-2" % poster_width, "-q:v", "3", out],
                    capture_output=True, timeout=60)
                if r.returncode == 0 and os.path.exists(out) and os.path.getsize(out) > 0:
                    return out, "ffmpeg@%ss" % ss
            except Exception:
                pass
    if sys.platform == "darwin" and shutil.which("qlmanage"):
        try:
            tmpdir = stem + ".qltmp"
            os.makedirs(tmpdir, exist_ok=True)
            subprocess.run(["qlmanage", "-t", "-s", str(poster_width), "-o", tmpdir, path],
                           capture_output=True, timeout=30)
            cand = os.path.join(tmpdir, os.path.basename(path) + ".png")
            if os.path.exists(cand):
                shutil.move(cand, out)
                shutil.rmtree(tmpdir, ignore_errors=True)
                return out, "quicklook"
        except Exception:
            pass
    return None, "no_backend"


def main():
    ap = argparse.ArgumentParser(add_help=True)
    ap.add_argument("paths", nargs="+")
    # 内嵌档（对话里那张图）：默认 480px / 48KB，见模块 docstring 的测量竞态说明
    ap.add_argument("--max-edge", type=int, default=480)
    ap.add_argument("--max-bytes", type=int, default=49152)
    ap.add_argument("--poster-width", type=int, default=1280)
    args = ap.parse_args()
    for p in args.paths:
        p = os.path.abspath(p)
        rec = {"source": p, "kind": kind_of(p), "preview": None, "note": ""}
        if not os.path.exists(p):
            rec["note"] = "missing"
        elif rec["kind"] == "image":
            prev, note = make_image_preview(p, args.max_edge, args.max_bytes)
            rec["preview"], rec["note"] = prev, note
        elif rec["kind"] == "video":
            prev, note = make_video_poster(p, args.poster_width)
            rec["preview"], rec["note"] = prev, note
        else:
            rec["note"] = "no_preview_channel"
        print(json.dumps(rec, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
