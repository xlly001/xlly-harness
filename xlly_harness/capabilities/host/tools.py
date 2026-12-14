"""桌面能力工具注册（Windows / Linux / macOS）。

[2026-10-02 新增] 把 host 能力层暴露给 agent。手机上这些工具会返回
明确的"当前平台不支持 + 怎么装"，不会崩；桌面上走真实实现。

全部懒加载：某个子模块 import 失败不影响其他工具注册。
"""
from ...tools.registry import tool


def _m(name):
    """懒加载 host 子模块。失败返回 (None, 错误文本)。"""
    try:
        import importlib
        return importlib.import_module("xlly_harness.capabilities.host." + name), ""
    except Exception as e:
        return None, "[!!] 加载 host.%s 失败：%s: %s" % (name, type(e).__name__, e)


@tool("os_info",
      "查看当前操作系统与主机信息，以及各项桌面能力是否可用。"
      "例如：这是什么系统、机器配置、能不能控制键鼠、能不能截屏。",
      {}, [])
def os_info():
    p, err = _m("probe")
    if err:
        return err
    return p.summary()


@tool("host_caps",
      "只看能力表：哪些桌面功能在当前平台可用、用什么实现、缺什么怎么装。",
      {}, [])
def host_caps():
    p, err = _m("probe")
    if err:
        return err
    caps = p.capabilities()
    lines = ["当前平台：%s" % p.osid(), ""]
    for k in sorted(caps):
        lines.append("  %-16s %s" % (k, caps[k] or "不可用"))
    miss = [k for k in caps if not caps[k]]
    if miss:
        lines.append("")
        lines.append("缺的能力与补救：")
        for k in miss:
            lines.append("  %-16s %s" % (k, p._hint(k)))

    # [2026-10-10 新增] 外部命令体检。
    # 上面那张表只覆盖 6 个命令；通知/音量/电源/端口占用/OCR/语音这些
    # 模块各自还要外部命令，以前从没被体检过 —— 用户只会看到"功能坏了"。
    # 这里把缺失项连同**安装命令**一起报出来，让补救成本一目了然。
    try:
        deps = p.dep_status()
        bad = [d for d in deps if not d["ok"]]
        if bad:
            lines.append("")
            lines.append("外部命令体检（缺失 %d / %d）：" % (len(bad), len(deps)))
            for d in bad:
                lines.append("  %-16s 需要 %s" % (d["cap"], d["want"]))
                lines.append("  %-16s %s" % ("", d["why"]))
                if d["install"]:
                    lines.append("  %-16s 装它：sudo apt install %s"
                                 % ("", d["install"]))
        elif deps:
            lines.append("")
            lines.append("外部命令体检：%d 项全部就绪。" % len(deps))
    except Exception as _e:
        lines.append("")
        lines.append("（外部命令体检不可用：%s）" % _e)
    return "\n".join(lines)


@tool("proc_list",
      "列出系统进程（按内存排序）。例如：看哪个进程最吃内存、现在的进程列表。",
      {"limit": {"type": "integer"}, "sort_by": {"type": "string"}}, [])
def proc_list(limit=20, sort_by="mem"):
    pr, err = _m("proc")
    if err:
        return err
    return pr.list_procs(limit=limit, sort_by=sort_by)


@tool("host_ports",
      "列出本机监听中的端口。例如：看哪些端口被占用、服务监听在哪。",
      {"limit": {"type": "integer"}}, [])
def host_ports(limit=25):
    pr, err = _m("proc")
    if err:
        return err
    return pr.ports(limit=limit)


@tool("proc_kill",
      "结束指定进程，pid 可逗号分隔多个。会拒绝结束 xlly 自身进程。",
      {"pid": {"type": "string"}, "force": {"type": "boolean"}}, ["pid"])
def proc_kill(pid, force=False):
    pr, err = _m("proc")
    if err:
        return err
    return pr.kill(pid, force=force)


@tool("send_keys",
      "往当前焦点窗口发送按键或打字（桌面系统）。"
      "keys 可以是 enter/tab/esc/方向键/f5 等，也可以直接是文本，"
      "组合键用 + 连，如 ctrl+c。例如：在记事本里打一段字。",
      {"keys": {"type": "string"}, "repeat": {"type": "integer"}}, ["keys"])
def send_keys(keys, repeat=1):
    g, err = _m("guiauto")
    if err:
        return err
    return g.send_keys(keys, repeat=repeat)


@tool("mouse_control",
      "控制鼠标（桌面系统）。action: move/click/rclick/mclick/double/scroll，"
      "可给 x,y 坐标。例如：点一下屏幕上的某个位置。",
      {"action": {"type": "string"}, "x": {"type": "integer"},
       "y": {"type": "integer"}, "button": {"type": "string"},
       "amount": {"type": "integer"}, "double": {"type": "boolean"}}, [])
def mouse_control(action="click", x=None, y=None, button="left", amount=0,
                  double=False):
    g, err = _m("guiauto")
    if err:
        return err
    return g.mouse(action=action, x=x, y=y, button=button, amount=amount,
                   double=double)


@tool("clipboard_rw",
      "读写系统剪贴板。action: get 读取 / set 写入（要有 text）。"
      "例如：把这段文字复制到剪贴板、看看剪贴板里是什么。",
      {"action": {"type": "string"}, "text": {"type": "string"}}, [])
def clipboard_rw(action="get", text=""):
    g, err = _m("guiauto")
    if err:
        return err
    return g.clipboard(action=action, text=text)


@tool("screen_capture",
      "截屏并保存，返回文件路径（桌面系统）。"
      "例如：截个图看看当前屏幕。",
      {"path": {"type": "string"}}, [])
def screen_capture(path=""):
    g, err = _m("guiauto")
    if err:
        return err
    return g.screenshot(path=path)


@tool("window_list",
      "列出当前打开的窗口（标题、进程、窗口ID）。"
      "例如：看看现在开了哪些窗口、有没有打开某个程序。",
      {"limit": {"type": "integer"}}, [])
def window_list(limit=20):
    g, err = _m("guiauto")
    if err:
        return err
    return g.windows(limit=limit)


@tool("browser_ctl",
      "控制 Chrome/Edge 浏览器（需带 --remote-debugging-port=9222 启动）。"
      "action: status 看是否可控 / tabs 列标签页 / open 打开网址 / "
      "close 关第 N 个标签 / hint 看各平台启动命令。"
      "例如：用浏览器打开一个网页、把当前标签页列出来。",
      {"action": {"type": "string"}, "url": {"type": "string"},
       "index": {"type": "integer"}, "port": {"type": "integer"}}, [])
def browser_ctl(action="status", url="", index=1, port=0):
    b, err = _m("browser")
    if err:
        return err
    act = str(action).lower()
    if act == "status":
        return b.status(port)
    if act == "tabs":
        return b.tabs(port)
    if act == "open":
        return b.open_url(url, port=port)
    if act == "close":
        return b.close_tab(index=index, port=port)
    if act == "hint":
        return b.launch_hint()
    return "[!!] 未知 action：%s（可用：status/tabs/open/close/hint）" % action


# ── 电源控制（power.py 的 5 个操作） ──────────────────────────────
@tool("lock_screen",
      "锁定当前屏幕（桌面系统）。例如：把电脑锁屏。",
      {"force": {"type": "boolean"}, "dry_run": {"type": "boolean"}}, [])
def lock_screen(force=False, dry_run=None):
    p, err = _m("power")
    if err:
        return err
    return p.lock_screen(force=force, dry_run=dry_run)


@tool("sleep",
      "让机器进入睡眠/待机（桌面系统）。例如：让电脑睡眠。",
      {"force": {"type": "boolean"}, "dry_run": {"type": "boolean"}}, [])
def sleep(force=False, dry_run=None):
    p, err = _m("power")
    if err:
        return err
    return p.sleep(force=force, dry_run=dry_run)


@tool("shutdown",
      "关机（桌面系统）。默认只回显将执行的命令（dry-run），force=true 才真执行。"
      "delay 为秒。例如：30 秒后关机。",
      {"delay": {"type": "integer"}, "force": {"type": "boolean"},
       "dry_run": {"type": "boolean"}}, [])
def shutdown(delay=0, force=False, dry_run=None):
    p, err = _m("power")
    if err:
        return err
    return p.shutdown(delay=delay, force=force, dry_run=dry_run)


@tool("restart",
      "重启（桌面系统）。默认只回显将执行的命令（dry-run），force=true 才真执行。"
      "例如：重启电脑。",
      {"delay": {"type": "integer"}, "force": {"type": "boolean"},
       "dry_run": {"type": "boolean"}}, [])
def restart(delay=0, force=False, dry_run=None):
    p, err = _m("power")
    if err:
        return err
    return p.restart(delay=delay, force=force, dry_run=dry_run)


@tool("logout",
      "注销当前用户会话（桌面系统）。例如：注销登录。",
      {"force": {"type": "boolean"}, "dry_run": {"type": "boolean"}}, [])
def logout(force=False, dry_run=None):
    p, err = _m("power")
    if err:
        return err
    return p.logout(force=force, dry_run=dry_run)


# ── 应用层（apps.py 的 5 个操作） ────────────────────────────────
@tool("open_path",
      "用系统默认程序打开文件或文件夹（桌面/Android）。例如：打开 ~/下载 这个目录。",
      {"path": {"type": "string"}}, ["path"])
def open_path(path=""):
    a, err = _m("apps")
    if err:
        return err
    return a.open_path(path)


@tool("open_url",
      "用默认浏览器打开网址（桌面/Android）。例如：打开 example.com。",
      {"url": {"type": "string"}}, ["url"])
def open_url(url=""):
    a, err = _m("apps")
    if err:
        return err
    return a.open_url(url)


@tool("launch_app",
      "按名字启动一个已安装的程序（桌面/Android），args 为可选参数串。"
      "例如：打开记事本 / 打开 firefox。",
      {"name": {"type": "string"}, "args": {"type": "string"}}, ["name"])
def launch_app(name="", args=None):
    a, err = _m("apps")
    if err:
        return err
    return a.launch_app(name, args=args)


@tool("list_installed",
      "列出已安装的程序/软件包（桌面/Android）。filter_kw 可按关键词过滤。"
      "例如：看看装了哪些软件、有没有装 ffmpeg。",
      {"filter_kw": {"type": "string"}, "limit": {"type": "integer"}}, [])
def list_installed(filter_kw="", limit=60):
    a, err = _m("apps")
    if err:
        return err
    return a.list_installed(filter_kw=filter_kw, limit=limit)


@tool("install_pkg",
      "安装软件包（默认 dry-run 只回显命令，dry_run=false 才真装）。"
      "method 可指定包管理器。例如：装一下 ffmpeg。",
      {"name": {"type": "string"}, "dry_run": {"type": "boolean"},
       "method": {"type": "string"}}, ["name"])
def install_pkg(name="", dry_run=True, method=""):
    a, err = _m("apps")
    if err:
        return err
    return a.install_pkg(name, dry_run=dry_run, method=method)


# ── 通知（notify.py） ────────────────────────────────────────────
@tool("notify_send",
      "发送系统通知/弹窗（桌面/Android）。例如：通知我任务完成了。",
      {"title": {"type": "string"}, "text": {"type": "string"}}, ["title"])
def notify_send(title="", text=""):
    n, err = _m("notify")
    if err:
        return err
    return n.send(title, text)


@tool("speak",
      "用系统语音朗读一段文字（桌面/Android）。例如：把这段话读出来。",
      {"text": {"type": "string"}}, ["text"])
def speak(text=""):
    n, err = _m("notify")
    if err:
        return err
    return n.speak(text)


# ── 音量（audio.py） ─────────────────────────────────────────────
@tool("volume_get",
      "读取当前系统音量百分比（桌面/Android）。例如：现在音量多少。",
      {}, [])
def volume_get():
    au, err = _m("audio")
    if err:
        return err
    return str(au.get_volume())


@tool("volume_set",
      "设置系统音量百分比 0-100（桌面/Android）。例如：把音量调到 30%。",
      {"percent": {"type": "integer"}}, ["percent"])
def volume_set(percent=50):
    au, err = _m("audio")
    if err:
        return err
    return au.set_volume(percent)


@tool("volume_mute",
      "静音或取消静音（桌面/Android）。on=true 静音 / false 取消 / 不传则切换。",
      {"on": {"type": "boolean"}}, [])
def volume_mute(on=None):
    au, err = _m("audio")
    if err:
        return err
    return au.mute(on)
