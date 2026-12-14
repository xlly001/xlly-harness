"""手机连电脑：SSH / SCP 通道（2026-09-30）。

和 device_link 的区别（别混）：device_link 是**手机当主机去操作别的设备**；
本模块是**手机作为客户端去用电脑**——在电脑上跑命令、传文件。

实测地基：
    ssh / scp / sftp : 已装
    rsync / smbclient / sshfs : 没有
    paramiko / smbprotocol : 没有（Termux 里没这些 C 库，所以走 ssh/scp 命令）
    手机当前未连 WiFi（ip=0.0.0.0）-> 走 WiFi 前必须先在手机连上同一网络

为什么用 ssh/scp 命令而不是 paramiko：
    paramiko 是纯 python 但 Termux 上没装、装它要拉一堆依赖；
    系统 ssh 已经在，且支持密钥认证，够用。代价是密码认证需要 sshpass
    （本机没有），所以默认走**密钥认证**。

安全取舍（必须知道）：
    StrictHostKeyChecking=accept-new：首次连接自动信任主机密钥。
    对可信局域网方便，但在不可信网络上无法发现中间人。
"""
import os
import re
import shutil
import socket
import subprocess
import sys

from .registry import tool
from .netops import Budget
from ..quiet import note as _qnote

# [2026-10-02 跨平台] 同上
KEY_DIR = os.path.join(os.path.expanduser("~"), ".ssh")
DEFAULT_KEY = os.path.join(KEY_DIR, "id_ed25519")


def _ssh_bin():
    return shutil.which("ssh")


def _sshpass():
    return shutil.which("sshpass")


def _base_opts(port="22", key=None, timeout="20", password=None):
    """统一的 ssh 参数。用 list 传参，不经 shell，避免注入。"""
    k = key or DEFAULT_KEY
    opts = [
        "-o", "StrictHostKeyChecking=accept-new",
        "-o", f"ConnectTimeout={timeout}",
        "-o", "BatchMode=" + ("no" if password else "yes"),
        "-p", str(port),
    ]
    if os.path.exists(os.path.expanduser(k)):
        opts += ["-i", os.path.expanduser(k)]
    return opts


def _run(cmd, timeout=60, input_text=None):
    try:
        # [2026-10 修·无 stdin 崩溃] 不给 input 时必须显式 devnull，
        # 否则子进程继承父进程 stdin，在无有效 stdin 的环境里抛
        # OSError [WinError 6]，_run 一律返回失败（表现为"命令都跑不了"）。
        _kw = ({"stdin": subprocess.DEVNULL} if input_text is None
               else {"input": input_text})
        r = subprocess.run(cmd, capture_output=True, text=True,
                           timeout=timeout, **_kw)
    except subprocess.TimeoutExpired:
        return False, f"[超时] 超时（{timeout}s）：{' '.join(cmd[:2])}…"
    except Exception as e:
        _qnote(e, "pc_link:_run")
        return False, f"[错误] {type(e).__name__}: {e}"
    out = ((r.stdout or "") + (r.stderr or "")).strip()
    return r.returncode == 0, out


# ── 参数校验（ssh / scp 的 argv 拼装边界）────────────
# [2026-11-07] 为什么必须校验：这些值最终拼成 argv 的**单个元素**
# （`user@host`、端口、路径）。ssh/scp 对以 `-` 开头的 token 仍按选项解析，
# 所以 `user="-oProxyCommand=…"` 能在不开 shell 的情况下执行任意命令。
# 端口走 `-P`/`-p` 的取值位，非法值则直接把整条命令搅乱。

def _port_arg(port):
    """端口必须是 1-65535 的整数；非法抛 ValueError（调用方转成 [错误]）。"""
    raw = str(port).strip()
    if not raw.isdigit():
        raise ValueError("端口必须是整数：%r" % (port,))
    p = int(raw)
    if not 1 <= p <= 65535:
        raise ValueError("端口超出 1-65535：%d" % p)
    return str(p)


def _user_arg(user):
    """SSH 用户名：字母数字与 . _ -，且不以 - 开头（防选项注入）。"""
    u = str(user or "").strip()
    if not u:
        return ""
    if not re.fullmatch(r"[A-Za-z0-9._][A-Za-z0-9._-]*", u):
        raise ValueError("用户名含非法字符：%r（只允许字母数字与 . _ -，"
                         "且不能以 - 开头）" % (user,))
    return u


def _host_arg(host):
    """主机名/IP：不许空、不许以 - 开头、不许含空白与 @ /（防选项注入与拼接歧义）。"""
    h = str(host or "").strip()
    if not h:
        raise ValueError("host 不能为空")
    if h.startswith("-") or any(c in h for c in " \t\r\n@/"):
        raise ValueError("host 非法：%r" % (host,))
    return h


def _path_arg(path):
    """位置参数防误解析：以 - 开头的相对路径补 `./`，免得被 scp 当选项。"""
    p = str(path)
    if p.startswith("-") and not os.path.isabs(p):
        return os.path.join(os.curdir, p)
    return p


def _scp_opts(port, timeout="15", key=None):
    """scp 专用参数（端口是**大写 -P**，与 ssh 的小写 -p 不同）。

    [2026-11-07 修·P0] 原来复用 `_base_opts()` 再用列表推导删掉 `-p`：
    `[o for o in opts if o != "-p"]` 只删得掉 `-p` 这个 token 本身，
    **紧跟其后的端口值会留下**，于是 argv 变成
        scp -r … '22' -i … -P 22 <src> <dst>
    scp 把那个光秃秃的 `22` 当成第一个源文件，报
        `local_dst: No such file or directory`
    —— 上传/下载**必然失败**，且错误指向的路径与实际参数毫无关系。
    正确做法是另建一份 scp 参数表，而不是过滤 ssh 的参数表。
    """
    p = _port_arg(port)
    k = key or DEFAULT_KEY
    opts = ["-o", "StrictHostKeyChecking=accept-new",
            "-o", "ConnectTimeout=%s" % str(timeout),
            "-o", "BatchMode=yes",
            "-P", p]
    if os.path.exists(os.path.expanduser(k)):
        opts += ["-i", os.path.expanduser(k)]
    return opts


# ── 发现 ────────────────────────────────────────

def _local_ip():
    """取本机在局域网里的 IPv4（用 UDP socket 问路由，不发包）。

    注意：这只是"默认出口 IP"。手机走**移动数据**时它也会返回一个地址
    （运营商内网 10.x），但那不是局域网，扫它毫无意义。
    所以找电脑前必须先用 _wifi_ip() 确认在局域网上。
    """
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.settimeout(2)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except Exception as e:
        _qnote(e, "pc_link:local_ip")
        return None


def _ifconfig_ips():
    """取 (接口名, IPv4) 列表。跨平台。

    [2026-09-30 fix] Android/Termux 上不能靠 /sys/class/net 枚举网卡——
    实测该路径 **Permission denied**（Android SELinux），/proc/net/dev 与
    /proc/net/routes 同样不可读，`ip route` 也报 "Cannot bind netlink socket"。
    只有 ifconfig 能正常工作，它给出的接口名和地址是可靠的：
        实测 ccmni1=10.168.249.90（移动数据）, lo=127.0.0.1

    [2026-10-02 跨平台补] 原来只调 ifconfig —— Windows 没有这条命令，
    直接 FileNotFoundError 被吞掉，于是 pc_scan 在 Windows 上永远报
    「没连网」。现在 Windows 走系统自带的 ipconfig（输出是 GBK，要解码）。
    """
    out = []
    if os.name == "nt":
        try:
            from .win_common import decode as _dec
        except Exception:
            def _dec(b):
                return b.decode("gbk", "ignore") if isinstance(b, bytes) else str(b)
        try:
            # [2026-10 修·无 stdin 崩溃] 无有效 stdin（服务/后台/管道/工具调用）
            # 时 subprocess 继承父进程 stdin 会抛 OSError [WinError 6] 句柄无效，
            # 被下面 except 吞掉后表现为"Windows 上永远解析不到接口"。
            r = subprocess.run(["ipconfig"], capture_output=True, timeout=10,
                               stdin=subprocess.DEVNULL)
            cur = None
            skip = ("IPv6", "子网", "默认网关", "DNS", "Subnet", "Default Gateway")
            for ln in _dec(r.stdout or b"").splitlines():
                s = ln.strip()
                if not s:
                    continue
                # 适配器标题行：以冒号结尾，且不含地址/网关等字段名
                if s.endswith(":") and not any(k in s for k in skip):
                    cur = s.rstrip(":").strip()
                elif cur and ("IPv4" in s) and ":" in s:
                    ip = s.rsplit(":", 1)[-1].strip()
                    if ip and not ip.startswith("127."):
                        out.append((cur, ip))
                    cur = None
        except Exception as e:
            _qnote(e, "pc_link:ipconfig")
        return out
    try:
        r = subprocess.run(["ifconfig"], capture_output=True, text=True,
                           timeout=10, stdin=subprocess.DEVNULL)
        cur = None
        for ln in (r.stdout or "").splitlines():
            if ln and not ln[0].isspace():
                cur = ln.split(":")[0].strip().split()[0] if ln.split() else None
            elif cur:
                s = ln.strip()
                if s.startswith("inet "):
                    ip = s.split()[1]
                    out.append((cur, ip))
                    cur = None
    except Exception as e:
        _qnote(e, "pc_link:ifconfig")
    return out


def _wifi_ip():
    """只取无线网卡的 IPv4。没有就返回 (None, None)。

    [2026-10-02] 接口名匹配放宽：Windows 上无线网卡叫
    「无线局域网适配器 WLAN」这类中文名，只匹配 wlan/wifi 前缀会漏。
    """
    for name, ip in _ifconfig_ips():
        low = str(name).lower()
        if (low.startswith(("wlan", "wifi")) or "无线" in str(name)
                or "wi-fi" in low) and not ip.startswith("127."):
            return ip, name
    return None, None


def _port_open(host, port, timeout=0.4):
    try:
        with socket.create_connection((host, int(port)), timeout=timeout):
            return True
    except Exception:
        return False


def _probe_hosts(base, targets, ports, timeout=0.4, workers=64, deadline_s=25):
    """并发探测一批主机端口，带总时限。返回 ([(host, port)], gave_up, done, total)。

    [2026-09-30] 串行探测 254 主机 x 3 端口 x 1.5s 最坏要 19 分钟，
    会把 agent 卡死。改成线程池 + 总时限：最多 25 秒就返回，
    并且明确告知"可能没扫完"。

    [2026-11-07 统一口径] 预算改由 `Budget` 计（真实耗时），并把**已完成的
    探测数**一起返回：原来只说"可能没扫完"，不报 已扫/总数，模型无法判断
    结果可信到什么程度。线程池退出时仍会等正在跑的那几个（每个 ≤ timeout），
    这是本函数唯一允许的额外开销，已由 timeout 上界约束。
    """
    from concurrent.futures import ThreadPoolExecutor, as_completed

    hosts = [f"{base}.{i}" for i in targets]
    jobs = [(h, p) for h in hosts for p in ports]
    found = []
    done = 0
    b = Budget(deadline_s)
    with ThreadPoolExecutor(max_workers=workers) as ex:
        futs = {ex.submit(_port_open, h, p, timeout): (h, p) for h, p in jobs}
        for fut in as_completed(futs):
            h, p = futs[fut]
            done += 1
            try:
                if fut.result():
                    found.append((h, p))
            except Exception:
                # 单台探测失败不影响整轮扫描（主机不响应是常态）
                _qnote(sys.exc_info()[1], "pc_link:probe result")
            if b.expired():
                for f in futs:
                    f.cancel()
                return sorted(set(found)), True, done, len(jobs)
    return sorted(set(found)), False, done, len(jobs)


@tool("pc_scan",
      "扫局域网找电脑：探测各主机上 SSH(22)/SMB(445)/RDP(3389) 是否开放。"
      "**只在手机连着 WiFi 时有效**（走移动数据找不到家里的电脑）。",
      {"ports": {"type": "string"}, "limit": {"type": "string"}}, [])
def _pc_scan(ports="22,445,3389", limit="254"):
    wifi_ip, iface = _wifi_ip()
    if not wifi_ip:
        allips = _ifconfig_ips()
        summary = "、".join(f"{n}={ip}" for n, ip in allips) or "读不到接口"
        return ("[错误] 没找到无线网卡的 IP —— 手机没连 WiFi。\n"
                f"（当前接口：{summary}）\n"
                "去手机设置里连上和电脑同一个 WiFi，再重试。\n"
                "或改用 USB 网络共享（见 pc_alt_howto）。")

    # 必须是私有网段才值得扫
    octets = [int(x) for x in wifi_ip.split(".")]
    private = (octets[0] == 10
               or (octets[0] == 192 and octets[1] == 168)
               or (octets[0] == 172 and 16 <= octets[1] <= 31))
    if not private:
        return (f"[错误] 无线网卡 {iface} 的 IP 是 {wifi_ip}，不是私有网段，"
                f"扫它没有意义。\n请确认连的是家用/办公 WiFi。")

    try:
        lim = max(1, min(int(str(limit)), 254))
    except Exception:
        lim = 254
    plist = [int(p) for p in str(ports).split(",") if p.strip().isdigit()][:4] \
        or [22]
    base = ".".join(wifi_ip.split(".")[:3])

    found, gave_up, done, total = _probe_hosts(base, range(1, lim + 1), plist)
    found = [(h, p) for h, p in found if h != wifi_ip]
    head = (f"本机 {wifi_ip}（{iface}），扫 {base}.1-{lim} 端口 {plist}：")
    if gave_up:
        # [2026-11-07] 如实报「已扫多少个」，别只说「可能没扫完」
        head += (f"\n[截断] 已扫描 {done}/{total} 个探测点（总预算 25 秒用尽），"
                 f"结果不完整，可缩小 limit 重试")
    if not found:
        tail = ("没发现开放主机。\n"
                "可能：①电脑没开机/不在同一 WiFi "
                "②电脑没开 SSH 服务端（Windows 需单独安装）"
                "③防火墙拦了")
        if gave_up:
            tail += "\n（注意：扫描到时限就返回了，上面的数字只是已扫部分）"
        return head + "\n" + tail
    labels = {22: "SSH", 445: "SMB", 3389: "RDP", 5900: "VNC", 80: "HTTP"}
    lines = [head, f"发现 {len(found)} 个开放端口："]
    for h, p in found:
        lines.append(f"  - {h}:{p}  ({labels.get(p, '?')})")
    if gave_up:
        lines.append("（扫描到时限就返回了，可能还有没扫到的）")
    lines.append("\n用 pc_check <IP> 确认能否连，再 pc_exec 跑命令。")
    return "\n".join(lines)


@tool("pc_check",
      "检查能否连上电脑：TCP 可达性 + SSH 端口 + 本机密钥情况。"
      "连电脑前先跑它，比直接试 ssh 快。",
      {"host": {"type": "string"}, "port": {"type": "string"},
       "user": {"type": "string"}}, ["host"])
def _pc_check(host, port="22", user=""):
    h = str(host).strip()
    if not h:
        return "[错误] 需要 host（电脑 IP）"
    try:
        h = _host_arg(h)
        p = _port_arg(port)
        target = _target(h, user)
    except ValueError as e:
        return f"[错误] 参数不合法：{e}"
    if not _port_open(h, p, 2.5):
        return (f"[错误] {h}:{p} 不可达。\n"
                f"检查：①手机和电脑在同一 WiFi ②电脑 IP 是否正确 "
                f"③电脑是否开了 SSH 服务端（Windows 需另装 OpenSSH）"
                f"④电脑防火墙是否放行 {p}")
    lines = [f"{h}:{p} TCP 可达"]
    if shutil.which("ssh"):
        # 只做握手探测，不执行命令
        opts = _base_opts(port=p, timeout="8")
        ok, out = _run(["ssh"] + opts + ["-o", "PreferredAuthentications=none",
                                         target, "true"], timeout=15)
        banner = ""
        for ln in (out or "").splitlines():
            if "Permission denied" in ln:
                banner = "服务端可达，拒绝了无凭据连接（正常，说明 SSH 在跑）"
                break
            if "Connection refused" in ln:
                banner = "端口开着但没有 SSH 服务"
                break
            if "Host key verification failed" in ln:
                banner = "主机密钥校验失败"
                break
        lines.append(f"  SSH: {banner or (out or '')[:160]}")
    if os.path.exists(DEFAULT_KEY):
        lines.append(f"  本机密钥: {DEFAULT_KEY} 已存在")
    else:
        lines.append("  本机密钥: 无 —— 先跑 pc_keygen 生成，"
                     "再把公钥放到电脑上")
    if os.path.exists(DEFAULT_KEY + ".pub"):
        try:
            with open(DEFAULT_KEY + ".pub", encoding="utf-8") as f:
                lines.append(f"  公钥内容: {f.read().strip()[:120]}")
        except OSError as e:
            _qnote(e, "pc_link:read pub")
    return "\n".join(lines)


# ── 密钥 ────────────────────────────────────────

@tool("pc_keygen",
      "生成 SSH 密钥对（默认 ed25519），用于免密登录电脑。"
      "生成后把公钥内容加到电脑的 authorized_keys。",
      {"comment": {"type": "string"}}, [])
def _pc_keygen(comment="xlly-harness"):
    if not shutil.which("ssh-keygen"):
        return "[错误] 缺少 ssh-keygen（pkg install openssh）"
    os.makedirs(KEY_DIR, exist_ok=True)
    try:
        os.chmod(KEY_DIR, 0o700)
    except OSError as e:
        _qnote(e, "pc_link:chmod ssh dir")
    if os.path.exists(DEFAULT_KEY):
        pub = ""
        if os.path.exists(DEFAULT_KEY + ".pub"):
            with open(DEFAULT_KEY + ".pub", encoding="utf-8") as f:
                pub = f.read().strip()
        return (f"密钥已存在，未覆盖：{DEFAULT_KEY}\n公钥：\n{pub}")
    ok, out = _run(["ssh-keygen", "-t", "ed25519", "-f", DEFAULT_KEY,
                    "-N", "", "-C", str(comment)], timeout=60)
    if not ok:
        return f"[错误] 生成失败：{out[:300]}"
    pub = ""
    try:
        with open(DEFAULT_KEY + ".pub", encoding="utf-8") as f:
            pub = f.read().strip()
    except OSError as e:
        _qnote(e, "pc_link:keygen read pub")
    return (f"已生成 {DEFAULT_KEY}\n\n公钥（加到电脑的 authorized_keys）：\n{pub}")


# ── 执行 / 传文件 ───────────────────────────────

def _target(host, user):
    """拼 ssh/scp 的目标串；host/user 非法时抛 ValueError（防选项注入）。"""
    h = _host_arg(host)
    u = _user_arg(user)
    return f"{u}@{h}" if u else h


@tool("pc_exec",
      "在电脑上执行命令（走 SSH）。需要先配好密钥：pc_keygen 生成，"
      "把公钥加到电脑的 authorized_keys。",
      {"host": {"type": "string"}, "command": {"type": "string"},
       "user": {"type": "string"}, "port": {"type": "string"},
       "timeout": {"type": "string"}}, ["host", "command"])
def _pc_exec(host, command, user="", port="22", timeout="60"):
    if not _ssh_bin():
        return "[错误] 缺少 ssh（pkg install openssh）"
    cmd = str(command)
    if not cmd.strip():
        return "[错误] 需要 command"
    try:
        t = max(5, min(int(str(timeout)), 600))
    except Exception:
        t = 60
    try:
        target = _target(host, user)
        opts = _base_opts(port=_port_arg(port), timeout="15")
    except ValueError as e:
        return f"[错误] 参数不合法：{e}"
    ok, out = _run(["ssh"] + opts + [target, cmd], timeout=t)
    if not ok:
        if "Permission denied" in out:
            return (f"[错误] 认证被拒。\n"
                    f"电脑上还没信任本机公钥：先跑 pc_keygen，"
                    f"再把输出的公钥追加到电脑的\n"
                    f"  Linux/macOS: ~/.ssh/authorized_keys\n"
                    f"  Windows:     %USERPROFILE%\\.ssh\\authorized_keys\n"
                    f"详细：{out[:200]}")
        if "Connection refused" in out or "timed out" in out.lower():
            return (f"[错误] 连不上 {host}:{port}。\n"
                    f"先跑 pc_check 确认可达；电脑需要开启 SSH 服务端。\n"
                    f"{out[:200]}")
        return out
    return out or "(命令无输出)"


@tool("pc_upload",
      "把本机文件/目录上传到电脑（走 scp）。",
      {"host": {"type": "string"}, "local": {"type": "string"},
       "remote": {"type": "string"}, "user": {"type": "string"},
       "port": {"type": "string"}}, ["host", "local", "remote"])
def _pc_upload(host, local, remote, user="", port="22"):
    if not shutil.which("scp"):
        return "[错误] 缺少 scp（pkg install openssh）"
    lp = os.path.expanduser(str(local).strip())
    if not lp:
        return "[错误] 需要 local（本机路径）"
    if not os.path.exists(lp):
        return f"[错误] 本机路径不存在：{lp}"
    rp = str(remote).strip()
    if not rp:
        return "[错误] 需要 remote（电脑上的目标路径，如 /tmp/ 或 C:/Users/me/）"
    try:
        target = _target(host, user)
        opts = _scp_opts(port, timeout="15")
    except ValueError as e:
        return f"[错误] 参数不合法：{e}"
    ok, out = _run(["scp", "-r"] + opts +
                   [_path_arg(lp), f"{target}:{rp}"], timeout=300)
    if not ok:
        return out
    return f"已上传 {lp} -> {target}:{rp}\n{(out or '')[-200:]}"


@tool("pc_download",
      "从电脑下载文件/目录到本机（走 scp）。",
      {"host": {"type": "string"}, "remote": {"type": "string"},
       "local": {"type": "string"}, "user": {"type": "string"},
       "port": {"type": "string"}}, ["host", "remote"])
def _pc_download(host, remote, local=".", user="", port="22"):
    if not shutil.which("scp"):
        return "[错误] 缺少 scp（pkg install openssh）"
    rp = str(remote).strip()
    if not rp:
        return "[错误] 需要 remote（电脑上的文件路径）"
    lp = os.path.abspath(os.path.expanduser(str(local).strip() or "."))
    try:
        target = _target(host, user)
        opts = _scp_opts(port, timeout="15")
    except ValueError as e:
        return f"[错误] 参数不合法：{e}"
    ok, out = _run(["scp", "-r"] + opts +
                   [f"{target}:{rp}", _path_arg(lp)], timeout=300)
    if not ok:
        return out
    return f"已下载 {target}:{rp} -> {lp}\n{(out or '')[-200:]}"


@tool("pc_bare_howto",
      "电脑上一个软件都没装、只有 USB 线时能做什么、不能做什么。"
      "问「裸电脑能不能连」时看这个。",
      {}, [])
def _pc_bare_howto():
    ifs = _ifconfig_ips()
    summary = "、".join(f"{n}={ip}" for n, ip in ifs) or "读不到"
    return "\n".join([
        "裸电脑（零软件）+ 仅 USB 线，能做什么",
        "",
        f"当前手机接口：{summary}",
        "",
        "── 先理解一点：USB 是**非对称**的 ──",
        "   插上 USB 线时，**电脑是主机（host），手机是设备（device）**。",
        "   USB 协议规定由主机发起通信，设备不能主动去读主机。",
        "   所以「手机主动去读裸电脑的文件」在原理上就不成立——",
        "   除非电脑上有程序在跑并等着被连。裸电脑没有这种程序。",
        "",
        "【做不到】手机自主读取裸电脑的文件",
        "   原因：裸电脑没有任何服务在监听（无 SMB、无 SSH、无 HTTP）。",
        "   这不是实现难度问题，是 USB 拓扑 + 服务模型的硬限制。",
        "",
        "【做得到 A】电脑用资源管理器看手机（零安装）",
        "   手机已处于 MTP 模式（sys.usb.config = mtp,adb）。",
        "   Windows 插上就认，资源管理器里出现手机，能双向拖文件。",
        "   限制：需要人去拖，agent 不能自主操作；且这是电脑读手机。",
        "",
        "【做得到 B】用电脑浏览器操作手机上的 agent（零安装）",
        "   电脑自带浏览器，这就够了。步骤：",
        "     1. 手机开「USB 网络共享」（设置里，或下拉快捷开关）",
        "        -> 电脑会多出一个网卡，手机通常是 192.168.42.129",
        "     2. 手机侧把服务绑到所有网卡：",
        "        xlly 服务加 --host 0.0.0.0 重启（默认只绑 127.0.0.1）",
        "     3. 电脑浏览器打开 http://192.168.42.129:8765/",
        "   这样你在电脑上就有完整的 agent 界面，还能用网页上传文件到手机。",
        "",
        "   ⚠️ 安全前提：暴露到网络前**必须设 token**",
        "      config.toml 里 [server] token = \"随机串\"",
        "      否则同网段任何人都能控制这台手机（短信/相机/文件）。",
        "      代码里写得很清楚：「未配置 token 恒为 True（向后兼容）」，",
        "      也就是不设 token = 完全不鉴权。",
        "",
        "【做得到 C】反向：让电脑当 adb 主机（手机侧已有 adb 客户端）",
        "   电脑上放一个 adb 可执行文件（绿色版，不用安装），",
        "   就能在电脑上跑 adb 命令操作手机；配合 adb reverse",
        "   还能把电脑上的服务映射到手机的 127.0.0.1。",
        "   见 pc_alt_howto 最后一节。",
        "",
        "【结论】",
        "   * 手机 → 裸电脑（自主拉文件）：**不行**，物理与协议限制",
        "   * 裸电脑 → 手机（看文件/用 agent）：**行**，零安装",
        "   要双向自动同步，电脑侧至少得开一个服务（Windows 自带文件共享即可）。",
    ])


@tool("pc_howto",
      "手机连电脑怎么做、各系统要先装什么。第一次连之前看这个。",
      {}, [])
def _pc_howto():
    ip = _local_ip()
    return "\n".join([
        "手机连电脑（SSH/SCP 通道）",
        "",
        f"手机当前局域网 IP：{ip or '取不到（没连 WiFi）'}",
        "",
        "一、电脑侧要先开 SSH 服务端",
        "   Windows 10/11（管理员 PowerShell）：",
        "     Add-WindowsCapability -Online -Name OpenSSH.Server~~~~0.0.1.0",
        "     Start-Service sshd; Set-Service sshd -StartupType Automatic",
        "     New-NetFirewallRule -Name sshd -DisplayName 'OpenSSH' "
        "-Enabled True -Direction Inbound -Protocol TCP -Action Allow "
        "-LocalPort 22",
        "   Linux:  sudo apt install openssh-server   （多数发行版已内置）",
        "   macOS:  系统设置 -> 通用 -> 共享 -> 打开「远程登录」",
        "",
        "二、手机侧",
        "   1. 连上和电脑同一个 WiFi（现在没连）",
        "   2. pc_keygen            生成密钥",
        "   3. 把打印出的公钥加到电脑：",
        "      Linux/macOS: ~/.ssh/authorized_keys",
        "      Windows:     %USERPROFILE%\\.ssh\\authorized_keys",
        "      （这一行要你自己粘贴，agent 无法访问电脑文件系统）",
        "   4. pc_check <电脑IP>     确认能连",
        "   5. pc_exec <电脑IP> \"dir\"  跑命令",
        "",
        "三、传文件",
        "   pc_upload   本机 -> 电脑",
        "   pc_download 电脑 -> 本机",
        "",
        "四、走 USB 的替代方案（不依赖 WiFi）",
        "   手机开「USB 网络共享」后，电脑会看到一个新的网卡，",
        "   此时手机 IP 通常是 192.168.42.129，电脑是 192.168.42.x，",
        "   之后 SSH/SCP 一样可用（仍需电脑开 SSH 服务端）。",
        "   或者反向：电脑当 adb 主机，用现有的 adb_* 工具操作手机。",
    ])

