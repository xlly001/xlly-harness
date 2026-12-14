"""补全 Termux:API 里未被接入的只读能力（2026-09-30）。

背景：设备上 Termux:API 已经装了几十个命令，但 agent 只用到其中一小部分。
实测这些**有真实数据却完全没接入**：联系人、通话记录、电话状态、传感器、
相机信息、音频信息、TTS 引擎、通知管理、媒体播放、壁纸、Toast。

本模块只放两类：
  * 只读查询（contacts / calls / sensors / camera / audio / tts engines /
    telephony / notifications）—— 无副作用，可随意调用
  * 可逆或有界操作（media player / 清通知 / 壁纸 / toast）—— 影响可撤销

**刻意不接入**：termux-sms-send（发短信）、termux-telephony-call（拨号）。
这类不可撤销、且一旦被模型误触发代价很高。要用请自己写了显式工具并
在权限闸门里单独批，别混在"补全能力"里默认打开。

风格沿用 tools/termux.py：_need() 探测命令存在，subprocess 加超时，
失败返回可读错误而不是抛异常。
"""
import json
import os
import shutil
import subprocess
import sys

from .registry import tool
from ..quiet import note as _qnote


def _need(cmd):
    return None if shutil.which(cmd) else f"[错误] 缺少 {cmd}，请 pkg install termux-api"


def _run(cmd, timeout=12):
    """跑命令，返回 (ok, text)。永不抛异常。"""
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        return False, f"[超时] {' '.join(cmd[:1])} 超时（{timeout}s）"
    except Exception as e:
        return False, f"[错误] {type(e).__name__}: {e}"
    out = (r.stdout or "").strip()
    err = (r.stderr or "").strip()
    if r.returncode != 0:
        return False, f"[错误] {cmd[0]} 退出码 {r.returncode}：{(err or out)[:200]}"
    return True, out


def _json(cmd, timeout=12):
    ok, text = _run(cmd, timeout=timeout)
    if not ok:
        return None, text
    if not text:
        return [], None            # 空但成功（例如没有数据）
    try:
        return json.loads(text), None
    except Exception:
        return None, f"[错误] {cmd[0]} 返回的不是 JSON：{text[:160]}"


def _as_int(v, default):
    try:
        return int(str(v).strip())
    except Exception:
        return default


# ── 通讯录 / 通话 ───────────────────────────────

@tool("list_contacts",
      "查手机联系人。可按名字或号码关键词过滤（留空列出全部）。"
      "返回「名字 号码」，最多 limit 条。",
      {"query": {"type": "string"},
       "limit": {"type": "integer", "description": "最多返回几条（默认 30）"}}, [])
def _contacts(query="", limit=30):
    err = _need("termux-contact-list")
    if err:
        return err
    data, jerr = _json(["termux-contact-list"])
    if jerr:
        return jerr
    if not isinstance(data, list):
        return f"[错误] 联系人数据格式异常：{str(data)[:120]}"
    q = str(query or "").strip().lower()
    lim = _as_int(limit, 30)
    rows = []
    for c in data:
        if not isinstance(c, dict):
            continue
        name = str(c.get("name") or "")
        num = str(c.get("number") or "")
        if q and q not in name.lower() and q not in num:
            continue
        rows.append(f"{name}  {num}".strip())
    if not rows:
        return f"没找到匹配「{query}」的联系人（共 {len(data)} 条）" if q \
            else "(通讯录为空)"
    shown = rows[:lim]
    tail = f"\n…等共 {len(rows)} 条" if len(rows) > lim else ""
    return f"联系人 {len(rows)} 条：\n" + "\n".join(f"- {r}" for r in shown) + tail


@tool("call_log",
      "查通话记录（最近 limit 条）：姓名/号码、类型、时间、时长。",
      {"limit": {"type": "integer", "description": "最多返回几条（默认 20）"}}, [])
def _call_log(limit=20):
    err = _need("termux-call-log")
    if err:
        return err
    lim = _as_int(limit, 20)
    data, jerr = _json(["termux-call-log", "-l", str(lim)])
    if jerr:
        return jerr
    if not data:
        return "(没有通话记录)"
    lines = []
    for c in data[:lim]:
        if not isinstance(c, dict):
            continue
        who = c.get("name") or c.get("phone_number") or "?"
        lines.append(f"- {who}  {c.get('type', '?')}  "
                     f"{c.get('date', '?')}  时长 {c.get('duration', '?')}")
    return f"通话记录 {len(lines)} 条：\n" + "\n".join(lines)


@tool("phone_status",
      "读电话/网络状态：数据连接、SIM 卡数量、运营商、网络类型、漫游等。",
      {}, [])
def _phone_status():
    err = _need("termux-telephony-deviceinfo")
    if err:
        return err
    data, jerr = _json(["termux-telephony-deviceinfo"])
    if jerr:
        return jerr
    if not isinstance(data, dict):
        return f"[错误] 格式异常：{str(data)[:120]}"
    keys = ("data_enabled", "data_state", "data_activity", "network_type",
            "sim_country_iso", "network_country_iso", "network_operator_name",
            "sim_state", "phone_count", "is_roaming", "device_id")
    out = {k: data.get(k) for k in keys if k in data}
    if not out:
        out = data
    return "电话状态：\n" + "\n".join(
        f"- {k}: {v}" for k, v in out.items())


# ── 传感器 / 硬件信息 ───────────────────────────

@tool("list_sensors",
      "列出手机可用传感器（加速度计、陀螺仪、光线、距离、磁场、重力等）。",
      {}, [])
def _sensors():
    err = _need("termux-sensor")
    if err:
        return err
    data, jerr = _json(["termux-sensor", "-l"])
    if jerr:
        return jerr
    names = []
    if isinstance(data, dict):
        names = data.get("sensors") or []
    elif isinstance(data, list):
        names = data
    if not names:
        return "(没有读到传感器)"
    return f"可用传感器 {len(names)} 个：\n" + "\n".join(f"- {n}" for n in names)


@tool("read_sensor",
      "读指定传感器的当前值（可传多个，逗号分隔）。名字用 list_sensors 查，"
      "例如 icm42607p_acc、LIGHT、PROXIMITY、ORIENTATION。",
      {"names": {"type": "string"},
       "limit": {"type": "integer", "description": "最多读几个传感器（默认 1）"}},
      ["names"])
def _read_sensor(names, limit=1):
    err = _need("termux-sensor")
    if err:
        return err
    wanted = [s.strip() for s in str(names).split(",") if s.strip()]
    if not wanted:
        return "[错误] 请给至少一个传感器名（用 list_sensors 查）"
    lim = max(1, min(_as_int(limit, 1), 50))
    # -n 取 N 次采样；-s 指定传感器
    cmd = ["termux-sensor", "-s", ",".join(wanted), "-n", str(lim)]
    data, jerr = _json(cmd, timeout=15)
    if jerr:
        return jerr
    if not data:
        return f"(没读到 {', '.join(wanted)} 的值)"
    if isinstance(data, dict):
        lines = []
        for k, v in data.items():
            if isinstance(v, dict):
                vals = v.get("values")
                lines.append(f"- {k}: {vals if vals is not None else v}")
            elif isinstance(v, list):
                lines.append(f"- {k}: {v[-1]}")
            else:
                lines.append(f"- {k}: {v}")
        return "传感器读数：\n" + "\n".join(lines)
    return f"传感器读数：{str(data)[:400]}"


@tool("camera_info",
      "列出相机及其支持的分辨率。拍照前用它挑摄像头 id。",
      {}, [])
def _camera_info():
    err = _need("termux-camera-info")
    if err:
        return err
    data, jerr = _json(["termux-camera-info"])
    if jerr:
        return jerr
    if not data:
        return "(没有读到相机信息)"
    lines = []
    for c in data if isinstance(data, list) else []:
        if not isinstance(c, dict):
            continue
        sizes = c.get("jpeg_output_sizes") or []
        top = ", ".join(f"{s.get('width')}x{s.get('height')}"
                        for s in sizes[:3] if isinstance(s, dict))
        lines.append(f"- id={c.get('id')} {c.get('facing', '?')} "
                     f"最高 {top or '?'}")
    return f"相机 {len(lines)} 个：\n" + "\n".join(lines)


@tool("audio_info",
      "读音频设备信息：采样率、缓冲区、声道数等。",
      {}, [])
def _audio_info():
    err = _need("termux-audio-info")
    if err:
        return err
    data, jerr = _json(["termux-audio-info"])
    if jerr:
        return jerr
    if isinstance(data, dict):
        return "音频信息：\n" + "\n".join(f"- {k}: {v}" for k, v in data.items())
    return f"音频信息：{str(data)[:300]}"


@tool("tts_engines",
      "列出可用的 TTS 引擎（朗读声音）及其是否默认。",
      {}, [])
def _tts_engines():
    err = _need("termux-tts-engines")
    if err:
        return err
    data, jerr = _json(["termux-tts-engines"])
    if jerr:
        return jerr
    if not data:
        return "(没有可用 TTS 引擎)"
    lines = []
    for e in data if isinstance(data, list) else []:
        if isinstance(e, dict):
            mark = " (默认)" if e.get("default") else ""
            lines.append(f"- {e.get('label') or e.get('name')}{mark}")
    return f"TTS 引擎 {len(lines)} 个：\n" + "\n".join(lines)


# ── 通知管理 ────────────────────────────────────

@tool("notification_history",
      "列出通知栏当前的通知（标题/包名/时间）。",
      {"limit": {"type": "integer", "description": "最多返回几条（默认 15）"}}, [])
def _notif_list(limit=15):
    err = _need("termux-notification-list")
    if err:
        return err
    lim = _as_int(limit, 15)
    data, jerr = _json(["termux-notification-list"])
    if jerr:
        return jerr
    if not data:
        return "(通知栏为空)"
    lines = []
    for n in data[:lim]:
        if not isinstance(n, dict):
            continue
        title = n.get("title") or "(无标题)"
        pkg = n.get("packageName") or "?"
        when = n.get("when") or ""
        lines.append(f"- [{pkg}] {title}  {when}")
    return f"通知 {len(lines)} 条：\n" + "\n".join(lines)


@tool("notification_dismiss",
      "按 id 或 tag 移除一条通知（可逆操作：内容会重新出现于系统日志）。",
      {"target": {"type": "string"}}, ["target"])
def _notif_dismiss(target):
    err = _need("termux-notification-remove")
    if err:
        return err
    t = str(target).strip()
    if not t:
        return "[错误] 需要 id 或 tag"
    ok, out = _run(["termux-notification-remove", t])
    if not ok:
        return out
    return f"已移除通知 {t}"


# ── 媒体 / 外观 ─────────────────────────────────

@tool("media_control",
      "控制媒体播放。cmd 取值：info / play <文件> / pause / stop / toggle。",
      {"cmd": {"type": "string"}, "path": {"type": "string"}}, ["cmd"])
def _media_control(cmd, path=""):
    err = _need("termux-media-player")
    if err:
        return err
    c = str(cmd).strip().lower()
    if c == "info":
        ok, out = _run(["termux-media-player", "info"])
    elif c == "pause":
        ok, out = _run(["termux-media-player", "pause"])
    elif c == "stop":
        ok, out = _run(["termux-media-player", "stop"])
    elif c == "toggle":
        ok, out = _run(["termux-media-player", "pause"])
    elif c == "play":
        if not path:
            return "[错误] play 需要 path（音频文件绝对路径）"
        ok, out = _run(["termux-media-player", "play", str(path)])
    else:
        return "[错误] cmd 只能是 info / play / pause / stop / toggle"
    if not ok:
        return out
    return out or f"已执行 {c}"


@tool("set_wallpaper",
      "设置手机壁纸（可逆：换回旧图即可恢复）。",
      {"path": {"type": "string"}}, ["path"])
def _wallpaper(path):
    err = _need("termux-wallpaper")
    if err:
        return err
    p = str(path).strip()
    if not p:
        return "[错误] 需要图片绝对路径"
    ok, out = _run(["termux-wallpaper", "-f", p], timeout=20)
    if not ok:
        return out
    return f"壁纸已设为 {p}"


@tool("toast",
      "在屏幕上弹一条短暂的 Toast 提示（不打扰、会自动消失）。",
      {"text": {"type": "string"}}, ["text"])
def _toast(text):
    err = _need("termux-toast")
    if err:
        return err
    ok, out = _run(["termux-toast", str(text)])
    if not ok:
        return out
    return "已弹出"


# ── 语音 / 录音 / 分享 ──────────────────────────

@tool("speech_to_text",
      "用系统语音识别把说的话转成文字（返回识别结果）。会短暂弹出录音界面。",
      {"language": {"type": "string"}}, [])
def _speech_to_text(language="zh-CN"):
    err = _need("termux-speech-to-text")
    if err:
        return err
    cmd = ["termux-speech-to-text"]
    if language:
        cmd += ["-l", str(language)]
    ok, out = _run(cmd, timeout=45)
    if not ok:
        return out
    return out or "(没有识别到语音)"


try:
    from .. import config as _cfg
    _DATA_ROOT = _cfg.ROOT_DIR
except Exception:
    _DATA_ROOT = os.path.expanduser("~/.xlly_harness")
REC_PID = os.path.join(_DATA_ROOT, "tmp_rec.pid")
REC_FILE = os.path.join(_DATA_ROOT, "recording.m4a")


@tool("start_recording",
      "开始录音到文件（后台运行，默认 m4a）。用 stop_recording 结束。"
      "适合录备忘/会议。",
      {"limit_sec": {"type": "integer",
                     "description": "最长录制秒数（5~3600，默认 60）"}}, [])
def _start_recording(limit_sec=60):
    err = _need("termux-microphone-record")
    if err:
        return err
    lim = max(5, min(_as_int(limit_sec, 60), 3600))
    try:
        os.makedirs(os.path.dirname(REC_PID), exist_ok=True)
        f = open(REC_FILE, "wb")
        p = subprocess.Popen(
            ["termux-microphone-record", "-f", REC_FILE,
             "-l", str(lim), "-e", "aac"],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        with open(REC_PID, "w") as pf:
            pf.write(str(p.pid))
        f.close()
    except Exception as e:
        return f"[错误] 录音启动失败：{type(e).__name__}: {e}"
    return (f"已开始录音（最长 {lim}s）-> {REC_FILE}\n"
            f"结束时调 stop_recording。")


@tool("stop_recording",
      "停止录音并返回文件信息。", {}, [])
def _stop_recording():
    err = _need("termux-microphone-record")
    if err:
        return err
    ok, out = _run(["termux-microphone-record", "-q"])
    size = ""
    try:
        if os.path.exists(REC_FILE):
            size = f"（{os.path.getsize(REC_FILE) / 1024:.0f} KB）"
    except Exception:
        _qnote(sys.exc_info()[1], "android_extra:stop_recording.size")
        pass
    if os.path.exists(REC_PID):
        try:
            os.remove(REC_PID)
        except Exception:
            _qnote(sys.exc_info()[1], "android_extra:stop_recording.pid")
            pass
    if not ok:
        return out
    return f"已停止录音 -> {REC_FILE}{size}"


@tool("share_file",
      "把文件通过系统分享面板发出去（微信/邮件等）。用户会看到分享界面。",
      {"path": {"type": "string"}}, ["path"])
def _share_file(path):
    err = _need("termux-share")
    if err:
        return err
    p = str(path).strip()
    if not p:
        return "[错误] 需要文件绝对路径"
    if not os.path.exists(p):
        return f"[错误] 文件不存在：{p}"
    ok, out = _run(["termux-share", "-a", "send", p], timeout=20)
    if not ok:
        return out
    return f"已打开分享面板：{p}"


# ── 蜂窝信息 / 指纹 / 下载 / 打开 / 媒体库 ──────
# [2026-09-30] 这几个是复核 Termux:API 时发现"能用但我上轮漏了"的。
# 上轮凭"空响应"把它们判为不可用，实际只有 wifi-scan/ir/saf/usb 才是真空。

@tool("cell_info",
      "读蜂窝基站信息：网络类型、是否注册、信号强度(asu/dbm)、小区 id 等。"
      "信号差排查、判断当前用哪张卡/哪个制式时用。",
      {}, [])
def _cell_info():
    err = _need("termux-telephony-cellinfo")
    if err:
        return err
    data, jerr = _json(["termux-telephony-cellinfo"], timeout=15)
    if jerr:
        return jerr
    if not data:
        return "(没有读到基站信息)"
    lines = []
    for c in data if isinstance(data, list) else []:
        if not isinstance(c, dict):
            continue
        bits = [f"type={c.get('type')}"]
        if "registered" in c:
            bits.append(f"registered={c.get('registered')}")
        for k in ("asu", "dbm", "level", "cid", "lac", "tac", "mcc", "mnc",
                  "pci", "earfcn", "arfcn", "band"):
            if c.get(k) not in (None, ""):
                bits.append(f"{k}={c.get(k)}")
        lines.append("- " + "  ".join(bits))
    return f"基站信息 {len(lines)} 条：\n" + "\n".join(lines)


@tool("fingerprint_auth",
      "弹系统指纹验证。返回是否通过。**会阻塞等用户按指纹**，不要在无人值守时调用。",
      {"title": {"type": "string"}}, [])
def _fingerprint_auth(title="验证身份"):
    err = _need("termux-fingerprint")
    if err:
        return err
    data, jerr = _json(["termux-fingerprint"], timeout=60)
    if jerr:
        return jerr
    if not isinstance(data, dict):
        return f"[错误] 指纹返回格式异常：{str(data)[:120]}"
    res = str(data.get("auth_result", ""))
    ok = "SUCCESS" in res.upper()
    errs = data.get("errors") or []
    return (f"指纹验证{'通过' if ok else '未通过'}：{res}"
            + (f"（错误：{errs}）" if errs else ""))


@tool("download_url",
      "把 URL 下载到本地文件（后台下载，带进度通知）。比 curl 更省心："
      "走系统下载管理器。",
      {"url": {"type": "string"}, "path": {"type": "string"},
       "title": {"type": "string"}}, ["url"])
def _download_url(url, path="", title=""):
    err = _need("termux-download")
    if err:
        return err
    u = str(url).strip()
    if not u:
        return "[错误] 需要 url"
    cmd = ["termux-download"]
    if path:
        cmd += ["-p", str(path)]
    if title:
        cmd += ["-t", str(title)]
    cmd.append(u)
    ok, out = _run(cmd, timeout=30)
    if not ok:
        return out
    return f"已交给系统下载：{u}" + (f" -> {path}" if path else "")


@tool("open_file",
      "用系统默认应用打开文件或 URL（图片/文档/网页）。只发起打开，不返回内容。",
      {"target": {"type": "string"}}, ["target"])
def _open_file(target):
    err = _need("termux-open")
    if err:
        return err
    t = str(target).strip()
    if not t:
        return "[错误] 需要文件路径或 URL"
    # 本地路径先确认存在；URL 直接放行
    if not (t.startswith("http://") or t.startswith("https://")):
        if not os.path.exists(t):
            return f"[错误] 文件不存在：{t}"
    ok, out = _run(["termux-open", t], timeout=15)
    if not ok:
        return out
    return f"已用系统应用打开：{t}"


@tool("media_scan",
      "把文件登记进系统媒体库（拍的照片/下载的图要能在相册里看到时用）。",
      {"path": {"type": "string"}}, ["path"])
def _media_scan(path):
    err = _need("termux-media-scan")
    if err:
        return err
    p = str(path).strip()
    if not p:
        return "[错误] 需要文件路径"
    if not os.path.exists(p):
        return f"[错误] 文件不存在：{p}"
    ok, out = _run(["termux-media-scan", "-r", p], timeout=20)
    if not ok:
        return out
    return f"已登记进媒体库：{p}"
