"""手机端系统级工具（2026-10-03）。

补的是 tools/android_more.py 之外那批**偏系统管理**的 Termux:API 能力：
启动 Android Activity / 发 Intent、唤醒锁、Termux 自身设置重载、
数据备份恢复、通知频道、脚本 shebang 修正。

[!] 边界：termux-keystore（密钥库写入）、termux-reset（抹掉 Termux 数据）
    刻意不接 —— 前者涉隐私，后者不可逆。

纯 stdlib，沿用 _need / _run 风格。
"""
import shutil
import subprocess

from .registry import tool


def _need(cmd):
    return None if shutil.which(cmd) else f"[错误] 缺少 {cmd}，请 pkg install termux-api"


def _run(cmd, timeout=30):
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


@tool("android_intent",
      "用 Android am 启动界面或发意图。action=start 启动组件 / intent 发隐式意图。"
      "例：open settings -> action=intent, args='-a android.settings.SETTINGS'；"
      "起 App -> action=start, args='-n com.tencent.mm/.ui.LauncherUI'。"
      "仅用于操作自己的手机。部分 Intent 会被系统权限拦下，属正常。",
      {"action": {"type": "string"}, "args": {"type": "string"}}, ["action", "args"])
def _android_intent(action, args):
    miss = _need("termux-am")
    if miss:
        return miss
    act = (action or "").strip().lower()
    raw = (args or "").strip()
    if not raw:
        return "[错误] args 不能空，例如 '-a android.settings.SETTINGS'"
    if act == "start":
        cmd = ["termux-am", "start"] + raw.split()
    elif act == "intent":
        cmd = ["termux-am", "intent"] + raw.split()
    else:
        return "[错误] action 只能是 start / intent"
    ok, text = _run(cmd, timeout=20)
    if not ok:
        return text
    return "[ok] 已发送：" + " ".join(cmd[1:]) + (("\n" + text) if text else "")


@tool("wake_lock",
      "开关 Termux 的唤醒锁。on=true 持有（长时间跑任务防休眠）、false 释放。",
      {"on": {"type": "boolean"}}, ["on"])
def _wake_lock(on):
    cmd = "termux-wake-lock" if on else "termux-wake-unlock"
    miss = _need(cmd)
    if miss:
        return miss
    ok, text = _run([cmd], timeout=15)
    if not ok:
        return text
    return f"[ok] 唤醒锁已{'持有' if on else '释放'}"


@tool("storage_setup",
      "申请 Termux 的共享存储访问权限（会在手机上弹系统授权框）。"
      "首次访问 /sdcard 失败时用它。",
      {}, [])
def _storage_setup():
    miss = _need("termux-setup-storage")
    if miss:
        return miss
    ok, text = _run(["termux-setup-storage"], timeout=60)
    if not ok:
        return text + "\n  注意：这一步会弹系统框，需要你在手机上点「允许」。"
    return "[ok] 已发起存储授权请求（手机上点允许后生效）"


@tool("termux_reload", "让 Termux 重新读取配置文件（改过 termux.properties 之后用）。", {}, [])
def _termux_reload():
    miss = _need("termux-reload-settings")
    if miss:
        return miss
    ok, text = _run(["termux-reload-settings"], timeout=15)
    if not ok:
        return text
    return "[ok] 已通知 Termux 重载设置"


@tool("termux_backup",
      "备份 / 恢复 Termux 自身数据（含 home 与 usr）。action=backup 传 path 存快照；"
      "action=restore 传 path 还原。注意：restore 会覆盖当前 Termux 数据，谨慎。",
      {"action": {"type": "string"}, "path": {"type": "string"}}, ["action", "path"])
def _termux_backup(action, path):
    act = (action or "").strip().lower()
    p = (path or "").strip()
    if act == "backup":
        cmd = "termux-backup"
    elif act == "restore":
        cmd = "termux-restore"
    else:
        return "[错误] action 只能是 backup / restore"
    miss = _need(cmd)
    if miss:
        return miss
    if not p:
        return "[错误] 需要传 path（.tar.gz 快照路径）"
    ok, text = _run([cmd, p], timeout=600)
    if not ok:
        return text
    return f"[ok] 已{'备份到' if act == 'backup' else '从文件恢复'} {p}"


@tool("notif_channel",
      "创建或删除 Termux 的通知频道（Android 8+）。频道用来给不同类通知设不同提示音/优先级。"
      "action=create 需要 id 和 name；action=delete 需要 id。"
      "注意：Termux 本身不支持列出频道。",
      {"action": {"type": "string"}, "id": {"type": "string"},
       "name": {"type": "string"}}, ["action", "id"])
def _notif_channel(action, id, name=""):
    miss = _need("termux-notification-channel")
    if miss:
        return miss
    act = (action or "").strip().lower()
    cid = (id or "").strip()
    if not cid:
        return "[错误] 需要传 id（频道标识）"
    if act == "create":
        if not (name or "").strip():
            return "[错误] create 需要传 name（频道显示名）"
        ok, text = _run(["termux-notification-channel", cid, name.strip()], timeout=15)
    elif act == "delete":
        ok, text = _run(["termux-notification-channel", "-d", cid], timeout=15)
    else:
        return "[错误] action 只能是 create / delete"
    if not ok:
        return text
    return "[ok] 频道 %s 已%s" % (cid, "创建/更新" if act == "create" else "删除")

@tool("fix_shebang",
      "批量修正脚本首行的 shebang（换掉 /usr/bin/env 或 Termux 不可用的解释器路径）。"
      "移植脚本、修脚本报 bad interpreter 时用。",
      {"path": {"type": "string"}}, ["path"])
def _fix_shebang(path):
    miss = _need("termux-fix-shebang")
    if miss:
        return miss
    p = (path or "").strip()
    if not p:
        return "[错误] 需要传 path"
    ok, text = _run(["termux-fix-shebang", p], timeout=30)
    if not ok:
        return text
    return f"[ok] 已修正 {p} 的 shebang" + (("\n" + text) if text else "")
