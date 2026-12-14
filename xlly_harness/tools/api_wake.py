"""唤醒 Termux:API：检测、唤醒、必要时下载重装。"""

import os
import shutil
import subprocess
import time
from .registry import tool


APK_URL = ("https://github.com/termux/termux-api/releases/download/"
           "v0.53.0/termux-api-app_v0.53.0%2Bgithub.debug.apk")
APK_NAME = "termux-api-fix.apk"


def _probe(timeout=3):
    """测一次 battery_status。返回 (ok, detail)。"""
    if not shutil.which("termux-battery-status"):
        return False, "命令不存在（termux-api 包未装）"
    try:
        r = subprocess.run(["termux-battery-status"],
                           capture_output=True, text=True, timeout=timeout,
                           stdin=subprocess.DEVNULL)
        if r.returncode == 0 and r.stdout.strip():
            return True, r.stdout.strip()[:120]
        return False, f"返回码 {r.returncode}"
    except subprocess.TimeoutExpired:
        return False, "超时（应用被冻或没运行）"
    except Exception as e:
        return False, f"异常：{e}"


def _try_am_start():
    """尝试拉起 Termux:API 主 Activity。返回是否成功启动。"""
    if not shutil.which("am"):
        return False
    candidates = [
        # 新版常见包名 + 主 Activity
        ["am", "start", "-n",
         "com.termux.api/.activities.TermuxAPIMainActivity"],
        # 通用 MAIN intent
        ["am", "start", "-a", "android.intent.action.MAIN",
         "-p", "com.termux.api"],
        # 退化：只给包名
        ["am", "start", "-a", "android.intent.action.MAIN",
         "-c", "android.intent.category.LAUNCHER",
         "-p", "com.termux.api"],
    ]
    for cmd in candidates:
        try:
            r = subprocess.run(cmd, capture_output=True, text=True,
                               timeout=5, stdin=subprocess.DEVNULL)
            out = (r.stdout or "") + (r.stderr or "")
            # am start 失败通常含 "Error" / "Exception"
            if r.returncode == 0 and "Error" not in out and "Exception" not in out:
                return True
        except Exception:
            continue
    return False


def _download_apk():
    """下载 APK 到 Downloads。返回 (path, msg)。"""
    # 找可写目录
    candidates = [
        os.path.expanduser("~/storage/downloads"),
        os.path.expanduser("~/storage/shared/Download"),
        os.path.expanduser("~"),
    ]
    target_dir = None
    for d in candidates:
        if os.path.isdir(d) and os.access(d, os.W_OK):
            target_dir = d
            break
    if target_dir is None:
        return None, "找不到可写的下载目录（先跑 termux-setup-storage）"

    apk_path = os.path.join(target_dir, APK_NAME)
    if os.path.exists(apk_path):
        try:
            os.remove(apk_path)
        except Exception as _e:
            from ..quiet import note as _qnote
            _qnote(_e, "tools/api_wake:80")

    try:
        _ = subprocess.run(
            ["curl", "-sL", "-m", "120", "-o", apk_path, APK_URL],
            capture_output=True, text=True, timeout=140)
    except Exception as e:
        return None, f"curl 失败：{e}"

    if not os.path.exists(apk_path):
        return None, "下载失败（文件没生成）"

    size = os.path.getsize(apk_path)
    if size < 1000000:
        try:
            os.remove(apk_path)
        except Exception as _e:
            from ..quiet import note as _qnote
            _qnote(_e, "tools/api_wake:97")
        return None, f"下载不完整（{size} 字节，应 >1MB）"

    return apk_path, f"已下载 {size // 1024 // 1024} MB 到 {apk_path}"


def _open_apk(path):
    if shutil.which("termux-open"):
        try:
            subprocess.run(["termux-open", path], check=False, timeout=5)
            return True
        except Exception as _e:
            from ..quiet import note as _qnote
            _qnote(_e, "tools/api_wake:109")
    return False


@tool("wake_termux_api",
      "当 Termux:API 无响应（电量/WiFi/GPS/相机等调用超时）时用它。"
      "会依次尝试：唤醒 API 应用、重新下载安装、打印手动步骤。"
      "手机关机重启、被系统清理后台后常需要。",
      {"force_download": {"type": "boolean",
                          "description": "即使唤醒成功也重新下载 APK（默认 false）"}},
      [])
def _wake(force_download=False):
    lines = []

    # 1. 现状
    ok, detail = _probe()
    if ok:
        lines.append(f"[ok] Termux:API 已响应：{detail}")
        if not force_download:
            return "\n".join(lines)
    else:
        lines.append(f"[..] 当前无响应：{detail}")

    # 2. 尝试唤醒
    lines.append("[..] 尝试唤醒 Termux:API 应用...")
    started = _try_am_start()
    if started:
        lines.append("[ok] 已发出启动请求，等 3 秒...")
        time.sleep(3)
        ok2, detail2 = _probe()
        if ok2:
            lines.append(f"[ok] 唤醒成功：{detail2}")
            lines.append("无需下载，可以直接继续使用。")
            return "\n".join(lines)
        else:
            lines.append(f"[!!] 唤醒后仍无响应：{detail2}")
    else:
        lines.append("[!!] 无法通过 am 启动（应用可能被卸载）")

    # 3. 下载 APK
    lines.append("")
    lines.append("[..] 下载 Termux:API 安装包...")
    apk, msg = _download_apk()
    if apk:
        lines.append(f"[ok] {msg}")
        opened = _open_apk(apk)
        if opened:
            lines.append("[ok] 已弹出系统安装器")
            lines.append("请在手机上：点安装 -> 打开应用 -> 允许所有权限")
        else:
            lines.append(f"[..] 请手动打开文件管理器安装：{apk}")
    else:
        lines.append(f"[!!] 下载失败：{msg}")

    # 4. 手动步骤
    lines.append("")
    lines.append("如果安装后仍超时，去手机设置：")
    lines.append("  1. 设置 -> 应用 -> Termux:API -> 权限 -> 全给")
    lines.append("  2. 设置 -> 应用 -> Termux:API -> 电池 -> 无限制")
    lines.append("  3. i管家 -> 自启动管理 -> Termux:API -> 允许")
    lines.append("  4. i管家 -> 电池 -> 后台高耗电 -> Termux:API -> 允许")
    lines.append("然后回来再调一次 wake_termux_api 验证。")

    return "\n".join(lines)
