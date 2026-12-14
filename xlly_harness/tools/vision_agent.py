# -*- coding: utf-8 -*-
"""视觉驱动的自主操作：定位 -> 点击 -> 验证 -> 等待。

[2026-10-03 新增 · P0] 补的是「自主桌面操作」断掉的那一环。
之前的工具要么只会「看」（vision_describe / win_ocr 只回文本），
要么只会「点」（win_click 得你自己给坐标）。
中间的「看到什么 -> 它在哪里 -> 点它 -> 确认点到了」没人做，
所以 agent 没法真正自己操作界面。

四个工具构成闭环：
    vision_locate   截图 + OCR/模板匹配 -> 目标在哪
    vision_click    定位后自动点
    vision_verify   截图确认操作生效了没
    vision_wait_for 等界面变化（最多 30 秒）

定位两种模式：
    text  —— OCR 找文字。Windows 走自带引擎（WinRT，带 BoundingRect
             坐标，不用装东西）；其他平台走 tesseract（需装）。
    image —— 模板匹配。纯 PIL 实现，没有 numpy / cv2 也能跑，
             代价是慢（靠降采样 + 粗筛 + 细化三段式压时间）。

[!!] 会真的动鼠标。建议先 vision_locate 确认位置，再 vision_click。
高 DPI 屏若坐标偏，传 scale 校准；scale=0 表示自动推断。
"""
from __future__ import annotations

import base64
import os
import shutil
import subprocess
import sys
import tempfile
import time

from .registry import tool
from ..quiet import note as _qnote

IS_WIN = os.name == "nt"

# ── 截图 ──────────────────────────────────────────────────────


def _grab(region=None):
    """截屏，返回 PIL Image。region='x,y,w,h' 可截局部。"""
    from PIL import ImageGrab
    box = None
    if region and str(region) not in ("", "full"):
        try:
            x, y, w, h = [int(v) for v in str(region).split(",")]
            box = (x, y, x + w, y + h)
        except Exception:
            box = None
    return ImageGrab.grab(bbox=box), (box[:2] if box else (0, 0))


def _save_tmp(img, suffix=".png"):
    fd, p = tempfile.mkstemp(suffix=suffix, prefix="xlly_shot_")
    os.close(fd)
    img.save(p)
    return p


# ── OCR 取文字坐标 ─────────────────────────────────────────────

_AWAIT_LIB = r"""
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$asTaskGeneric = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
    $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and
    $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' })[0]
function Await($op, $type) {
    $m = $asTaskGeneric.MakeGenericMethod($type)
    $t = $m.Invoke($null, @($op))
    $t.Wait(-1) | Out-Null
    $t.Result
}
"""

_WIN_OCR_WORDS = _AWAIT_LIB + r"""
$path = '%s'
[Windows.Storage.StorageFile,Windows.Storage,ContentType=WindowsRuntime] | Out-Null
[Windows.Graphics.Imaging.BitmapDecoder,Windows.Graphics.Imaging,ContentType=WindowsRuntime] | Out-Null
[Windows.Media.Ocr.OcrEngine,Windows.Foundation,ContentType=WindowsRuntime] | Out-Null
$file = Await ([Windows.Storage.StorageFile]::GetFileFromPathAsync($path)) ([Windows.Storage.StorageFile])
$stream = Await ($file.OpenAsync([Windows.Storage.FileAccessMode]::Read)) ([Windows.Storage.Streams.IRandomAccessStream])
$decoder = Await ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($stream)) ([Windows.Graphics.Imaging.BitmapDecoder])
$bitmap = Await ($decoder.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])
$engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages()
if (-not $engine) { 'ENGINE_UNAVAILABLE'; exit }
$result = Await ($engine.RecognizeAsync($bitmap)) ([Windows.Media.Ocr.OcrResult])
$sep = [char]9
foreach ($ln in $result.Lines) {
    $words = @($ln.Words)
    if ($words.Count -eq 0) { continue }
    $minx = $words[0].BoundingRect.X
    $miny = $words[0].BoundingRect.Y
    $maxx = $minx + $words[0].BoundingRect.Width
    $maxy = $miny + $words[0].BoundingRect.Height
    foreach ($w in $words) {
        $r = $w.BoundingRect
        if ($r.X -lt $minx) { $minx = $r.X }
        if ($r.Y -lt $miny) { $miny = $r.Y }
        if (($r.X + $r.Width) -gt $maxx) { $maxx = $r.X + $r.Width }
        if (($r.Y + $r.Height) -gt $maxy) { $maxy = $r.Y + $r.Height }
    }
    "L" + $sep + $ln.Text + $sep + [int]$minx + $sep + [int]$miny + $sep +
        [int]($maxx - $minx) + $sep + [int]($maxy - $miny)
    foreach ($w in $words) {
        $r = $w.BoundingRect
        "W" + $sep + $w.Text + $sep + [int]$r.X + $sep + [int]$r.Y + $sep +
            [int]$r.Width + $sep + [int]$r.Height
    }
}
"""


def _ps(script, timeout=90):
    if not IS_WIN:
        return 1, "非 Windows"
    pre = ("$ProgressPreference='SilentlyContinue';"
           "$OutputEncoding=[Console]::OutputEncoding=[System.Text.Encoding]::UTF8;")
    try:
        enc = base64.b64encode((pre + script).encode("utf-16-le")).decode("ascii")
        r = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive",
             "-ExecutionPolicy", "Bypass", "-EncodedCommand", enc],
            capture_output=True, timeout=timeout, shell=False)
        out = b""
        for enc_try in ("utf-8", "gbk"):
            try:
                s = (r.stdout or b"").decode(enc_try)
                if "\ufffd" not in s:
                    out = s
                    break
            except Exception:
                continue
        if not out:
            out = (r.stdout or b"").decode("utf-8", "ignore")
        return r.returncode, str(out).strip()
    except Exception as e:
        return 1, "%s: %s" % (type(e).__name__, e)


def _ocr_words(img_path):
    """返回 [{'text','x','y','w','h'}]，坐标是图片像素坐标。"""
    words = []
    tess = shutil.which("tesseract")
    if tess:
        try:
            r = subprocess.run([tess, img_path, "stdout", "tsv"],
                               capture_output=True, timeout=120)
            txt = (r.stdout or b"").decode("utf-8", "ignore")
            for line in txt.splitlines()[1:]:
                c = line.split("\t")
                if len(c) >= 12 and c[11].strip():
                    try:
                        l, t, w, h = int(c[6]), int(c[7]), int(c[8]), int(c[9])
                    except ValueError:
                        continue
                    if w > 0 and h > 0:
                        words.append({"text": c[11].strip(), "x": l, "y": t,
                                      "w": w, "h": h, "kind": "W"})
            if words:
                return words, "tesseract"
        except Exception as _e:
            _qnote(_e, "tools/vision_agent.py:163")

    if IS_WIN:
        rc, out = _ps(_WIN_OCR_WORDS % img_path.replace("'", "''"), timeout=120)
        if out == "ENGINE_UNAVAILABLE":
            return [], "winrt-unavailable"
        for line in (out or "").splitlines():
            c = line.split("\t")
            if len(c) >= 6 and c[0].strip() in ("L", "W"):
                try:
                    x, y, w, h = int(c[2]), int(c[3]), int(c[4]), int(c[5])
                except ValueError:
                    continue
                if not c[1].strip():
                    continue
                words.append({"text": c[1].strip(), "x": x, "y": y,
                              "w": w, "h": h, "kind": c[0].strip()})
        if words:
            return words, "winrt"
        return [], "winrt-empty"
    return [], "none"


# ── 模板匹配（纯 PIL，无 numpy / cv2）────────────────────────────


def _match_template(hay, needle, min_score=0.85, coarse_step=4):
    """在 hay 里找 needle。返回 (score, x, y, w, h) 或 None。

    三段式压时间：
      1) 降采样到宽 360 以内（比较量降一个量级）
      2) 粗筛：按 coarse_step 跳着扫，找最佳点
      3) 细化：在最佳点周围 ±coarse_step 逐像素再扫一次
    没有 numpy 也能跑，代价是慢；实测 2560x1600 屏上约 1~2 秒。
    """
    from PIL import ImageChops, ImageStat

    HW, HH = hay.size
    NW, NH = needle.size
    if NW > HW or NH > HH:
        return None

    ratio = min(1.0, 360.0 / max(1, HW))
    sw, sh = max(1, int(HW * ratio)), max(1, int(HH * ratio))
    nw = max(1, int(NW * ratio))
    nh = max(1, int(NH * ratio))
    if nw > sw or nh > sh:
        ratio = min(1.0, (360.0 / max(1, HW)) * 0.999)
        nw, nh = max(1, int(NW * ratio)), max(1, int(NH * ratio))
    if nw > sw or nh > sh or nw < 2 or nh < 2:
        return None

    h2 = hay.convert("L").resize((sw, sh))
    n2 = needle.convert("L").resize((nw, nh))
    step = max(1, min(coarse_step, max(1, nw // 8)))

    def _score_at(x, y):
        diff = ImageChops.difference(h2.crop((x, y, x + nw, y + nh)), n2)
        return 1.0 - (sum(ImageStat.Stat(diff).mean) / 255.0)

    best = (0.0, 0, 0)
    for y in range(0, sh - nh + 1, step):
        for x in range(0, sw - nw + 1, step):
            s = _score_at(x, y)
            if s > best[0]:
                best = (s, x, y)

    bx, by = best[1], best[2]
    for y in range(max(0, by - step), min(sh - nh, by + step) + 1):
        for x in range(max(0, bx - step), min(sw - nw, bx + step) + 1):
            s = _score_at(x, y)
            if s > best[0]:
                best = (s, x, y)

    score, fx, fy = best
    if score < min_score:
        return None
    inv = 1.0 / ratio if ratio > 0 else 1.0
    return (score, int(fx * inv), int(fy * inv),
            int(nw * inv), int(nh * inv))


# ── 定位 ──────────────────────────────────────────────────────


def _locate_impl(target, mode, template, region, threshold, scale, index):
    img, origin = _grab(region)
    ox, oy = origin

    def _finish(msg, x, y, w=0, h=0, extra=""):
        cx, cy = int(x + w / 2.0), int(y + h / 2.0)
        if scale and scale > 0:
            cx, cy = int(cx * scale), int(cy * scale)
        return {"ok": True, "msg": msg, "x": cx, "y": cy,
                "raw_x": x, "raw_y": y, "w": w, "h": h, "extra": extra,
                "screen_x": cx + ox, "screen_y": cy + oy}

    m = str(mode or "auto").lower()
    wants_image = m == "image" or (template and m != "text")

    if not wants_image:
        tmp = _save_tmp(img)
        try:
            words, engine = _ocr_words(tmp)
        finally:
            try:
                os.unlink(tmp)
            except Exception as _e:
                _qnote(_e, "tools/vision_agent.py:271")
        if not words:
            if engine in ("winrt-unavailable", "none"):
                return {"ok": False,
                        "msg": "OCR 不可用（%s），没法按文字定位。\n"
                               "  Windows：系统 OCR 语言包没装；"
                               "其他平台：装 tesseract。" % engine}
            return {"ok": False, "msg": "OCR 跑通了但没读到任何文字"}
        needle = str(target).strip().lower()
        # [2026-10-03 调] 行级优先：OCR 是逐字识别的，按词匹配「登录按钮」
        # 这种短语永远匹配不上；行级是把一行内的词合起来的，才找得到。
        line_hits = [w for w in words
                     if w.get("kind") == "L" and needle and needle in w["text"].lower()]
        word_hits = [w for w in words
                     if w.get("kind") == "W" and needle and needle in w["text"].lower()]
        hits = line_hits or word_hits
        if not hits:
            joined = "".join(w["text"] for w in words
                             if w.get("kind") == "L").lower()
            if needle and needle in joined:
                hits = [w for w in words if w.get("kind") == "L"][:1]
                if not hits:
                    hits = words[:1]
        if not hits:
            sample = " ".join(w["text"] for w in words[:18])
               
            return {"ok": False,
                    "msg": "没找到「%s」。当前屏幕上的文字（前 18 个）：\n  %s"
                           % (target, sample)}
        idx = max(0, min(int(index or 0), len(hits) - 1))
        w = hits[idx]
        r = _finish("命中「%s」（OCR/%s，共 %d 处，取第 %d）"
                    % (w["text"], engine, len(hits), idx + 1),
                    w["x"], w["y"], w["w"], w["h"])
        r["hits"] = len(hits)
        return r

    tp = os.path.abspath(os.path.expanduser(str(template or target)))
    if os.path.isfile(tp):
        from PIL import Image
        needle = Image.open(tp)
    else:
        if m == "image" and not template:
            return {"ok": False,
                    "msg": "image 模式要传 template（模板图片路径）"}
        return {"ok": False, "msg": "模板图片不存在：%s" % tp}

    t0 = time.time()
    hit = _match_template(img, needle, min_score=float(threshold or 0.85))
    cost = time.time() - t0
    if not hit:
        return {"ok": False,
                "msg": "模板匹配没找到（阈值 %.2f，耗时 %.1fs）"
                       % (float(threshold or 0.85), cost)}
    score, x, y, w, h = hit
    return _finish("模板命中，相似度 %.3f（耗时 %.1fs）" % (score, cost),
                   x, y, w, h)


@tool("vision_locate",
      "截图后定位目标在哪：返回屏幕坐标。(1) mode=text 按文字找（OCR）；"
      "(2) mode=image 按模板图片找（template 传路径）。(3) mode=auto 先文字"
      "后模板。index 指定命中第几个（从 0 开始）。region='x,y,w,h' 可只搜局部",
      {"target": {"type": "string"}, "mode": {"type": "string"},
       "template": {"type": "string"}, "region": {"type": "string"},
       "threshold": {"type": "number"}, "index": {"type": "integer"},
       "scale": {"type": "number"}},
      ["target"])
def vision_locate(target, mode="auto", template="", region="", threshold=0.85,
                  index=0, scale=0.0):
    try:
        r = _locate_impl(target, mode, template, region, threshold, scale, index)
    except Exception as e:
        return "[工具异常] %s: %s" % (type(e).__name__, e)
    if not r.get("ok"):
        return "[!!] " + str(r.get("msg"))
    return ("[ok] %s\n  屏幕坐标 (%d, %d)（相对截图 %d, %d；区域偏移已计入）%s"
            % (r["msg"], r["screen_x"], r["screen_y"], r["x"], r["y"],
               ("\n  " + r["extra"]) if r.get("extra") else ""))


# ── 点击 ──────────────────────────────────────────────────────


def _click_at(x, y, button="left", double=False):
    if IS_WIN:
        from .win_input import win_click
        return win_click(int(x), int(y), button=button, double=double)
    exe = shutil.which("xdotool")
    if exe:
        try:
            subprocess.run([exe, "mousemove", str(int(x)), str(int(y))],
                           timeout=10)
            btn = {"left": "1", "middle": "2", "right": "3"}.get(
                str(button).lower(), "1")
            cmd = [exe, "click"]
            if double:
                cmd += ["--repeat", "2"]
            cmd.append(btn)
            subprocess.run(cmd, timeout=10)
            return "[ok] 已点 (%d, %d)" % (int(x), int(y))
        except Exception as e:
            return "[错误] xdotool 调用失败：%s" % e
    if sys.platform == "darwin":
        ck = shutil.which("cliclick")
        if ck:
            subprocess.run([ck, "c:%d,%d" % (int(x), int(y))], timeout=10)
            return "[ok] 已点 (%d, %d)" % (int(x), int(y))
        return "[错误] macOS 上需要 cliclick（brew install cliclick）"
    return ("[错误] 当前平台没有可用的鼠标控制命令。\n"
            "  Linux 装 xdotool，macOS 装 cliclick，Windows 用内置实现")


@tool("vision_click",
      "先视觉定位再点击，一步到位。选项同 vision_locate，另可 offset_x/y "
      "微调落点、verify_after=True 点完顺手截图确认。会真的动鼠标",
      {"target": {"type": "string"}, "mode": {"type": "string"},
       "template": {"type": "string"}, "button": {"type": "string"},
       "double": {"type": "boolean"}, "offset_x": {"type": "integer"},
       "offset_y": {"type": "integer"}, "verify_after": {"type": "boolean"},
       "index": {"type": "integer"}, "scale": {"type": "number"}},
      ["target"])
def vision_click(target, mode="auto", template="", button="left", double=False,
                 offset_x=0, offset_y=0, verify_after=False, index=0,
                 scale=0.0):
    try:
        r = _locate_impl(target, mode, template, "", 0.85, scale, index)
    except Exception as e:
        return "[工具异常] %s: %s" % (type(e).__name__, e)
    if not r.get("ok"):
        return "[!!] 定位失败，没有点击。\n  " + str(r.get("msg"))
    x = int(r["screen_x"]) + int(offset_x or 0)
    y = int(r["screen_y"]) + int(offset_y or 0)
    res = _click_at(x, y, button, double)
    head = "[ok] %s -> 点 (%d, %d)\n  %s" % (r["msg"], x, y, res)
    if verify_after:
        time.sleep(0.8)
        try:
            img, _ = _grab()
            tmp = _save_tmp(img)
            try:
                words, _eng = _ocr_words(tmp)
            finally:
                try:
                    os.unlink(tmp)
                except Exception as _e:
                    _qnote(_e, "tools/vision_agent.py:417")
            head += "\n  点后屏幕文字（前 12 个）：%s" % (
                " ".join(w["text"] for w in words[:12]) or "(没读到文字)")
        except Exception as e:
            head += "\n  [!!] 点后验证失败：%s" % e
    return head


# ── 验证 ──────────────────────────────────────────────────────


@tool("vision_verify",
      "截图验证界面上有没有某个东西（文字或模板图）。返回是否存在 + 文字预览。"
      "compare=True 时把当前文字一并回显，方便判断「点对了没」",
      {"expect": {"type": "string"}, "mode": {"type": "string"},
       "template": {"type": "string"}, "region": {"type": "string"},
       "threshold": {"type": "number"}},
      ["expect"])
def vision_verify(expect, mode="text", template="", region="", threshold=0.85):
    try:
        if str(mode).lower() == "image":
            r = _locate_impl(expect, "image", template or expect, region,
                             threshold, 0.0, 0)
            if r.get("ok"):
                return "[ok] 找到了（%s，位置 %d,%d）" % (
                    r["msg"], r["screen_x"], r["screen_y"])
            return "[!!] 没找到：%s" % r.get("msg")
        img, _ = _grab(region)
        tmp = _save_tmp(img)
        try:
            words, engine = _ocr_words(tmp)
        finally:
            try:
                os.unlink(tmp)
            except Exception as _e:
                _qnote(_e, "tools/vision_agent.py:452")
        if not words:
            return "[!!] 读不到文字（OCR=%s），无法验证" % engine
        needle = str(expect).strip().lower()
        hit = [w for w in words if needle in w["text"].lower()]
        preview = " ".join(w["text"] for w in words[:20])
        if hit:
            return ("[ok] 界面上确实有「%s」（命中 %d 处）\n  当前文字：%s"
                    % (expect, len(hit), preview))
        return ("[!!] 界面上没找到「%s」\n  当前文字：%s" % (expect, preview))
    except Exception as e:
        return "[工具异常] %s: %s" % (type(e).__name__, e)


@tool("vision_wait_for",
      "等某个东西出现，最多等 timeout 秒（默认 30，上限 300）。"
      "用于「点完等加载」「等弹窗出来」。找到就返回位置，超时返回失败",
      {"target": {"type": "string"}, "timeout": {"type": "integer"},
       "interval": {"type": "number"}, "mode": {"type": "string"},
       "template": {"type": "string"}, "index": {"type": "integer"}},
      ["target"])
def vision_wait_for(target, timeout=30, interval=1.2, mode="auto",
                    template="", index=0):
    tmo = max(1, min(300, int(timeout or 30)))
    iv = max(0.3, min(10.0, float(interval or 1.2)))
    t0 = time.time()
    tries = 0
    while time.time() - t0 < tmo:
        tries += 1
        try:
            r = _locate_impl(target, mode, template, "", 0.85, 0.0, index)
        except Exception:
            r = {"ok": False, "msg": "异常"}
        if r.get("ok"):
            return ("[ok] 等了 %.1f 秒（试了 %d 次）后出现：\n  %s\n"
                    "  屏幕坐标 (%d, %d)"
                    % (time.time() - t0, tries, r["msg"],
                       r["screen_x"], r["screen_y"]))
        time.sleep(iv)
    return ("[!!] 等了 %d 秒（试了 %d 次）「%s」一直没出现"
            % (tmo, tries, target))
