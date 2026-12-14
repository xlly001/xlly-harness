
import os
"""Android App 管理：打开、列出、前台查询、通知监听。"""
import subprocess
import shutil
import re
from .registry import tool


def _run(cmd, timeout=8):
    try:
        env = dict(os.environ)
        env["PATH"] = env.get("PATH", "") + ":/system/bin"
        r = subprocess.run(cmd, capture_output=True, text=True,
                           timeout=timeout, stdin=subprocess.DEVNULL, env=env)
        return (r.stdout or "") + (r.stderr or "")
    except Exception as e:
        return f"[错误] {e}"


@tool("open_app",
      "打开指定应用。参数 package 是包名，如 com.tencent.mm（微信）、"
      "com.tencent.mobileqq（QQ）、com.android.settings（设置）、"
      "cn.gov.tax（个税）。不确定包名先调 list_apps。",
      {"package": {"type": "string"}}, ["package"])
def _open_app(package):
    if not package:
        return "[错误] package 为空"
    monkey = shutil.which("monkey") or "/system/bin/monkey"
    if not os.path.exists(monkey):
        return ("[失败] 系统里找不到 monkey 命令，无法启动应用。"
                "普通 Termux 权限通常不能拉起其他 App，需要 root 或 Shizuku。")
    env = dict(os.environ)
    env["PATH"] = env.get("PATH", "") + ":/system/bin"
    # /system/bin/monkey 是没有 shebang 的 shell 脚本，必须用 sh 显式执行，
    # 否则 execve 会报 "[Errno 8] Exec format error"
    argv = [monkey, "-p", package, "-c",
            "android.intent.category.LAUNCHER", "1"]
    if os.path.exists("/system/bin/sh"):
        argv = ["/system/bin/sh"] + argv
    try:
        r = subprocess.run(argv, capture_output=True, text=True, timeout=8,
                           stdin=subprocess.DEVNULL, env=env)
        out = (r.stdout or "") + (r.stderr or "")
    except Exception as e:
        return f"[错误] {e}"
    if "No activities found" in out or "monkey aborted" in out.lower():
        return f"[失败] 找不到应用 {package}，可能没装或包名错"
    if "Events injected: 1" in out or "Events injected:  1" in out:
        return f"[ok] 已打开 {package}"
    if "window manager" in out.lower():
        return ("[失败] 系统拒绝启动应用（无法连接 window manager）。"
                "这是权限限制，装了 Shizuku 或 root 才能打开其他 App。")
    return f"[结果] {out[:200]}"


@tool("list_apps",
      "列出已安装的应用。third_party=True 只看第三方，False 看全部。",
      {"third_party": {"type": "boolean", "description": "只看第三方应用，默认 true"}},
      [])
def _list_apps(third_party=True):
    cmd = ["pm", "list", "packages"]
    if third_party:
        cmd.append("-3")
    out = _run(cmd, timeout=10)
    if not out or "[错误]" in out:
        return out or "(无输出)"
    pkgs = []
    for line in out.splitlines():
        line = line.strip()
        if line.startswith("package:"):
            pkgs.append(line[8:])
    if not pkgs:
        return "未找到应用（可能需要权限）"
    pkgs.sort()
    # 如果太多，只给前 50 个
    if len(pkgs) > 50:
        return f"共 {len(pkgs)} 个，前 50：\n" + "\n".join(pkgs[:50])
    return f"共 {len(pkgs)} 个：\n" + "\n".join(pkgs)


@tool("current_app",
      "获取当前前台 App 的包名。普通 Termux 权限有限，可能拿不到。",
      {}, [])
def _current_app():
    # 方法 1：dumpsys window
    out = _run(["dumpsys", "window", "windows"], timeout=8)
    m = re.search(r"mCurrentFocus=Window\{[^}]*\s([\w\.]+)/([\w\.]+)", out)
    if m:
        return f"前台：{m.group(1)} / {m.group(2)}"
    # 方法 2：dumpsys activity
    out2 = _run(["dumpsys", "activity", "activities"], timeout=8)
    m2 = re.search(r"mResumedActivity[^}]*?([\w\.]+)/([\w\.]+)", out2)
    if m2:
        return f"前台：{m2.group(1)} / {m2.group(2)}"
    # 方法 3：dumpsys activity top
    out3 = _run(["dumpsys", "activity", "top"], timeout=8)
    m3 = re.search(r"ACTIVITY\s+([\w\.]+)/([\w\.]+)", out3)
    if m3:
        return f"前台：{m3.group(1)} / {m3.group(2)}"
    # 方法 4：读 /proc
    try:
        for pid_dir in os.listdir("/proc"):
            if not pid_dir.isdigit():
                continue
            try:
                with open(f"/proc/{pid_dir}/cmdline", "rb") as f:
                    cmd = f.read().decode("utf-8", errors="replace").split("\x00")[0]
                if "com." in cmd and "." in cmd and "com.termux" not in cmd:
                    # 太宽泛，忽略
                    pass
            except Exception as _e:
                from ..quiet import note as _qnote
                _qnote(_e, "tools/android_apps:90")
    except Exception as _e:
        from ..quiet import note as _qnote
        _qnote(_e, "tools/android_apps:92")
    return ("[无法获取前台 App] Android 12+ 限制普通应用读 dumpsys。\n"
            "可选方案：\n"
            "1. 装 Shizuku，用 Shizuku 授权后能读\n"
            "2. 用 termux-notification-list 看通知，能推断活动 App")


@tool("notification_list",
      "读取当前所有通知（需要 Termux:API）。",
      {"limit": {"type": "integer", "description": "最多返回几条，默认 10"}},
      [])
def _notification_list(limit=10):
    if not shutil.which("termux-notification-list"):
        return "[错误] 未安装 termux-api"
    try:
        import json
        r = subprocess.run(["termux-notification-list"],
                           capture_output=True, text=True, timeout=8,
                           stdin=subprocess.DEVNULL)
        items = json.loads(r.stdout) or []
    except Exception as e:
        return f"[错误] {e}"
    if not items:
        return "(无通知)"
    out = []
    for n in items[:limit]:
        pkg = n.get("packageName", "?")
        title = n.get("title", "")
        content = (n.get("content") or "")[:80]
        out.append(f"- [{pkg}] {title}: {content}")
    return "\n".join(out)
