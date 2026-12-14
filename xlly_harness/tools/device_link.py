"""通用设备接入层：让 agent 连接并操作手机以外的设备（2026-09-30）。

背景与可行性（全部实测，非推测）：
    * 手机有 OTG 主机能力：persist.vivo.phone.usb_otg=Have_usb_otg，
      /sys/bus/usb/devices 存在
    * adb 客户端可用：`adb devices` 能跑（Termux 里 35.0.2）
    * **/dev 不可读**（Permission denied）→ Termux 自己打不开串口节点，
      必须借 termux-usb 拿 fd
    * **无 /dev/fuse**，且内核无 exfat/ntfs → 用户态挂载 U 盘不可行
    * 第二存储卷可见：/storage/BC341FB9341F759C

因此按"可用性"排序实现，先做真的能跑通的：
    1. adb（USB / TCP）—— 连另一台 Android，能力最强，已通
    2. USB 串口 —— 走 termux-usb -e 拿 fd，给开发板/单片机
    3. 网络传输（ssh/scp）—— 连电脑，退路也是主路
设计上把"怎么连"和"连上做什么"分开：传输层只负责跑命令/读写文件，
上层工具统一暴露 list/read/write/shell，换协议不影响用法。
"""
import os
import re
import shutil
import subprocess
import sys

from .registry import tool
from ..quiet import note as _qnote
from ..utils import os_compat as _osc

# [2026-10-18 修] 便携 adb 不在 PATH：导入时前插一次，后面 `["adb", ...]` 才能解析。
_osc.ensure_adb_on_path()


def _run(cmd, timeout=30, env=None):
    """跑命令，返回 (ok, stdout+stderr)。永不抛。"""
    try:
        r = subprocess.run(cmd, capture_output=True, text=True,
                           timeout=timeout, env=env)
    except subprocess.TimeoutExpired:
        return False, f"[超时] 超时（{timeout}s）：{' '.join(cmd[:3])}"
    except Exception as e:
        _qnote(e, "device_link:_run")
        return False, f"[错误] {type(e).__name__}: {e}"
    out = ((r.stdout or "") + (r.stderr or "")).strip()
    if r.returncode != 0:
        return False, out or f"[错误] 退出码 {r.returncode}"
    return True, out


# ── 传输 1：adb（USB 或 TCP）─────────────────────

def _adb(*args, timeout=30):
    if not _osc.find_adb():
        return False, "[错误] 缺少 adb（pkg install android-tools）"
    return _run(["adb", *args], timeout=timeout)


@tool("devices_list",
      "列出可以通过 USB/网络连接的设备。涵盖 adb 设备（另一台 Android）、"
      "USB 设备（termux-usb）、以及本机存储卷。连设备前先调它看有什么。",
      {"include_usb": {"type": "string"}}, [])
def _devices_list(include_usb="true"):
    lines = []
    # 1. adb
    if _osc.find_adb():
        try:
            subprocess.run(["adb", "start-server"], capture_output=True,
                           timeout=20)
        except Exception as _e:
            _qnote(_e, "device_link:adb start")
        ok, out = _adb("devices", "-l", timeout=25)
        adbs = []
        for ln in (out or "").splitlines():
            ln = ln.strip()
            if not ln or ln.startswith("List of") or ln.startswith("*"):
                continue
            adbs.append(ln)
        lines.append(f"【adb 设备】{len(adbs)} 台")
        for a in adbs:
            lines.append(f"  - {a}")
        if not adbs:
            lines.append("  （无。插上另一台手机并在它上面开启 USB 调试）")
    else:
        lines.append("【adb 设备】未安装 android-tools")

    # 2. termux-usb
    if include_usb in ("1", "true", "yes", "", "是", "True"):
        if shutil.which("termux-usb"):
            ok, out = _run(["termux-usb", "-l"], timeout=15)
            usb = [l.strip() for l in (out or "").splitlines() if l.strip()]
            if usb and usb != ["[]"]:
                lines.append(f"\n【USB 设备】{len(usb)} 个")
                for u in usb:
                    lines.append(f"  - {u}")
            else:
                lines.append("\n【USB 设备】无（用 OTG 转接头插上设备再看）")
        else:
            lines.append("\n【USB 设备】缺少 termux-usb")

    # 3. 可访问的存储路径
    # [2026-09-30] 不要直接 listdir("/storage") —— Termux 进程读它会被
    # PermissionError 拒绝（实测）。原来的写法把这个异常吞掉了，于是报
    # "0 个存储卷"，是个**沉默的错误答案**，比报错更糟。
    # 正确做法：列 ~/storage 下的符号链接，那才是 Termux 被授予的真实路径。
    vol_lines = []
    home_storage = os.path.join(os.path.expanduser("~"), "storage")
    if os.path.isdir(home_storage):
        try:
            for name in sorted(os.listdir(home_storage)):
                link = os.path.join(home_storage, name)
                try:
                    target = os.path.realpath(link)
                except OSError:
                    target = "?"
                vol_lines.append(f"  - {name} -> {target}")
        except OSError as _e:
            _qnote(_e, "device_link:list home storage")
            vol_lines.append(f"  （读 {home_storage} 失败）")
    else:
        vol_lines.append("  （无 ~/storage，先跑一次 termux-setup-storage）")

    # 外部卷（SD 卡/OTG 卷）有没有：/storage 不可读时只能从挂载表判断
    ext = []
    try:
        with open("/proc/mounts", "r", encoding="utf-8", errors="ignore") as f:
            for ln in f:
                parts = ln.split()
                if len(parts) >= 3 and parts[1].startswith("/storage/") \
                        and parts[1] != "/storage/emulated":
                    ext.append(parts[1])
    except OSError as _e:
        _qnote(_e, "device_link:read mounts")
    lines.append(f"\n【本机存储路径（~/storage）】{len(vol_lines)} 项")
    lines.extend(vol_lines)
    if ext:
        lines.append(f"\n【外部卷】{len(ext)} 个（是否可读取决于权限）")
        for e in sorted(set(ext)):
            lines.append(f"  - {e}")
    else:
        lines.append("\n【外部卷】无（插 OTG U 盘后再看；"
                     "注意 Termux 无权直接挂载块设备）")

    lines.append("\n说明：adb 设备用 adb_shell / adb_pull / adb_push 操作；"
                 "USB 串口用 serial_* 工具。")
    return "\n".join(lines)


def _need_device(serial):
    """确认目标 adb 设备在线，返回 (ok, msg)。"""
    s = str(serial or "").strip()
    if not s:
        return False, "[错误] 需要 device（adb 序列号，用 devices_list 查）"
    ok, out = _adb("devices", timeout=20)
    online = [l.split()[0] for l in (out or "").splitlines()
              if "\tdevice" in l]
    if s not in online:
        return False, (f"[错误] 设备 {s} 不在线。当前在线：{online or '无'}"
                       f"\n请确认：①USB 已插好 ②目标机已开 USB 调试 "
                       f"③在目标机上确认本机的调试授权弹窗")
    return True, ""


@tool("adb_shell",
      "在另一台 Android 设备上执行 shell 命令。device 用 devices_list 查。"
      "可以 ls / cat / pull 文件、am start 启应用、input tap 模拟点击、"
      "screencap 截屏等——等于把整台设备交给 agent。",
      {"device": {"type": "string"}, "command": {"type": "string"},
       "timeout": {"type": "string"}}, ["device", "command"])
def _adb_shell(device, command, timeout="30"):
    ok, msg = _need_device(device)
    if not ok:
        return msg
    try:
        t = max(5, min(int(str(timeout)), 300))
    except Exception:
        t = 30
    ok, out = _adb("-s", str(device).strip(), "shell", str(command),
                   timeout=t)
    if not ok:
        return out
    return out or "(无输出)"


@tool("adb_devices_detail",
      "看某台 adb 设备的详细信息：型号、Android 版本、屏幕分辨率、电量。",
      {"device": {"type": "string"}}, ["device"])
def _adb_detail(device):
    ok, msg = _need_device(device)
    if not ok:
        return msg
    d = str(device).strip()
    props = {
        "型号": "ro.product.model",
        "品牌": "ro.product.brand",
        "Android": "ro.build.version.release",
        "SDK": "ro.build.version.sdk",
    }
    lines = []
    for label, key in props.items():
        ok2, v = _adb("-s", d, "shell", "getprop", key, timeout=15)
        lines.append(f"- {label}: {v.strip() if ok2 else '?'}")
    ok3, size = _adb("-s", d, "shell", "wm", "size", timeout=15)
    if ok3:
        lines.append(f"- 屏幕: {size.strip()}")
    ok4, bat = _adb("-s", d, "shell", "dumpsys", "battery", timeout=20)
    if ok4:
        m = re.search(r"level:\s*(\d+)", bat or "")
        if m:
            lines.append(f"- 电量: {m.group(1)}%")
    return f"设备 {d}：\n" + "\n".join(lines)


@tool("adb_pull",
      "把另一台设备上的文件/目录拉到本机。remote 是那台设备上的路径。",
      {"device": {"type": "string"}, "remote": {"type": "string"},
       "local": {"type": "string"}}, ["device", "remote"])
def _adb_pull(device, remote, local="."):
    ok, msg = _need_device(device)
    if not ok:
        return msg
    lp = os.path.abspath(str(local or "."))
    ok, out = _adb("-s", str(device).strip(), "pull", str(remote), lp,
                   timeout=180)
    if not ok:
        return out
    return f"已拉取 {remote} -> {lp}\n{out[-300:]}"


@tool("adb_push",
      "把本机文件推到另一台设备。",
      {"device": {"type": "string"}, "local": {"type": "string"},
       "remote": {"type": "string"}}, ["device", "local", "remote"])
def _adb_push(device, local, remote):
    ok, msg = _need_device(device)
    if not ok:
        return msg
    lp = os.path.abspath(str(local))
    if not os.path.exists(lp):
        return f"[错误] 本机文件不存在：{lp}"
    ok, out = _adb("-s", str(device).strip(), "push", lp, str(remote),
                   timeout=180)
    if not ok:
        return out
    return f"已推送 {lp} -> {remote}\n{out[-300:]}"


@tool("adb_connect_wifi",
      "用 WiFi 连接 adb 设备（目标机需先执行一次 adb tcpip 5555）。"
      "IP 用 devices_list 或 scan 查。连上后 adb_* 工具都能用。",
      {"host": {"type": "string"}, "port": {"type": "string"}}, ["host"])
def _adb_connect_wifi(host, port="5555"):
    h = str(host).strip()
    if not h:
        return "[错误] 需要 host（IP 地址）"
    p = str(port).strip() or "5555"
    ok, out = _adb("connect", f"{h}:{p}", timeout=25)
    if not ok:
        return out
    if "connected" not in (out or "").lower():
        return f"[错误] 连接失败：{out[:200]}"
    return (f"已连接 {h}:{p}\n"
            f"提示：目标机若没开过无线调试，需先用 USB 执行一次 "
            f"`adb tcpip {p}`。")


# ── 传输 2：USB 串口（开发板 / 单片机）──────────
# Termux 打不开 /dev 节点，必须借 termux-usb 拿 fd。
# pyserial 需要 fd 而不是路径，所以走 POSIX 句柄构造。

@tool("serial_list",
      "列出 USB 串口设备（开发板/单片机/Arduino）。",
      {}, [])
def _serial_list():
    if not shutil.which("termux-usb"):
        return "[错误] 缺少 termux-usb"
    ok, out = _run(["termux-usb", "-l"], timeout=15)
    if not ok:
        return out
    devs = [l.strip() for l in (out or "").splitlines() if l.strip()]
    if not devs or devs == ["[]"]:
        return ("没有 USB 设备。用 OTG 转接头插上开发板，"
                "再确认开发板被识别（部分板子需要装 CH340/CP210x 驱动）。")
    lines = [f"USB 设备 {len(devs)} 个："]
    for d in devs:
        lines.append(f"  - {d}")
    lines.append("")
    lines.append("用 serial_open(path=..., baud=115200) 打开串口。")
    return "\n".join(lines)


@tool("serial_hint",
      "USB 串口为什么打不开、怎么排查。设备没反应时先看这个。",
      {}, [])
def _serial_hint():
    import importlib.util as u
    has_serial = bool(u.find_spec("serial"))
    lines = [
        "USB 串口接入排查：",
        f"1. pyserial 是否安装：{'已装' if has_serial else '未装 —— 需要 pyserial'}",
        "2. 权限模型：Termux **不能直接打开 /dev/ttyACM***（实测 /dev 不可读）。",
        "   必须用 termux-usb -e 让 Termux:API 进程把设备 fd 传进来。",
        "3. 硬件：需要 OTG 转接头；部分开发板要外供电（手机 OTG 供电有限）。",
        "4. 驱动：CH340/CP210x/FTDI 常见，Android 内核不一定带。",
        "   `devices_list` 能看到设备但打不开串口，多半是缺驱动。",
        "",
        "已知结论（实测）：本机 OTG 主机可用、adb 可用；",
        "串口需插入真实开发板后才能验证。",
    ]
    return "\n".join(lines)
