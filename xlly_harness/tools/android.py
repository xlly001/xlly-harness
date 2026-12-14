
import subprocess
import shutil
import json
import os
import re
import time
from .registry import tool


def _run(cmd, timeout=8):
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        return r.stdout or ""
    except Exception:
        return None


def _have(cmd):
    return shutil.which(cmd) is not None


def _run_ck(cmd, timeout=8):
    """跑一条会改设备状态的命令，**如实**回报结果。

    [2026-11-07 修·报假成功] 原来的 torch / set_volume / set_brightness /
    take_photo 都是 `subprocess.run(..., check=False)` 之后直接宣布成功：
    Termux:API 没授权、Android 拒绝改系统设置、相机被占用时命令返回 1，
    工具却回「手电筒已开启 / 媒体音量已设为 5/15」—— 用户与模型都以为成了。

    返回 `(rc, detail)`：rc 为 None 表示命令根本没跑起来（detail 写原因）；
    否则 rc 是真实退出码，detail 是合并后的 stderr/stdout 摘要。
    """
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    except FileNotFoundError:
        return None, "找不到命令 %s" % cmd[0]
    except subprocess.TimeoutExpired:
        return None, "命令 %s 超过 %.0f 秒未返回" % (cmd[0], timeout)
    except Exception as e:                                  # noqa: BLE001
        return None, "%s: %s" % (type(e).__name__, e)
    detail = (r.stderr or "").strip() or (r.stdout or "").strip()
    if len(detail) > 200:
        detail = detail[:200] + "…"
    return r.returncode, detail


def _fail(what, rc, detail):
    """把命令失败拼成一条如实的结果（[失败] 前缀会被 result_ok 判为失败）。"""
    if rc is None:
        return "[失败] %s：%s" % (what, detail)
    return "[失败] %s：命令返回码 %d%s" % (
        what, rc, ("，" + detail) if detail else "")


# ── 电池 ──────────────────────────────────────
def _battery_from_api():
    if not _have("termux-battery-status"):
        return None
    try:
        r = subprocess.run(["termux-battery-status"],
                           capture_output=True, text=True, timeout=5)
        d = json.loads(r.stdout)
        return d.get("percentage"), d.get("status"), d.get("temperature")
    except Exception:
        return None


def _battery_from_sys():
    try:
        with open("/sys/class/power_supply/battery/capacity") as f:
            pct = int(f.read().strip())
        status = "unknown"
        try:
            with open("/sys/class/power_supply/battery/status") as f:
                status = f.read().strip()
        except Exception as _e:
            from ..quiet import note as _qnote
            _qnote(_e, "tools/android:42")
        temp = None
        try:
            with open("/sys/class/power_supply/battery/temp") as f:
                temp = int(f.read().strip()) / 10.0
        except Exception as _e:
            from ..quiet import note as _qnote
            _qnote(_e, "tools/android:48")
        return pct, status, temp
    except Exception:
        return None


def get_battery():
    r = _battery_from_api()
    if r and r[0] is not None:
        return r[0], r[1]
    r = _battery_from_sys()
    if r and r[0] is not None:
        return r[0], r[1]
    return None, None


@tool("battery_status", "获取手机电量、充电状态、温度。", {}, [])
def _battery():
    r = _battery_from_api()
    if not r or r[0] is None:
        r = _battery_from_sys()
    if not r or r[0] is None:
        return "无法读取电量。可能原因：Termux:API 未授权，或手机在深度休眠。建议打开 Termux:API 应用授权一次。"
    pct, status, temp = (r + (None,))[:3] if len(r) == 3 else (r[0], r[1], None)
    status_cn = {
        "CHARGING": "充电中", "DISCHARGING": "放电中",
        "FULL": "已充满", "NOT_CHARGING": "未充电",
        "UNKNOWN": "未知",
    }.get(str(status).upper(), str(status))
    parts = [f"电量 {pct}%", status_cn]
    if temp:
        parts.append(f"温度 {temp}°C")
    if pct < 20:
        parts.append("⚠️ 电量偏低")
    return "，".join(parts)


# ── WiFi ──────────────────────────────────────
@tool("wifi_info", "获取当前 WiFi 的 SSID、IP、信号强度。", {}, [])
def _wifi():
    out = _run(["termux-wifi-connectioninfo"], timeout=10)
    if out is None:
        # 回退：从系统文件读 IP
        ip = _run(["ip", "-4", "addr", "show", "wlan0"], timeout=5)
        if ip:
            m = re.search(r"inet (\d+\.\d+\.\d+\.\d+)", ip)
            if m:
                return f"WiFi IP: {m.group(1)}（termux-api 未响应，从系统读取）"
        return "WiFi 信息读取失败。termux-api 可能未授权，或手机 WiFi 关闭。"
    try:
        d = json.loads(out)
    except Exception:
        return f"WiFi 原始输出：{out[:200]}"
    ssid = d.get("ssid") or "(未知 SSID)"
    ip = d.get("ip") or "(无 IP)"
    rssi = d.get("rssi")
    sig = ""
    if rssi:
        level = "强" if rssi > -60 else ("中" if rssi > -75 else "弱")
        sig = f"，信号 {rssi}dBm（{level}）"
    return f"WiFi：{ssid}，IP {ip}{sig}"


# ── 存储 ──────────────────────────────────────
@tool("storage_info", "查看手机存储占用情况。", {}, [])
def _storage():
    out = _run(["df", "-h"], timeout=5) or ""
    lines = [l for l in out.splitlines()
             if "/data" in l or "/storage" in l or "/sdcard" in l]
    if not lines:
        lines = out.splitlines()[:5]
    # 翻译常见表头
    zh = []
    for l in lines[:6]:
        l = l.replace("Filesystem", "文件系统").replace("Size", "总大小")
        l = l.replace("Used", "已用").replace("Avail", "可用").replace("Use%", "占比")
        l = l.replace("Mounted on", "挂载点")
        zh.append(l)
    return "\n".join(zh) or "无法获取存储信息"


# ── 设备信息 ──────────────────────────────────
@tool("device_info", "查看手机型号、Android 版本、芯片、内核。", {}, [])
def _device():
    info = {}
    props = {
        "ro.product.brand": "品牌",
        "ro.product.model": "型号",
        "ro.build.version.release": "Android 版本",
        "ro.build.version.sdk": "SDK",
        "ro.product.cpu.abi": "CPU 架构",
        "ro.hardware": "硬件平台",
    }
    for key, cn in props.items():
        v = _run(["getprop", key], timeout=3)
        if v:
            info[cn] = v.strip()
    kernel = _run(["uname", "-r"], timeout=3)
    if kernel:
        info["内核"] = kernel.strip()
    if not info:
        return "无法获取设备信息"
    return "\n".join(f"{k}：{v}" for k, v in info.items())


# ── 进程 ──────────────────────────────────────
@tool("top_processes", "查看占用 CPU/内存最高的进程。",
      {"limit": {"type": "integer"}}, [])
def _top(limit=5):
    out = _run(["ps", "-eo", "pid,pcpu,pmem,comm"], timeout=5)
    if not out:
        return "无法读取进程"
    lines = out.splitlines()[1:]
    rows = []
    for l in lines:
        parts = l.split(None, 3)
        if len(parts) < 4:
            continue
        try:
            rows.append((int(parts[0]), float(parts[1]), float(parts[2]), parts[3]))
        except ValueError:
            continue
    rows.sort(key=lambda r: (r[1], r[2]), reverse=True)
    out_lines = ["PID      CPU%   内存%  进程"]
    for pid, cpu, mem, name in rows[:limit]:
        out_lines.append(f"{pid:<8} {cpu:<6} {mem:<6} {name[:30]}")
    return "\n".join(out_lines)


# ── 位置 ──────────────────────────────────────
@tool("get_location", "获取当前 GPS 位置（可能较慢，需在空旷处）。", {}, [])
def _location():
    if not _have("termux-location"):
        return "未安装 termux-api"
    try:
        r = subprocess.run(["termux-location", "-p", "gps"],
                           capture_output=True, text=True, timeout=40)
        d = json.loads(r.stdout)
        lat = d.get("latitude")
        lon = d.get("longitude")
        acc = d.get("accuracy")
        if lat is None:
            return "定位失败，试试去空旷处或开一下地图 App"
        return f"纬度 {lat}，经度 {lon}，精度 {acc}m\n地图链接：https://www.openstreetmap.org/?mlat={lat}&mlon={lon}"
    except subprocess.TimeoutExpired:
        return "定位超时（40s）。GPS 需要空旷环境，或改用网络定位。"
    except Exception as e:
        return f"定位失败：{e}"


# ── 手电筒 ────────────────────────────────────
@tool("torch", "开关手电筒。", {"on": {"type": "boolean"}}, ["on"])
def _torch(on=True):
    if not _have("termux-torch"):
        return "未安装 termux-api"
    verb = "开启" if on else "关闭"
    rc, detail = _run_ck(["termux-torch", "on" if on else "off"])
    if rc != 0:
        return _fail("手电筒未%s" % verb, rc, detail)
    return f"手电筒已{verb}"


# ── 音量 ──────────────────────────────────────
@tool("set_volume", "设置媒体音量 0-15。",
      {"level": {"type": "integer"}}, ["level"])
def _volume(level):
    if not _have("termux-volume"):
        return "未安装 termux-api"
    lv = max(0, min(15, level))
    rc, detail = _run_ck(["termux-volume", "music", str(lv)])
    if rc != 0:
        return _fail("音量未设为 %d/15" % lv, rc, detail)
    return f"媒体音量已设为 {lv}/15"


# ── 亮度 ──────────────────────────────────────
@tool("set_brightness", "设置屏幕亮度 0-255。",
      {"level": {"type": "integer"}}, ["level"])
def _brightness(level):
    if not _have("termux-brightness"):
        return "未安装 termux-api"
    lv = max(0, min(255, level))
    rc, detail = _run_ck(["termux-brightness", str(lv)])
    if rc != 0:
        return _fail("亮度未设为 %d/255" % lv, rc, detail)
    return f"屏幕亮度已设为 {lv}/255"


# ── 拍照 ──────────────────────────────────────
@tool("take_photo", "拍照保存到指定路径。",
      {"path": {"type": "string"}, "camera_id": {"type": "integer"}}, ["path"])
def _photo(path, camera_id=0):
    if not _have("termux-camera-photo"):
        return "未安装 termux-api"
    raw = str(path or "").strip()
    if not raw:
        return "[参数缺失] 请给出照片保存路径（例如 ~/Pictures/xlly.jpg）"
    # [2026-11-07 修·字面目录] 原来把 "~/x.jpg" 原样交给 termux-camera-photo，
    # `~` 不会被 shell 展开（这里是 subprocess 直调），父目录不存在时命令
    # 直接失败，而工具只回一句"拍照失败"，看不出是路径问题。
    target = os.path.abspath(os.path.expanduser(raw))
    if os.path.isdir(target):
        # 给的是目录而不是文件：补一个按时间命名的文件名
        target = os.path.join(
            target, "xlly_%s.jpg" % time.strftime("%Y%m%d_%H%M%S"))
    parent = os.path.dirname(target) or "."
    try:
        os.makedirs(parent, exist_ok=True)
    except OSError as e:
        return "[失败] 无法创建目录 %s：%s" % (parent, e)
    rc, detail = _run_ck(["termux-camera-photo", "-c", str(camera_id), target])
    if rc != 0:
        return _fail("拍照失败", rc, detail)
    if not os.path.exists(target):
        return ("[失败] 拍照失败：termux-camera-photo 返回 0 但 %s 不存在"
                "（相机权限被拒或存储被隔离）" % target)
    size = os.path.getsize(target)
    if size <= 0:
        return "[失败] 拍照失败：%s 是空文件（0 字节）" % target
    return f"已拍照保存到 {target}（{size} 字节）"


# ── 短信 ──────────────────────────────────────
@tool("sms_list", "读取最近的短信。",
      {"limit": {"type": "integer"}}, [])
def _sms(limit=5):
    if not _have("termux-sms-list"):
        return "未安装 termux-api"
    try:
        r = subprocess.run(["termux-sms-list", "-l", str(limit)],
                           capture_output=True, text=True, timeout=10)
        msgs = json.loads(r.stdout)
        if not msgs:
            return "（无短信）"
        lines = []
        for m in msgs:
            lines.append(f"[{m.get('received', '')[:16]}] {m.get('number', '?')}：{(m.get('body') or '')[:60]}")
        return "\n".join(lines)
    except Exception as e:
        return f"读取短信失败：{e}"
