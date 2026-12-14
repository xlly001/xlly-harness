"""手机端工具补充包（2026-10-03）。

背景：Termux:API 在本机装了 90 多个命令，工具层此前只包了 54 个。
本模块把剩下**有真实用途、且风险可控**的那批接进来：

  * 只读查询：周边 WiFi 扫描、红外频率表、USB 设备、Termux 环境信息、
    共享存储目录浏览/读取
  * 可逆操作：WiFi 开关（可再关回来）、红外发射（一次性信号）、
    打开 URL、移除通知、弹窗问答
  * 定时：系统级 job-scheduler（比进程内定时器更抗杀）

**刻意不接入**（与 tools/android_extra.py 同一条红线）：
  termux-sms-send（发短信）、termux-telephony-call（拨号）、
  termux-keystore（密钥库写入）。理由：不可撤销或涉隐私，
  误触发代价高，要用得单独写显式工具并过权限闸门。

风格沿用 tools/android_extra.py：_need() 探测命令、_run() 永不抛异常、
失败返回可读错误。
"""
import json
import shutil
import subprocess

from .registry import tool


def _need(cmd):
    return None if shutil.which(cmd) else f"[错误] 缺少 {cmd}，请 pkg install termux-api"


def _run(cmd, timeout=15):
    """跑命令，返回 (ok, text)。永不抛异常。"""
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        return False, f"[超时] {cmd[0]} 超时（{timeout}s）"
    except Exception as e:
        return False, f"[错误] {type(e).__name__}: {e}"
    out = (r.stdout or "").strip()
    err = (r.stderr or "").strip()
    if r.returncode != 0:
        return False, f"[错误] {cmd[0]} 退出码 {r.returncode}：{(err or out)[:200]}"
    return True, out


def _json(cmd, timeout=15):
    ok, text = _run(cmd, timeout=timeout)
    if not ok:
        return None, text
    if not text:
        return [], None
    try:
        return json.loads(text), None
    except Exception:
        return None, f"[错误] 返回不是合法 JSON：{text[:200]}"


# ── WiFi ────────────────────────────────────────────────

@tool("wifi_scan",
      "扫描周边 WiFi 热点（SSID、信号强度、加密方式）。"
      "排查网络环境、找可用热点时用。注意：Android 对扫描有频率限制，"
      "连续调用可能返回空列表。",
      {}, [])
def _wifi_scan():
    miss = _need("termux-wifi-scaninfo")
    if miss:
        return miss
    data, err = _json(["termux-wifi-scaninfo"], timeout=20)
    if err:
        return err
    if not data:
        return ("[*] 没扫到热点（可能是位置权限未授予，或系统节流）。\n"
                "  可在设置里给 Termux:API 开「位置信息」权限后重试。")
    lines = [f"[ok] 扫到 {len(data)} 个热点："]
    for ap in data[:25]:
        ssid = ap.get("ssid") or "(隐藏)"
        rssi = ap.get("rssi", "?")
        cap = ap.get("capabilities", "")
        freq = ap.get("frequency", "")
        lines.append(f"  - {ssid}  信号 {rssi}dBm  频率 {freq}  {cap[:30]}")
    return "\n".join(lines)


@tool("wifi_toggle",
      "开关手机的 WiFi 总开关。on 传 true 打开、false 关闭。"
      "切网络环境时用。注意：关掉后手机可能切到移动数据。",
      {"on": {"type": "boolean"}}, ["on"])
def _wifi_toggle(on):
    miss = _need("termux-wifi-enable")
    if miss:
        return miss
    flag = "true" if on else "false"
    ok, text = _run(["termux-wifi-enable", flag])
    if not ok:
        return text
    return f"[ok] WiFi 已{'打开' if on else '关闭'}"


@tool("wifi_detail", "查看当前连接的 WiFi 详情：SSID、BSSID、IP、信号、链路速度。", {}, [])
def _wifi_detail():
    miss = _need("termux-wifi-connectioninfo")
    if miss:
        return miss
    data, err = _json(["termux-wifi-connectioninfo"], timeout=15)
    if err:
        return err
    if isinstance(data, list):
        data = data[0] if data else {}
    if not data:
        return "[*] 当前没有连接 WiFi（或没权限读取）。"
    keys = [("ssid", "名称"), ("bssid", "网关 MAC"), ("ip", "IP"),
            ("rssi", "信号"), ("link_speed", "链路速率"),
            ("frequency", "频率"), ("supplicant_state", "状态")]
    lines = ["[ok] 当前 WiFi："]
    for k, label in keys:
        if k in data and data[k] not in ("", None):
            lines.append(f"  {label}: {data[k]}")
    return "\n".join(lines)


# ── 红外 ────────────────────────────────────────────────

@tool("ir_frequencies",
      "列出手机红外发射器支持的载波频率（Hz）。发红外指令前先用它确认可用频率。",
      {}, [])
def _ir_frequencies():
    miss = _need("termux-infrared-frequencies")
    if miss:
        return miss
    data, err = _json(["termux-infrared-frequencies"], timeout=15)
    if err:
        return err
    if not data:
        return "[*] 这台设备没有红外发射器，或系统未开放。"
    return "[ok] 支持频率(Hz)：" + ", ".join(str(x) for x in data)


@tool("ir_transmit",
      "通过红外发射一串开关信号（遥控电视/空调/风扇等）。"
      "frequency 传载波频率(Hz)，pattern 传时长数组(微秒)，奇数位为发、偶数位为停。"
      "先用 ir_frequencies 确认设备支持。",
      {"frequency": {"type": "integer"},
       "pattern": {"type": "array", "items": {"type": "integer"}}},
      ["frequency", "pattern"])
def _ir_transmit(frequency, pattern):
    miss = _need("termux-infrared-transmit")
    if miss:
        return miss
    if not isinstance(pattern, (list, tuple)) or not pattern:
        return "[错误] pattern 必须是非空的时长数组（微秒）"
    cmd = ["termux-infrared-transmit", "-f", str(int(frequency)),
           "-p", ",".join(str(int(x)) for x in pattern)]
    ok, text = _run(cmd, timeout=15)
    if not ok:
        return text
    return f"[ok] 已发射红外信号（{frequency}Hz，{len(pattern)} 段）"


# ── 设备与外设 ──────────────────────────────────────────

@tool("usb_devices", "列出通过 OTG 连接的 USB 设备。接 U 盘、外设时先看这个。", {}, [])
def _usb_devices():
    miss = _need("termux-usb")
    if miss:
        return miss
    data, err = _json(["termux-usb", "-l"], timeout=15)
    if err:
        return err
    if not data:
        return "[*] 当前没有 USB 设备（没插，或没给权限）。"
    lines = [f"[ok] {len(data)} 个 USB 设备："]
    for d in data:
        lines.append(f"  - {d}")
    return "\n".join(lines)


@tool("nfc_scan",
      "读取一次 NFC 标签（把手机贴近标签）。返回标签 id 和技术类型。"
      "注意：需要设备有 NFC 且已开启，读取时手机必须贴着标签。",
      {}, [])
def _nfc_scan():
    miss = _need("termux-nfc")
    if miss:
        return miss
    data, err = _json(["termux-nfc"], timeout=30)
    if err:
        return err
    if not data:
        return "[*] 没读到 NFC 标签（可能没贴上去、NFC 没开，或设备不支持）。"
    if isinstance(data, dict):
        lines = ["[ok] 读到 NFC 标签："]
        for k, v in data.items():
            lines.append(f"  {k}: {v}")
        return "\n".join(lines)
    return f"[ok] NFC：{data}"


@tool("termux_info", "查看 Termux 自身环境信息：版本、架构、包管理器、API 版本等。排查环境问题用。", {}, [])
def _termux_info():
    miss = _need("termux-info")
    if miss:
        return miss
    ok, text = _run(["termux-info"], timeout=20)
    if not ok:
        return text
    return "[ok] Termux 环境：\n" + "\n".join("  " + ln for ln in text.splitlines()[:30])


# ── 共享存储（SAF）──────────────────────────────────────

@tool("saf_dirs",
      "列出已经授权给 Termux 的共享存储目录（存储访问框架）。"
      "读 /sdcard 下受保护目录（如 Android/data）时先看这个。",
      {}, [])
def _saf_dirs():
    miss = _need("termux-saf-dirs")
    if miss:
        return miss
    ok, text = _run(["termux-saf-dirs"], timeout=15)
    if not ok:
        return text
    return "[ok] 已授权目录：\n" + ("\n".join("  " + ln for ln in text.splitlines())
                                if text else "  (无，可先用 termux-saf-managedir 申请)")


@tool("saf_list", "列出 SAF 已授权目录里的文件。path 传目录路径。", {"path": {"type": "string"}}, ["path"])
def _saf_list(path):
    miss = _need("termux-saf-ls")
    if miss:
        return miss
    ok, text = _run(["termux-saf-ls", path], timeout=20)
    if not ok:
        return text
    lines = text.splitlines()
    return (f"[ok] {path} 下 {max(0, len(lines) - 1)} 项：\n" +
            "\n".join("  " + ln for ln in lines[:40]))


@tool("saf_read", "读取 SAF 授权目录里的文本文件内容（受保护目录也能读）。",
      {"path": {"type": "string"}, "max_chars": {"type": "integer"}}, ["path"])
def _saf_read(path, max_chars=4000):
    miss = _need("termux-saf-read")
    if miss:
        return miss
    ok, text = _run(["termux-saf-read", path], timeout=25)
    if not ok:
        return text
    limit = int(max_chars or 4000)
    if len(text) > limit:
        return text[:limit] + f"\n...(已截断，共 {len(text)} 字符)"
    return text or "(空文件)"


@tool("saf_write", "把文本写入 SAF 授权目录里的文件（受保护目录也能写）。",
      {"path": {"type": "string"}, "content": {"type": "string"}}, ["path", "content"])
def _saf_write(path, content):
    miss = _need("termux-saf-write")
    if miss:
        return miss
    try:
        r = subprocess.run(["termux-saf-write", path], input=content,
                           capture_output=True, text=True, timeout=25)
    except Exception as e:
        return f"[错误] {type(e).__name__}: {e}"
    if r.returncode != 0:
        return f"[错误] 写入失败：{(r.stderr or r.stdout or '')[:200]}"
    return f"[ok] 已写入 {path}（{len(content)} 字符）"


# ── 交互与快捷 ──────────────────────────────────────────

@tool("android_dialog",
      "弹一个 Android 原生对话框问用户（可选输入框或选项按钮），"
      "把用户的回答带回来。需要用户当场拍板、而终端输入框不好用时用它。"
      "options 用逗号分隔时显示选项按钮；留空则只有输入框。",
      {"question": {"type": "string"}, "title": {"type": "string"},
       "options": {"type": "string"}}, ["question"])
def _android_dialog(question, title="", options=""):
    miss = _need("termux-dialog")
    if miss:
        return miss
    opts = [x.strip() for x in str(options or "").split(",") if x.strip()]
    if opts:
        cmd = ["termux-dialog", "sheet", "-t", title or question]
        for o in opts:
            cmd += ["-v", o]
    else:
        cmd = ["termux-dialog", "text", "-t", title or question,
               "-i", "请输入"]
    data, err = _json(cmd, timeout=300)
    if err:
        return err
    if not data:
        return "[*] 用户取消了对话框。"
    if isinstance(data, dict):
        return f"[ok] 用户回答：{data.get('text') or data.get('index') or data}"
    return f"[ok] 用户回答：{data}"


@tool("notification_remove",
      "移除指定 id 的 Termux 通知（先用 notification_list 拿 id）。",
      {"id": {"type": "integer"}}, ["id"])
def _notification_remove(id):
    miss = _need("termux-notification-remove")
    if miss:
        return miss
    ok, text = _run(["termux-notification-remove", str(int(id))])
    if not ok:
        return text
    return f"[ok] 已移除通知 {id}"


@tool("sys_open_url", "用系统默认应用打开一个链接（浏览器/应用深链）。",
      {"url": {"type": "string"}}, ["url"])
def _sys_open_url(url):
    miss = _need("termux-open-url")
    if miss:
        return miss
    ok, text = _run(["termux-open-url", url])
    if not ok:
        return text
    return f"[ok] 已交给系统打开：{url}"


@tool("job_schedule",
      "用 Android 系统级调度器登记一个后台任务（比进程内定时器抗杀，"
      "手机重启后仍有效）。script 传要执行的脚本绝对路径。"
      "action=add 登记 / list 列出 / remove 移除（id 必填）。"
      "注意：至少间隔 15 分钟，这是 Android 的限制。",
      {"action": {"type": "string"}, "script": {"type": "string"},
       "minutes": {"type": "integer"}, "id": {"type": "integer"}},
      ["action"])
def _job_schedule(action, script="", minutes=15, id=0):
    miss = _need("termux-job-scheduler")
    if miss:
        return miss
    act = (action or "").strip().lower()
    if act == "list":
        ok, text = _run(["termux-job-scheduler", "--pending", "true"])
        if not ok:
            return text
        return "[ok] 已登记的调度任务：\n" + (text or "  (无)")
    if act == "remove":
        if not id:
            return "[错误] remove 需要传 id"
        ok, text = _run(["termux-job-scheduler", "--cancel", str(int(id))])
        if not ok:
            return text
        return f"[ok] 已移除调度任务 {id}"
    if act == "add":
        if not script:
            return "[错误] add 需要传 script（脚本绝对路径）"
        mins = max(15, int(minutes or 15))
        ok, text = _run(["termux-job-scheduler", "--script", script,
                         "--period-ms", str(mins * 60 * 1000),
                         "--network", "any", "--battery-not-low", "false"])
        if not ok:
            return text
        return f"[ok] 已登记：每 {mins} 分钟执行 {script}"
    return "[错误] action 只能是 add / list / remove"
