"""手机特权通道工具（Shizuku / adb）。

[2026-10-03 新增] 起因：普通 App 权限下，Termux **看不见**任何别的应用——
ps 只有自己、/proc/net 读不到、dumpsys 不存在、Android/data 进不去。
想审计或处置一个可疑 App，等于两眼一抹黑。

这个模块把两条"合法提权"通道封成工具：
  * Shizuku（rish 脚本）—— 用户手动启动一次 Shizuku 后，Termux 即可借它的
    权限跑特权命令，无需 root、无需解锁 bootloader、不清数据。
  * adb（无线调试 / USB）—— 本机或另一台机器上的 adb 连上手机后，
    走 `adb shell` 执行同样的事。

通道打通后能做的事（普通权限完全做不到）：
  看任意应用详情 / 看所有进程 / 看真实网络连接 / 抓 logcat /
  强制停止 / 禁用 / 卸载应用。

[!] 边界：本模块只做「查看 + 用户显式要求的管理动作」，不碰提权持久化、
    不注入进程、不绕过应用自身的安全校验。
"""
import os
import re
import shutil  # noqa: F401（保留给其它调用点）
import subprocess

from .registry import tool
from ..utils import os_compat as _osc

# [2026-10-18 修] 便携版 adb 在 <项目根>/runtime/platform-tools/，故意不进 PATH；
# 本模块后面全用 `["adb", ...]` 按名字调用，所以这里把它的目录前插一次（幂等）。
# 不做的话：明明有 adb，工具却报"本机没装 adb"。
_osc.ensure_adb_on_path()

HOME = os.path.expanduser("~")
RISH_PATHS = [
    os.path.join(HOME, "rish"),
    "/data/data/com.termux/files/usr/bin/rish",
    "/storage/emulated/0/data/rish",
]


def _run(cmd, timeout=25):
    """跑命令，返回 (ok, text)。永不抛异常。"""
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        return False, f"[超时] 超时（{timeout}s）"
    except Exception as e:
        return False, f"[错误] {type(e).__name__}: {e}"
    out = (r.stdout or "").strip()
    err = (r.stderr or "").strip()
    if r.returncode != 0:
        return False, f"[错误] 退出码 {r.returncode}：{(err or out)[:220]}"
    return True, out


def _find_rish():
    for p in RISH_PATHS:
        if os.path.isfile(p) and os.access(p, os.X_OK):
            return p
    return None


def _shizuku_installed():
    ok, out = _run(["pm", "list", "packages"], timeout=15)
    if not ok:
        return None
    return "moe.shizuku.privileged.api" in out


def _rish_works():
    rish = _find_rish()
    if not rish:
        return False, "找不到 rish 脚本"
    ok, out = _run([rish, "-c", "id"], timeout=15)
    if ok and "uid=" in out:
        return True, out.splitlines()[0][:120]
    return False, (out or "").splitlines()[0][:180] if out else "无输出"


def _adb_works():
    if not _osc.find_adb():
        return False, "本机没装 adb"
    ok, out = _run(["adb", "devices"], timeout=15)
    if not ok:
        return False, out
    lines = [l for l in out.splitlines()[1:] if l.strip() and "offline" not in l]
    if lines:
        return True, lines[0].split()[0]
    return False, "adb 没有已连接的设备"


@tool("priv_status",
      "查看手机特权通道状态（Shizuku / adb 哪条能用）。"
      "要做「看别的应用在干什么」「强制停止」「卸载应用」这类普通权限做不到的事，"
      "先跑这个看通道通不通，它会告诉你下一步该做什么。",
      {}, [])
def _priv_status():
    lines = ["[特权通道检测]"]
    inst = _shizuku_installed()
    if inst is None:
        lines.append("  Shizuku      : 查不到（pm 不可用）")
    elif inst:
        lines.append("  Shizuku 应用 : 已安装")
    else:
        lines.append("  Shizuku 应用 : 未安装")
        lines.append("    -> 装它：Download/shizuku.apk（点开安装即可）")

    rish = _find_rish()
    lines.append("  rish 脚本    : " + (rish if rish else "未找到"))

    if rish:
        ok, info = _rish_works()
        if ok:
            lines.append("  rish 通道    : [ok] 可用 -> " + info)
        else:
            lines.append("  rish 通道    : [!!] 不通 -> " + info)
            lines.append("    -> 需要先打开 Shizuku 应用并启动它的服务")
            lines.append("       （启动方式：Shizuku 里选「通过无线调试启动」，按提示配对）")

    ok2, info2 = _adb_works()
    if ok2:
        lines.append("  adb 通道     : [ok] 已连接 -> " + info2)
    else:
        lines.append("  adb 通道     : [--] " + info2)

    if ((rish and _rish_works()[0]) or ok2):
        lines.append("")
        lines.append("  至少一条通道可用，可以用 priv_run 跑特权命令了。")
    else:
        lines.append("")
        lines.append("  两条通道都不通。先任选其一：")
        lines.append("    A) 装 Shizuku -> 应用里「通过无线调试启动」-> 配对后 rish 自动可用")
        lines.append("    B) 开无线调试 -> 把「配对码 端口」给 agent -> adb 直接连")
    return "\n".join(lines)


@tool("priv_run",
      "通过特权通道执行一条 shell 命令（优先用 rish，退回 adb）。"
      "通道打通后你能做的例子："
      "cmd='pm list packages'、'dumpsys package <包名>'、'ps -A'、"
      "'netstat'、'logcat -d -t 200'、'am force-stop <包名>'、'pm uninstall <包名>'。"
      "仅供理清自己手机上的状况与处置自己的应用。",
      {"cmd": {"type": "string"}, "timeout": {"type": "integer"}}, ["cmd"])
def _priv_run(cmd, timeout=30):
    c = (cmd or "").strip()
    if not c:
        return "[错误] cmd 不能为空"

    rish = _find_rish()
    if rish:
        ok, out = _run([rish, "-c", c], timeout=int(timeout or 30))
        if ok:
            body = out if out else "(无输出)"
            return "[ok] 经 Shizuku 执行：\n" + body[:4000]
        first = (out or "").splitlines()[0][:120] if out else ""
        if "Request timeout" in (out or ""):
            return ("[!!] Shizuku 服务没在跑（rish 连不上）。\n"
                    "  先打开 Shizuku 应用启动服务，再重试。\n"
                    "  原始信息：" + first)

    ok2, dev = _adb_works()
    if ok2:
        ok3, out3 = _run(["adb", "shell", c], timeout=int(timeout or 30))
        if ok3:
            return "[ok] 经 adb 执行：\n" + (out3 if out3 else "(无输出)")[:4000]
        return "[!!] adb 执行失败：" + (out3 or "")[:200]

    return ("[!!] 两条通道都不通。先跑 priv_status 看该做什么。\n"
            "  最快路径：装 Shizuku -> 应用内「通过无线调试启动」")


def _priv(cmd, timeout=30):
    """内部用：借用可用通道跑命令，返回 (ok, text)。"""
    rish = _find_rish()
    if rish:
        ok, out = _run([rish, "-c", cmd], timeout=timeout)
        if ok:
            return True, out
    ok2, dev = _adb_works()
    if ok2:
        return _run(["adb", "shell", cmd], timeout=timeout)
    return False, "两条特权通道都不可用（先跑 priv_status）"


@tool("app_audit",
      "深度审计一个已安装应用（普通权限下完全看不到）：包名、版本、安装/更新时间、"
      "数据目录、实际授予的权限、导出的组件、运行进程。"
      "排查可疑 App、想搞清它要了什么权时用。",
      {"package": {"type": "string"}}, ["package"])
def _app_audit(package):
    pkg = (package or "").strip()
    if not pkg:
        return "[错误] 需要包名，例如 com.dgizn.sniw"

    ok, out = _priv("dumpsys package " + pkg, timeout=40)
    if not ok:
        return "[!!] 拿不到信息：" + (out or "")[:200]

    lines = [f"[审计] {pkg}"]
    for key, label in [
        ("versionName", "版本名"), ("versionCode", "版本号"),
        ("firstInstallTime", "首次安装"), ("lastUpdateTime", "最后更新"),
        ("installerPackageName", "安装来源"), ("dataDir", "数据目录"),
        ("codePath", "APK 路径"), ("userId", "用户 ID"),
    ]:
        m = re.search(r"\b" + key + r"=([^\s]+)", out)
        if m:
            lines.append(f"  {label}: {m.group(1)}")

    granted = re.findall(r"granted=(\w+),\s*flags=\[[^\]]*\]", out)
    perms = re.findall(r"(android\.permission\.[A-Z_]+): granted=(\w+)", out)
    if perms:
        lines.append("  权限：")
        for name, g in perms[:24]:
            mark = "[授予]" if g == "true" else "[未授]"
            lines.append(f"    {mark} {name.replace('android.permission.', '')}")
        if len(perms) > 24:
            lines.append(f"    ...（共 {len(perms)} 项）")

    acts = re.findall(r"([a-zA-Z0-9_.]+\.[A-Za-z0-9_$]+Activity)\b", out)
    if acts:
        lines.append("  活动组件：" + ", ".join(sorted(set(acts))[:8]))

    ok2, ps_out = _priv(f"ps -A -o PID,NAME | grep {pkg.split('.')[-1]}", timeout=20)
    if ok2 and ps_out.strip():
        lines.append("  当前进程：")
        for l in ps_out.strip().splitlines()[:5]:
            lines.append("    " + l.strip()[:70])
    else:
        lines.append("  当前进程：没有在跑")
    return "\n".join(lines)


@tool("app_control",
      "管理一个应用：action=stop 强制停止 / disable 禁用（不卸载） / "
      "enable 恢复 / uninstall 卸载 / clear 清数据。"
      "对可疑或骚扰类应用做处置时用。uninstall 与 clear 不可逆，先确认再调。",
      {"action": {"type": "string"}, "package": {"type": "string"}}, ["action", "package"])
def _app_control(action, package):
    act = (action or "").strip().lower()
    pkg = (package or "").strip()
    if not pkg:
        return "[错误] 需要包名"
    cmds = {
        "stop":      f"am force-stop {pkg}",
        "disable":   f"pm disable-user --user 0 {pkg}",
        "enable":    f"pm enable {pkg}",
        "uninstall": f"pm uninstall --user 0 {pkg}",
        "clear":     f"pm clear {pkg}",
    }
    if act not in cmds:
        return "[错误] action 只能是：" + " / ".join(cmds)
    ok, out = _priv(cmds[act], timeout=45)
    if not ok:
        return f"[!!] {act} 失败：" + (out or "")[:200]
    label = {"stop": "已强制停止", "disable": "已禁用（图标还在，跑不起来了）",
             "enable": "已恢复启用", "uninstall": "已卸载",
             "clear": "已清空数据"}[act]
    return f"[ok] {label}：{pkg}\n  {out.strip()[:160]}"


@tool("priv_adb_pair",
      "用无线调试配对并连接本机 adb。pair_code 与 port 从手机「开发者选项 → "
      "无线调试 → 使用配对码配对设备」里读（屏幕上会显示 6 位码和一个端口号）。"
      "连上后 priv_run / app_audit / app_control 就都能用了。",
      {"port": {"type": "string"}, "pair_code": {"type": "string"},
       "connect_port": {"type": "string"}}, ["port", "pair_code"])
def _priv_adb_pair(port, pair_code, connect_port=""):
    port = str(port or "").strip()
    code = str(pair_code or "").strip()
    cport = str(connect_port or "").strip()
    if not port or not code:
        return "[错误] 需要 port 和 pair_code（手机无线调试界面里那两个数）"
    host = "127.0.0.1"
    ok, out = _run(["adb", "pair", f"{host}:{port}", code], timeout=45)
    if not ok:
        return ("[!!] 配对失败：" + (out or "")[:200] +
                "\n  常见原因：配对框已经过期（重新点一次「使用配对码配对设备」），"
                "或端口/配对码抄错了。")
    lines = ["[ok] 配对成功：" + out.splitlines()[-1][:120] if out else "[ok] 配对成功"]
    if cport:
        ok2, out2 = _run(["adb", "connect", f"{host}:{cport}"], timeout=30)
        lines.append(("[ok] 已连接：" if ok2 else "[!!] 连接失败：") + (out2 or "")[:150])
    else:
        lines.append("  提示：还要给 connect_port（无线调试主界面那个端口，"
                     "通常和配对端口不同），才能建立连接。")
    return "\n".join(lines)


@tool("wifi_priv",
      "经特权通道控制 WiFi（普通权限只能开关和看，做不到这些）。"
      "action 可选：status 详情 / scan 扫描 / results 扫描结果 / "
      "connect 连指定网络（带 ssid，可选 psk） / disconnect 断开 / "
      "hotspot_on 开热点（ssid + psk） / hotspot_off 关热点 / networks 已保存网络。"
      "Android 11+ 的 cmd wifi 提供这些能力；部分子命令厂商可能裁剪，失败会原样报错。",
      {"action": {"type": "string"}, "ssid": {"type": "string"},
       "psk": {"type": "string"}}, ["action"])
def _wifi_priv(action, ssid="", psk=""):
    act = (action or "").strip().lower()
    s = str(ssid or "").strip()
    p = str(psk or "").strip()

    simple = {
        "status": "cmd wifi status",
        "scan": "cmd wifi start-scan",
        "results": "cmd wifi list-scan-results",
        "disconnect": "cmd wifi disconnect-network",
        "hotspot_off": "cmd wifi stop-softap",
        "networks": "cmd wifi list-networks",
    }
    if act in simple:
        ok, out = _priv(simple[act], timeout=35)
        if not ok:
            return f"[!!] {act} 失败：{(out or '')[:220]}\n  提示：这条依赖特权通道，先跑 priv_status 确认通了没"
        return f"[ok] {act}：\n" + (out if out.strip() else "(无输出)")[:2500]

    if act == "connect":
        if not s:
            return "[错误] connect 需要 ssid"
        if p:
            cmd = f'cmd wifi connect-network "{s}" wpa2 "{p}"'
        else:
            cmd = f'cmd wifi connect-network "{s}" open'
        ok, out = _priv(cmd, timeout=40)
        if not ok:
            return f"[!!] 连接失败：{(out or '')[:220]}"
        return f"[ok] 已请求连接 {s}：{out.strip()[:160]}"

    if act == "hotspot_on":
        if not s or not p:
            return "[错误] hotspot_on 需要 ssid 和 psk（密码至少 8 位）"
        ok, out = _priv(f'cmd wifi start-softap "{s}" wpa2 "{p}"', timeout=45)
        if not ok:
            return (f"[!!] 开热点失败：{(out or '')[:220]}\n"
                    "  常见原因：厂商裁剪了 start-softap、或运营商/机型限制热点")
        return f"[ok] 热点已开：{s}\n  {out.strip()[:160]}"

    return ("[错误] action 只能取：status / scan / results / connect / disconnect / "
            "hotspot_on / hotspot_off / networks")
