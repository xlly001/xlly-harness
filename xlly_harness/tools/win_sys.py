"""Windows 系统管理工具：服务 / 计划任务 / 环境变量 / 自启项 / 注册表。

[2026-10-02 新增] 便携版在 Windows 上跑时，sysops 只覆盖了
sys_info / sys_procs / sys_ports / sys_service 这几个只读查询；
本模块补齐「可写」的那一半：启停服务、加计划任务、改环境变量、
管自启项、读写注册表白名单路径。

设计口径（和 sysops 保持一致）：
    全部走系统自带命令（sc / schtasks / setx / reg）或标准库 winreg，
    不引入任何第三方包——便携运行时是 python.org embeddable 版，
    没有 pip，装不了 pywin32。
    子进程统一 encoding="utf-8", errors="ignore"，避免中文 GBK 炸栈。
    失败一律返回可读中文原因，绝不抛异常给上层。
"""
from __future__ import annotations

import os
import subprocess
import sys

from .registry import tool

IS_WIN = os.name == "nt"


def _decode(b):
    """Windows 控制台默认 GBK，PowerShell 有时 UTF-8。逐个试，选没有替换字符的。"""
    for enc in ("utf-8", "gbk"):
        try:
            s = b.decode(enc)
            if "\ufffd" not in s:
                return s
        except Exception:
            continue
    return b.decode("utf-8", "ignore")


def _run(cmd, timeout=25):
    """跑系统命令，返回 (rc, 输出文本)。异常吞掉转可读文本。"""
    if not IS_WIN:
        return 1, "[错误] 这是 Windows 专用工具，当前系统是 %s" % sys.platform
    try:
        r = subprocess.run(cmd, capture_output=True, timeout=timeout, shell=False)
        return r.returncode, _decode((r.stdout or b"") + (r.stderr or b"")).strip()
    except FileNotFoundError:
        return 127, "[错误] 命令不存在：%s" % cmd[0]
    except subprocess.TimeoutExpired:
        return 124, "[超时] 超时（%ss）" % timeout
    except Exception as e:
        return 1, "[错误] %s: %s" % (type(e).__name__, e)


def _need_admin_hint(text):
    """把 Windows 的权限报错翻成人话。"""
    low = (text or "").lower()
    if "access is denied" in low or "拒绝访问" in (text or "") or "error 5" in low:
        return text + "\n[提示] 拒绝访问：该操作需要管理员权限，请用管理员身份重跑。"
    return text


@tool("win_service",
      "Windows 服务管理：list 列出服务，query 查状态，start/stop/restart 启停。"
      "需要管理员权限才能启停。补 sysops 只读的 sys_service。",
      {"action": {"type": "string"}, "name": {"type": "string"}},
      ["action"])
def win_service(action, name=""):
    a = (action or "").strip().lower()
    if a == "list":
        rc, out = _run(["sc", "query", "type=", "service", "state=", "all"])
        if rc != 0:
            return _need_admin_hint(out)
        lines = [l for l in out.splitlines() if "SERVICE_NAME" in l or "DISPLAY_NAME" in l]
        return "\n".join(lines[:200]) or "[ok] 没有查到服务"
    if a == "query":
        if not name:
            return "[错误] query 需要 name 参数"
        rc, out = _run(["sc", "query", name])
        return _need_admin_hint(out)
    if a in ("start", "stop", "restart", "pause", "continue"):
        if not name:
            return "[错误] %s 需要 name 参数" % a
        if a == "restart":
            _run(["sc", "stop", name])
            rc, out = _run(["sc", "start", name])
        else:
            rc, out = _run(["sc", a, name])
        if rc == 0:
            return "[ok] 服务 %s 执行 %s 成功\n%s" % (name, a, out)
        return _need_admin_hint(out)
    return "[错误] 未知 action：%s（可用 list/query/start/stop/restart）" % action


@tool("win_task",
      "Windows 计划任务管理：list 列出，query 查详情，create 新建，delete 删除，run 立即执行。",
      {"action": {"type": "string"}, "name": {"type": "string"},
       "cmd": {"type": "string"}, "when": {"type": "string"}},
      ["action"])
def win_task(action, name="", cmd="", when="DAILY"):
    a = (action or "").strip().lower()
    if a == "list":
        rc, out = _run(["schtasks", "/query", "/fo", "TABLE"])
        if rc != 0:
            return _need_admin_hint(out)
        return "\n".join(out.splitlines()[:120])
    if a == "query":
        if not name:
            return "[错误] query 需要 name 参数"
        rc, out = _run(["schtasks", "/query", "/tn", name, "/v", "/fo", "LIST"])
        return _need_admin_hint(out)
    if a == "create":
        if not name or not cmd:
            return "[错误] create 需要 name 和 cmd 参数"
        rc, out = _run(["schtasks", "/create", "/tn", name, "/tr", cmd, "/sc", when or "DAILY", "/f"])
        if rc == 0:
            return "[ok] 计划任务已创建：%s\n%s" % (name, out)
        return _need_admin_hint(out)
    if a == "delete":
        if not name:
            return "[错误] delete 需要 name 参数"
        rc, out = _run(["schtasks", "/delete", "/tn", name, "/f"])
        return ("[ok] 已删除 %s" % name) if rc == 0 else _need_admin_hint(out)
    if a == "run":
        if not name:
            return "[错误] run 需要 name 参数"
        rc, out = _run(["schtasks", "/run", "/tn", name])
        return ("[ok] 已触发 %s" % name) if rc == 0 else _need_admin_hint(out)
    return "[错误] 未知 action：%s（可用 list/query/create/delete/run）" % action


@tool("win_env",
      "Windows 环境变量：get 读（scope=user/system/process），set 写（user/system），"
      "delete 删。set 走 setx，对当前进程不生效，需要新开窗口才可见。",
      {"action": {"type": "string"}, "name": {"type": "string"},
       "value": {"type": "string"}, "scope": {"type": "string"}},
      ["action"])
def win_env(action, name="", value="", scope="user"):
    a = (action or "").strip().lower()
    sc = (scope or "user").lower()
    if a == "get":
        if name:
            v = os.environ.get(name)
            if v is None:
                return "[ok] %s 未设置（当前进程环境）" % name
            return "%s=%s" % (name, v)
        keys = sorted(os.environ.keys())
        return "\n".join("=".join((k, os.environ.get(k, ""))) for k in keys[:200])
    if a == "set":
        if not name or value == "":
            return "[错误] set 需要 name 和 value 参数"
        flag = "/M" if sc == "system" else None
        cmd = ["setx", name, value] + ([flag] if flag else [])
        rc, out = _run(cmd)
        if rc == 0:
            return "[ok] 已写入 %s（作用域 %s）。注意：对已打开的进程不生效。" % (name, sc)
        return _need_admin_hint(out)
    if a == "delete":
        if not name:
            return "[错误] delete 需要 name 参数"
        import winreg as wr
        root = wr.HKEY_LOCAL_MACHINE if sc == "system" else wr.HKEY_CURRENT_USER
        sub = r"SYSTEM\CurrentControlSet\Control\Session Manager\Environment" if sc == "system" \
            else r"Environment"
        try:
            with wr.OpenKey(root, sub, 0, wr.KEY_SET_VALUE) as k:
                wr.DeleteValue(k, name)
            return "[ok] 已删除 %s（作用域 %s）" % (name, sc)
        except FileNotFoundError:
            return "[错误] %s 不存在" % name
        except PermissionError:
            return "[错误] 拒绝访问：删系统级变量需要管理员权限"
        except Exception as e:
            return "[错误] %s: %s" % (type(e).__name__, e)
    return "[错误] 未知 action：%s（可用 get/set/delete）" % action


@tool("win_startup",
      "Windows 开机自启项管理：list 列出（注册表 Run 键 + 启动文件夹），"
      "add 添加，delete 删除。默认写当前用户。",
      {"action": {"type": "string"}, "name": {"type": "string"},
       "path": {"type": "string"}, "scope": {"type": "string"}},
      ["action"])
def win_startup(action, name="", path="", scope="user"):
    import winreg as wr
    a = (action or "").strip().lower()
    sc = (scope or "user").lower()
    if sc == "system":
        root, sub = wr.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Run"
    else:
        root, sub = wr.HKEY_CURRENT_USER, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Run"
    if a == "list":
        rows = []
        try:
            with wr.OpenKey(root, sub, 0, wr.KEY_READ) as k:
                i = 0
                while True:
                    try:
                        n, v, _t = wr.EnumValue(k, i)
                    except OSError:
                        break
                    rows.append("%s = %s" % (n, v))
                    i += 1
        except FileNotFoundError:
            pass
        folder = os.path.join(os.environ.get("APPDATA", ""),
                              r"Microsoft\Windows\Start Menu\Programs\Startup")
        if os.path.isdir(folder):
            for f in sorted(os.listdir(folder)):
                rows.append("[启动文件夹] %s" % f)
        return "\n".join(rows) if rows else "[ok] 没有自启项"
    if a == "add":
        if not name or not path:
            return "[错误] add 需要 name 和 path 参数"
        try:
            with wr.CreateKeyEx(root, sub, 0, wr.KEY_SET_VALUE) as k:
                wr.SetValueEx(k, name, 0, wr.REG_SZ, path)
            return "[ok] 已添加自启：%s -> %s" % (name, path)
        except PermissionError:
            return "[错误] 拒绝访问：写系统级自启需要管理员权限"
        except Exception as e:
            return "[错误] %s: %s" % (type(e).__name__, e)
    if a == "delete":
        if not name:
            return "[错误] delete 需要 name 参数"
        try:
            with wr.OpenKey(root, sub, 0, wr.KEY_SET_VALUE) as k:
                wr.DeleteValue(k, name)
            return "[ok] 已删除自启项：%s" % name
        except FileNotFoundError:
            return "[错误] 自启项 %s 不存在" % name
        except Exception as e:
            return "[错误] %s: %s" % (type(e).__name__, e)
    return "[错误] 未知 action：%s（可用 list/add/delete）" % action


# 允许写的注册表根：只放当前用户，避免一条指令把系统写坏
_REG_ROOTS = {
    "hkcu": "HKEY_CURRENT_USER",
    "hklm": "HKEY_LOCAL_MACHINE",
}


@tool("win_reg",
      "Windows 注册表读写（白名单限制在 HKCU / HKLM 下）。"
      "action=get 读值，set 写值，list 列子键，delete 删值。"
      "写 HKLM 需要管理员权限。这是改系统状态的操作，务必确认路径。",
      {"action": {"type": "string"}, "path": {"type": "string"},
       "name": {"type": "string"}, "value": {"type": "string"},
       "kind": {"type": "string"}},
      ["action", "path"])
def win_reg(action, path, name="", value="", kind="sz"):
    import winreg as wr
    a = (action or "").strip().lower()
    p = (path or "").strip()
    root_name, _, sub = p.partition("\\")
    key = _REG_ROOTS.get(root_name.lower())
    if key is None:
        return "[错误] 注册表根只允许 HKCU 或 HKLM，收到：%s" % root_name
    root = wr.HKEY_CURRENT_USER if key == "HKCU" else wr.HKEY_LOCAL_MACHINE
    types = {"sz": wr.REG_SZ, "dword": wr.REG_DWORD, "expand": wr.REG_EXPAND_SZ,
             "qword": wr.REG_QWORD}
    if a == "get":
        try:
            with wr.OpenKey(root, sub, 0, wr.KEY_READ) as k:
                if name:
                    v, t = wr.QueryValueEx(k, name)
                    return "%s\\%s  %s = %r" % (key, sub, name, v)
                nsub, nval, _t = wr.QueryInfoKey(k)[0], None, None
                return "[ok] 键存在，子键数=%d，值数=%d" % wr.QueryInfoKey(k)[0:2]
        except FileNotFoundError:
            return "[错误] 注册表路径不存在：%s" % p
        except Exception as e:
            return "[错误] %s: %s" % (type(e).__name__, e)
    if a == "list":
        try:
            with wr.OpenKey(root, sub, 0, wr.KEY_READ) as k:
                rows, i = [], 0
                while True:
                    try:
                        rows.append("[子键] " + wr.EnumKey(k, i))
                    except OSError:
                        break
                    i += 1
                i = 0
                while True:
                    try:
                        n, v, _t = wr.EnumValue(k, i)
                    except OSError:
                        break
                    rows.append("[值] %s = %r" % (n, v))
                    i += 1
                return "\n".join(rows) if rows else "[ok] 键为空"
        except FileNotFoundError:
            return "[错误] 注册表路径不存在：%s" % p
        except Exception as e:
            return "[错误] %s: %s" % (type(e).__name__, e)
    if a == "set":
        if not name:
            return "[错误] set 需要 name 参数"
        t = types.get((kind or "sz").lower(), wr.REG_SZ)
        data = value
        if t in (wr.REG_DWORD, wr.REG_QWORD):
            try:
                data = int(value)
            except ValueError:
                return "[错误] kind=%s 时 value 必须是整数" % kind
        try:
            with wr.CreateKeyEx(root, sub, 0, wr.KEY_SET_VALUE) as k:
                wr.SetValueEx(k, name, 0, t, data)
            return "[ok] 已写入 %s\\%s  %s = %r" % (key, sub, name, data)
        except PermissionError:
            return "[错误] 拒绝访问：写 HKLM 需要管理员权限"
        except Exception as e:
            return "[错误] %s: %s" % (type(e).__name__, e)
    if a == "delete":
        if not name:
            return "[错误] delete 需要 name 参数"
        try:
            with wr.OpenKey(root, sub, 0, wr.KEY_SET_VALUE) as k:
                wr.DeleteValue(k, name)
            return "[ok] 已删除值 %s" % name
        except FileNotFoundError:
            return "[错误] 值不存在：%s" % name
        except Exception as e:
            return "[错误] %s: %s" % (type(e).__name__, e)
    return "[错误] 未知 action：%s（可用 get/set/list/delete）" % action
