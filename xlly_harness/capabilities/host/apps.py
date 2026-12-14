"""应用与文件启动层：打开文件 / 打开网址 / 启应用 / 列已装软件 / 装包。

[2026-10-02 新增] 零第三方依赖，只用标准库 + 平台自带命令：
  Windows  start / where / winget
  Linux    xdg-open / which / (apt|dnf|pacman|zypper|apk) 探测
  macOS    open / brew
  Android  xdg-open / termux-open / am start / pm list / pkg install
平台不支持时不抛异常，统一返回「[!!] 原因 + 补救命令」，方便 agent 直接把
补救命令念给用户。

自测：python -m xlly_harness.capabilities.host.apps
"""
from __future__ import annotations

import csv, os
import platform, re
import shutil
import subprocess
import sys, time
from ...quiet import note as _qnote

WIN, LINUX, MACOS, ANDROID, UNKNOWN = "windows", "linux", "macos", "android", "unknown"
TIMEOUT = 20

try:  # 与 probe 保持一致；probe 不可用时也能独立跑
    from .probe import osid as _probe_osid
except Exception:  # pragma: no cover
    _probe_osid = None


# ---------------------------------------------------------------- 基础设施

def osid() -> str:
    """平台标识。Android 优先于 Linux（Termux 也报 Linux）。"""
    if _probe_osid is not None:
        try:
            return _probe_osid()
        except Exception as _e:
            _qnote(_e, "capabilities/host/apps.py:37")
    if os.name == "nt" or sys.platform.startswith("win"):
        return WIN
    if "android" in (platform.platform() or "").lower():
        return ANDROID
    if sys.platform == "darwin":
        return MACOS
    if sys.platform.startswith("linux"):
        return LINUX
    return UNKNOWN


def _which(*names) -> str:
    for n in names:
        p = shutil.which(n)
        if p:
            return p
    return ""


def _run(cmd, timeout=TIMEOUT):
    """跑命令，返回 (ok, 输出)。任何情况都不抛异常。"""
    try:
        p = subprocess.run(cmd, shell=isinstance(cmd, str), timeout=timeout,
                           stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        out = (p.stdout or b"").decode("utf-8", "replace").strip()
        return p.returncode == 0, out
    except FileNotFoundError:
        return False, "命令不存在：%s" % (cmd if isinstance(cmd, str) else cmd[0])
    except subprocess.TimeoutExpired:
        return False, "超时（%ss）：%s" % (timeout, cmd)
    except Exception as e:  # noqa: BLE001
        return False, "%s: %s" % (type(e).__name__, e)


def _argv_text(cmd):
    """命令的可读形式（列表按空格拼、带空格加引号），只用于报错文案。"""
    if isinstance(cmd, (list, tuple)):
        return " ".join('"%s"' % c if " " in str(c) else str(c) for c in cmd)
    return str(cmd)


def _spawn(cmd):
    """后台启动，不等待。返回 `(ok, 消息, Popen 或 None)`。

    [2026-11-07 P0 修] 旧实现把 `cmd` 整个塞进 `["cmd", "/c", "start", "", cmd]`，
    而 `cmd` 本身就是 list → Popen 收到「列表里套列表」，抛
    `TypeError: expected str, bytes or os.PathLike object, not list`；
    这个异常被 `except Exception` 吞成 `(False, "TypeError: ...")`，
    于是 Windows 上 `launch_app` **必然**返回「启动失败」，且没人看得出原因。

    现在统一把 list 拍平后直接交给 Popen（Popen 本身不阻塞，不需要 start 兜转），
    需要 shell 解析的商店应用别名走单独的 `_spawn_via_start`，那条路径才会
    把 `start` 的返回码和 stderr 一起拿回来。
    返回值带上 Popen，调用方才能确认进程是不是真起来了，而不是「Popen 没抛错
    就算成功」。
    """
    try:
        if osid() == WIN:
            if isinstance(cmd, (list, tuple)):
                argv = [str(c) for c in cmd]
            else:
                argv = [str(cmd)]
            p = subprocess.Popen(
                argv, shell=False, stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL)
        else:
            p = subprocess.Popen(cmd, shell=isinstance(cmd, str), start_new_session=True,
                                 stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return True, "", p
    except FileNotFoundError as e:
        return False, "找不到可执行文件：%s" % (
            getattr(e, "filename", None) or _argv_text(cmd)), None
    except PermissionError as e:
        return False, "权限不足（%s）：%s" % (
            e.strerror or "拒绝访问", _argv_text(cmd)), None
    except OSError as e:
        return False, "%s: %s（winerror=%s）" % (
            type(e).__name__, e, getattr(e, "winerror", "-")), None
    except Exception as e:  # noqa: BLE001
        return False, "%s: %s" % (type(e).__name__, e), None


def _spawn_via_start(argv, timeout=15):
    """用 `cmd /c start` 交给 shell 解析（商店应用 / App 别名）。

    返回 `(ok, 说明)`。`start` 会把「系统找不到指定的文件」写在 stderr 并用
    rc=1 退出，所以这里必须同步拿到 rc 和 stderr——异步 Popen 加 DEVNULL 会把
    这种失败变成「已启动」，又是一种假装成功。
    """
    try:
        r = subprocess.run(["cmd", "/c", "start", ""] + [str(a) for a in argv],
                           capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        return False, "start 在 %d 秒内没返回（可能卡在等待用户交互）" % timeout
    except OSError as e:
        return False, "无法调用 cmd：%s" % e
    msg = (r.stderr or r.stdout or "").strip()
    if r.returncode != 0:
        return False, "start 返回码 %d：%s" % (r.returncode, msg or "无输出")
    return True, msg


def _image_pids(name):
    """tasklist 里某个镜像名（不含路径）当前的 PID 集合。

    返回 `set()` 表示查到了；返回 `None` 表示 tasklist 本身不可用/失败——
    调用方据此把话说清楚，不要把「查不了」当成「没起」。
    """
    try:
        r = subprocess.run(["tasklist", "/FO", "CSV", "/NH"],
                           capture_output=True, text=True, timeout=15)
    except (OSError, subprocess.SubprocessError):
        return None
    if r.returncode != 0:
        return None
    out = set()
    for row in csv.reader((r.stdout or "").splitlines()):
        if len(row) >= 2 and row[0].strip().lower() == name.lower():
            try:
                out.add(int(row[1].strip()))
            except ValueError:
                continue
    return out


def _confirm_launch(proc, target, before_pids=None):
    """确认进程真的起来了：等一小会儿，看它有没有启动后立刻退出。

    只回「Popen 没抛异常」是另一种「假装成功」：参数不对、缺运行库、
    需要管理员权限的程序都会先起进程再立刻退出。

    [2026-11-07 P0 修] 还有一种更隐蔽的情况：Win11 的 `system32\\notepad.exe`
    是商店应用的**转发器**，它起完真实窗口就 rc=0 退出。所以秒退 rc=0 时不能
    直接写「已正常退出」了事——要去 tasklist 看有没有新出现的同名进程。
    """
    if proc is None:
        return "[ok] 已启动：%s（没拿到进程句柄，无法确认是否存活）" % target
    deadline = time.time() + 1.0
    while time.time() < deadline and proc.poll() is None:
        time.sleep(0.05)
    rc = proc.poll()
    if rc is None:
        return "[ok] 已启动：%s（PID %d，进程仍在运行）" % (target, proc.pid)
    if rc != 0:
        return ("[!!] 启动失败：%s 启动后立即退出，退出码 %d（PID %d）\n"
                "原因方向：参数不对 / 缺少运行库 / 需要管理员权限 / 依赖的服务没起。\n"
                "下一步：在命令行手动跑一次同一命令看报错" % (target, rc, proc.pid))
    now = _image_pids(os.path.basename(target))
    if now is None:
        return ("[ok] 已启动：%s（启动器 PID %d 已正常退出；tasklist 不可用，"
                "无法进一步确认后台进程）" % (target, proc.pid))
    new = sorted(now - set(before_pids or ()))
    if new:
        return ("[ok] 已启动：%s（启动器 PID %d 已退出，实际进程 PID %s 在运行）"
                % (target, proc.pid, "、".join(str(p) for p in new)))
    return ("[?] 启动器 %s 已正常退出（rc=0），但没看到新出现的同名进程。\n"
            "两种可能：短命令本来就会跑完退出（如 cmd /c ...）；"
            "或程序把窗口挂到了别的进程名下。\n"
            "下一步：任务管理器按名称确认，或对 GUI 程序给出完整路径再试一次" % target)


def _missing(what, how):
    return "[!!] 当前平台（%s）无法%s。补救：%s" % (osid(), what, how)


# ---------------------------------------------------------------- 打开文件

def open_path(path: str) -> str:
    """用系统默认程序打开文件或文件夹。"""
    if not path or not str(path).strip():
        return "[!!] 没给路径。用法：open_path('/path/to/file.pdf')"
    path = os.path.expanduser(str(path).strip())
    if not os.path.exists(path):
        return "[!!] 路径不存在：%s" % path
    ap = os.path.abspath(path)
    oid = osid()

    if oid == WIN:
        os.startfile(ap)  # type: ignore[attr-defined]
        return "[ok] 已用默认程序打开：%s" % ap
    if oid == MACOS:
        ok, out = _run(["open", ap])
        return ("[ok] 已打开：%s" % ap) if ok else "[!!] open 失败：%s" % out

    opener = _which("xdg-open", "termux-open")
    if opener:
        ok, out, _p = _spawn([opener, ap])
        return ("[ok] 已用 %s 打开：%s" % (os.path.basename(opener), ap)) if ok \
            else "[!!] %s 失败：%s" % (opener, out)

    if oid == ANDROID:
        ok, out = _run(["am", "start", "-a", "android.intent.action.VIEW",
                        "-d", "file://" + ap])
        if ok:
            return "[ok] 已用系统 Activity 打开：%s" % ap
        return _missing("打开文件", "pkg install termux-tools（提供 termux-open）")
    return _missing("打开文件", "sudo apt install xdg-utils")


# ---------------------------------------------------------------- 打开网址

def open_url(url: str) -> str:
    """用默认浏览器打开网址。"""
    if not url or not str(url).strip():
        return "[!!] 没给网址。用法：open_url('https://example.com')"
    url = str(url).strip()
    if "://" not in url:
        url = "https://" + url
    oid = osid()

    if oid == WIN:
        os.startfile(url)  # type: ignore[attr-defined]
        return "[ok] 已用默认浏览器打开：%s" % url
    if oid == MACOS:
        ok, out = _run(["open", url])
        return ("[ok] 已打开：%s" % url) if ok else "[!!] open 失败：%s" % out

    opener = _which("xdg-open", "termux-open")
    if opener:
        ok, out, _p = _spawn([opener, url])
        if ok:
            return "[ok] 已用 %s 打开：%s" % (os.path.basename(opener), url)

    if oid == ANDROID:
        ok, out = _run(["am", "start", "-a", "android.intent.action.VIEW", "-d", url])
        if ok:
            return "[ok] 已用系统浏览器打开：%s" % url

    try:  # 标准库兜底
        import webbrowser
        if webbrowser.open(url):
            return "[ok] 已用 webbrowser 打开：%s" % url
    except Exception as _e:  # noqa: BLE001
        _qnote(_e, "capabilities/host/apps.py:158")
    return _missing("打开网址", "pkg install termux-tools" if oid == ANDROID
                    else "sudo apt install xdg-utils")


# ---------------------------------------------------------------- 启应用

def launch_app(name: str, args=None) -> str:
    """按名字启动应用。Windows 走 where/start，macOS 走 open -a，Linux 走 which。"""
    if not name or not str(name).strip():
        return "[!!] 没给应用名。用法：launch_app('notepad')"
    name = str(name).strip()
    args = [str(a) for a in (args or [])]
    oid = osid()

    if oid == WIN:
        # [2026-11-07 P0 修] 先解析出真实可执行文件，再启动；启动后用
        # _confirm_launch 确认进程没在启动后立刻退出。旧代码只要
        # _spawn 不抛异常就回「已启动」，而 _spawn 在 Windows 上必然抛
        # TypeError（嵌套 list），被吞成 False → 永远「启动失败」。
        cand = name if name.lower().endswith(".exe") else name + ".exe"
        exe = _which(cand) or ""
        if not exe and os.sep in name and os.path.exists(name):
            exe = name
        if not exe:
            ok, out = _run(["where", name])
            if ok and out.strip():
                exe = out.splitlines()[0].strip()
        if exe:
            before = _image_pids(os.path.basename(exe))
            ok, msg, proc = _spawn([exe] + args)
            if not ok:
                return ("[!!] 启动失败：%s\n目标：%s\n"
                        "补救：确认文件存在、当前用户有执行权限、没被杀软拦截"
                        % (msg, exe))
            return _confirm_launch(proc, exe, before)
        # 只剩 URI 协议（ms-settings: 之类）需要 shell 解析；App 执行别名都在
        # WindowsApps 目录里、本来就在 PATH 上，前面的 which/where 已经能解析。
        # 不认识的名字不再丢给 start：那会弹「系统找不到指定的文件」对话框并卡住，
        # 只能超时报错，反而说不清真实原因。
        # 注意用「至少两位的协议名」判断，别把 C:\... 这种盘符路径当成协议。
        if re.match(r"^[A-Za-z][A-Za-z0-9+.\-]+:", name) and not os.path.exists(name):
            ok, msg = _spawn_via_start([name] + args)
            if not ok:
                return ("[!!] 协议启动失败：%s\n具体原因：%s\n"
                        "补救：在「设置 - 默认应用」里确认该协议有注册处理程序"
                        % (name, msg))
            return ("[ok] 已交给系统 start 打开协议：%s\n"
                    "（这条路径由 shell 转发，拿不到 PID，无法直接确认程序已起%s）"
                    % (name, ("；start 输出：" + msg) if msg else ""))
        if os.sep in name or "/" in name:
            return ("[!!] 未找到可执行文件：%s\n"
                    "这是路径形式：文件不存在，或当前用户没有访问权限。\n"
                    "补救：确认拼写、盘符在线、文件没被移动或删除" % name)
        return ("[!!] 未找到可执行文件：%s\n"
                "已尝试：%s.exe、%s、where %s\n"
                "补救：给完整路径（如 C:\\\\Program Files\\\\App\\\\app.exe）；"
                "或用 winget install %s 装；商店应用请直接说应用名"
                % (name, name, name, name, name))

    if oid == MACOS:
        ok, out = _run(["open", "-a", name] + (["--args"] + args if args else []))
        if ok:
            return "[ok] 已启动：%s" % name
        return ("[!!] 未找到应用 %s。补救：brew install --cask %s"
                % (name, name.lower().replace(" ", "-")))

    found = _which(name)
    if not found:
        ok, out = _run(["which", name])
        found = out.splitlines()[0].strip() if ok and out.strip() else ""
    if found:
        ok, msg, proc = _spawn([found] + args)
        if not ok:
            return "[!!] 启动失败：%s" % msg
        return _confirm_launch(proc, found)

    if oid == ANDROID:
        if "." in name:  # 看着像包名，用 monkey 试着唤起
            ok, out = _run(["monkey", "-p", name, "-c",
                            "android.intent.category.LAUNCHER", "1"])
            if ok and "No activities found" not in out and "aborted" not in out.lower():
                return "[ok] 已通过 monkey 启动包：%s" % name
        return ("[!!] Termux 无法按名字启动 Android 应用（权限受限）。"
                "补救：用 open_app 工具传包名；list_apps 查包名；"
                "或 termux-open <uri> 唤起")
    return ("[!!] 没找到可执行文件 %s。补救：which %s 查一下，或改用绝对路径"
            % (name, name))


# ---------------------------------------------------------------- 列已装软件

def list_installed(filter_kw: str = "", limit: int = 60) -> str:
    """列出已安装软件。filter_kw 做子串过滤（不区分大小写）。"""
    oid = osid()
    rows, src = [], ""

    if oid == WIN:
        if _which("winget"):
            ok, out = _run(["winget", "list", "--accept-source-agreements"], timeout=40)
            src = "winget list"
            if ok:
                rows = [l.strip() for l in out.splitlines()[2:] if l.strip()]
        if not rows:
            ps = _which("powershell", "pwsh")
            if ps:
                cmd = ("Get-ItemProperty HKLM:\\Software\\Microsoft\\Windows\\"
                       "CurrentVersion\\Uninstall\\* | Select-Object -ExpandProperty DisplayName")
                ok, out = _run([ps, "-NoProfile", "-Command", cmd], timeout=40)
                src = "registry"
                rows = [l.strip() for l in out.splitlines() if l.strip()] if ok else []
        if not rows:
            return ("[!!] 无法枚举已装软件。补救：winget list"
                    "（winget 从 https://aka.ms/winget 安装），"
                    "或用 powershell 查 HKLM:...\\Uninstall 键")

    elif oid == MACOS:
        ok, out = _run(["ls", "/Applications"])
        src = "/Applications"
        rows = [l[:-4] for l in out.splitlines() if l.endswith(".app")] if ok else []
        if not rows:
            return ("[!!] /Applications 为空或不可读。补救：确认在 macOS 上；"
                    "或用 brew list 看命令行包")
        if _which("brew"):
            ok, out = _run(["brew", "list", "--formula"], timeout=30)
            if ok and out.strip():
                rows += ["%s (brew)" % l.strip() for l in out.splitlines() if l.strip()]
                src += " + brew"

    elif oid == ANDROID:
        ok, out = _run(["pm", "list", "packages"])
        if ok and out.strip():
            src = "pm list packages"
            rows = [l.split(":", 1)[-1].strip() for l in out.splitlines()
                    if l.startswith("package:")]
        else:
            ok, out = _run(["pkg", "list-installed"], timeout=30)
            if ok and out.strip():
                src = "pkg list-installed"
                rows = [l.split("/")[0].strip() for l in out.splitlines()
                        if l.strip() and not l.lower().startswith("listing")]
            else:
                return ("[!!] Android 枚举应用受限（pm 需 root/shell，pkg 未就绪）。"
                        "补救：用 list_apps 工具（需 Termux:API）；"
                        "Termux 包可 pkg list-installed")

    else:  # Linux 家族探测
        for tool, cmd in (("dpkg-query", ["dpkg-query", "-W", "-f=${Package}\n"]),
                          ("rpm", ["rpm", "-qa", "--qf", "%{NAME}\n"]),
                          ("pacman", ["pacman", "-Qq"]),
                          ("apk", ["apk", "info", "-v"])):
            if _which(tool):
                ok, out = _run(cmd, timeout=40)
                if ok and out.strip():
                    src = tool
                    rows = [l.strip().split()[0] for l in out.splitlines() if l.strip()]
                    break
        if not rows:
            return ("[!!] 没找到包管理器（dpkg/rpm/pacman/apk）。"
                    "补救：确认在完整 Linux 发行版上，或手动 ls /usr/bin")

    if filter_kw:
        kw = str(filter_kw).lower()
        rows = [r for r in rows if kw in r.lower()]
    total = len(rows)
    shown = rows[:max(1, int(limit))]
    lines = ["已装软件（来源：%s，共 %d 项，显示 %d 项）" % (src, total, len(shown))]
    lines += ["  " + r for r in shown]
    if total > len(shown):
        lines.append("  ... 还有 %d 项，用 filter_kw 收窄或调大 limit" % (total - len(shown)))
    return "\n".join(lines)


# ---------------------------------------------------------------- 装包

def _installer_chain():
    """返回 [(名, 探测命令, 安装模板, 说明)]，按优先级。"""
    oid = osid()
    if oid == ANDROID:
        return [("pkg", "pkg", "pkg install -y %s", "Termux 包管理器"),
                ("apt", "apt", "apt install -y %s", "Termux 内 Debian 工具链")]
    if oid == MACOS:
        return [("brew", "brew", "brew install %s", "Homebrew"),
                ("cask", "brew", "brew install --cask %s", "Homebrew Cask（GUI 应用）")]
    if oid == WIN:
        return [("winget", "winget",
                 "winget install --id %s -e --accept-package-agreements", "Windows 包管理器")]
    return [("apt-get", "apt-get", "sudo apt-get install -y %s", "Debian/Ubuntu"),
            ("dnf", "dnf", "sudo dnf install -y %s", "Fedora/RHEL"),
            ("pacman", "pacman", "sudo pacman -S --noconfirm %s", "Arch"),
            ("zypper", "zypper", "sudo zypper install -y %s", "openSUSE"),
            ("apk", "apk", "sudo apk add %s", "Alpine")]


def install_pkg(name: str, dry_run: bool = True, method: str = "") -> str:
    """安装软件包。dry_run=True（默认）只回显将执行的命令，不真装。"""
    if not name or not str(name).strip():
        return "[!!] 没给包名。用法：install_pkg('ffmpeg', dry_run=True)"
    name = str(name).strip()
    chain = _installer_chain()
    if method:
        m = str(method).lower()
        chain = [c for c in chain if c[0].startswith(m)] or chain

    picked = None
    for mgr, probe, tmpl, desc in chain:
        if _which(probe):
            picked = (mgr, tmpl, desc)
            break
    if not picked:
        names = " / ".join(c[0] for c in chain)
        return ("[!!] 当前平台（%s）没装任何包管理器（试过 %s）。"
                "补救：先装其中一个，或手动下载安装 %s" % (osid(), names, name))

    mgr, tmpl, desc = picked
    cmd = tmpl % name
    if dry_run:
        return ("[dry-run] 将用 %s（%s）安装 %s：\n  %s\n"
                "确认真要装请再调 install_pkg('%s', dry_run=False)"
                % (mgr, desc, name, cmd, name))
    ok, out = _run(cmd.split(), timeout=600)
    if ok:
        tail = "\n".join(out.splitlines()[-8:]) if out else ""
        return "[ok] 已通过 %s 安装 %s。\n%s" % (mgr, name, tail)
    return ("[!!] 安装失败（%s）：\n  %s\n补救：手动执行 `%s` 看完整报错；"
            "Windows 需管理员终端，Linux 需 sudo，Termux 用 pkg。"
            % (mgr, out[-600:], cmd))


# ---------------------------------------------------------------- 自测

def _selftest():
    def p(label, val):
        print("--- %s ---" % label)
        print(val)
        print()

    p("osid", osid())
    p("open_path 空参数", open_path(""))
    p("open_path 不存在", open_path("/no/such/file_xyz"))
    p("open_url 空参数", open_url(""))
    p("launch_app 空参数", launch_app(""))
    p("launch_app 不存在", launch_app("no_such_app_xyz"))
    p("launch_app 包名（Android 降级）", launch_app("com.termux"))
    p("list_installed", list_installed(limit=8))
    p("install_pkg dry-run", install_pkg("ffmpeg"))
    p("install_pkg 空参数", install_pkg(""))

    # 假想平台：验证降级文案，不产生副作用
    global _probe_osid
    for fake in ("windows", "macos"):
        _probe_osid = (lambda f: (lambda: f))(fake)
        p("假装 %s → list_installed" % fake, list_installed(limit=3))
        p("假装 %s → install_pkg dry-run" % fake, install_pkg("ffmpeg"))
    _probe_osid = None


if __name__ == "__main__":
    _selftest()
