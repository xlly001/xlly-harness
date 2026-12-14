"""Generate pc_bootstrap.py with the verified PowerShell helper embedded.

Two safety rules here:
  1. Embed programmatically so the shipped helper is byte-identical to the one
     tested on real Windows (verified by hashing the round-trip below).
  2. Use UNIQUE placeholders (@@NAME@@) instead of brace-doubling. The helper
     contains adjacent '}}' from nested PowerShell blocks, so any
     '{{' -> '{' style un-escaping would silently corrupt it.
"""
import hashlib
import re

PS = r"D:\Downloads\xlly-diag\xlly_pc_helper.ps1"
OUT = r"D:\Downloads\xlly-diag\src\xlly-harness\xlly_harness\tools\pc_bootstrap.py"

ps_src = open(PS, encoding="utf-8").read()
assert "'''" not in ps_src, "helper contains triple single quote; change quoting"
h = hashlib.sha256(ps_src.encode("utf-8")).hexdigest()

TEMPLATE = '''"""USB bootstrap: hand the PC a working helper, then chain to it (2026-09-30).

The problem this solves
-----------------------
A bare Windows PC has no SSH, no file sharing, nothing listening. But it DOES
have PowerShell. So the phone serves a PowerShell helper; the user runs it on
the PC with one paste; now the PC is listening and the phone can drive it.

Why this works over USB with no WiFi
------------------------------------
1. Phone turns on USB tethering -> the PC gets a network interface driven by
   RNDIS, whose driver already ships with Windows. Nothing to install.
2. The two ends have IPs (phone is usually 192.168.42.129).
3. Phone serves the helper over HTTP; the PC pulls it with a browser or iwr.
4. The PC runs the helper -> it listens on a port.
5. Phone calls the helper -> command execution and file transfer.

Honest limits
-------------
* Requires the user to paste ONE command on the PC (or double-click a .bat).
  The phone cannot execute anything on the PC before a listener exists; that
  is the USB host/device asymmetry, not an implementation gap.
* Once running, the helper executes arbitrary code on the PC. It is
  token-gated and every request without the token is refused, but treat the
  token as a password.

Verified on real Windows (PowerShell 5.1 / Windows 11):
    /ping    auth gating: bare probe leaks nothing; authed returns details
    /exec    nested quotes OK; non-ASCII OK (UTF-8 BOM temp file)
    /ls      directory listing
    /get     100KB binary round-trip byte-identical
    /put     upload including non-ASCII
    401      refused without token

Helper SHA256 (exact bytes served to the PC): @@HASH@@
"""
import hashlib
import json
import os
import secrets
import socket
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request

from .registry import tool
from ..quiet import note as _qnote

SHARE_DIR = "/data/data/com.termux/files/home/.xlly_share"
CRED_FILE = "/data/data/com.termux/files/home/.xlly_harness/pcrun.json"
PIDFILE = "/data/data/com.termux/files/home/.xlly_harness/pcrun_serve.pid"
HELPER_NAME = "xlly_pc_helper.ps1"
BAT_NAME = "run_on_pc.bat"
DEFAULT_PC_PORT = 8787
DEFAULT_SERVE_PORT = 8080

HELPER_PS = r\'\'\'@@PSBODY@@\'\'\'


def _helper_sha():
    return hashlib.sha256(HELPER_PS.encode("utf-8")).hexdigest()


def _load_state():
    try:
        with open(CRED_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception as e:
        _qnote(e, "pc_bootstrap:load state")
        return {}


def _save_state(d):
    os.makedirs(os.path.dirname(CRED_FILE), exist_ok=True)
    try:
        with open(CRED_FILE, "w", encoding="utf-8") as f:
            json.dump(d, f, ensure_ascii=False, indent=1)
        os.chmod(CRED_FILE, 0o600)
        return True
    except Exception as e:
        _qnote(e, "pc_bootstrap:save state")
        return False


def _lan_ip():
    """Best guess at an IP the PC can reach (tethering or WiFi)."""
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.settimeout(2)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
        if ip and not ip.startswith("127."):
            return ip
    except Exception as e:
        _qnote(e, "pc_bootstrap:lan_ip")
    try:
        out = subprocess.run(["ifconfig"], capture_output=True, text=True,
                             timeout=10).stdout
        cur = None
        for ln in out.splitlines():
            if ln and not ln[0].isspace():
                cur = ln.split(":")[0].split()[0]
            elif cur and ln.strip().startswith("inet "):
                ip = ln.split()[1]
                if not ip.startswith("127."):
                    return ip
                cur = None
    except Exception as e:
        _qnote(e, "pc_bootstrap:ifconfig")
    return None


def _http(url, data=None, timeout=30):
    req = urllib.request.Request(url, data=data,
                                 method="POST" if data is not None else "GET")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        body = b""
        try:
            body = e.read()
        except Exception:
            pass
        return e.code, body
    except Exception as e:
        _qnote(e, "pc_bootstrap:http")
        return None, str(e).encode()


def _api(host, port, path, token, data=None, timeout=30, raw=False):
    """Call the PC helper. Returns (ok, payload_or_message)."""
    base = f"http://{host}:{port}{path}"
    sep = "&" if "?" in path else "?"
    url = base + sep + "token=" + urllib.parse.quote(str(token))
    st, body = _http(url, data=data, timeout=timeout)
    if st is None:
        return False, ("[错误] 连不上 " + str(host) + ":" + str(port) + "\\n"
                       "检查：①电脑上 helper 是否还在跑 ②手机和电脑是否同一网段"
                       "（USB 网络共享会给出 192.168.42.x）\\n"
                       "底层：" + body.decode("utf-8", "replace")[:160])
    if st == 401:
        return False, ("[错误] token 不匹配。用 pcrun_prepare 重新生成，"
                       "并确认电脑上跑的是同一份 helper 和同一个 token。")
    if raw:
        return (st == 200), body
    try:
        j = json.loads(body.decode("utf-8", "replace"))
    except Exception:
        return st == 200, body.decode("utf-8", "replace")[:400]
    if not j.get("ok"):
        return False, "[错误] " + str(j.get("error") or j.get("out") or "未知错误")
    return True, j


@tool("pcrun_prepare",
      "生成要送到电脑上运行的 helper（PowerShell 脚本 + 双击启动的 .bat），"
      "并生成随机 token。电脑零安装、不用 SSH。之后用 pcrun_serve 提供下载。",
      {"pc_port": {"type": "string"}, "token": {"type": "string"}}, [])
def _prepare(pc_port="8787", token=""):
    try:
        pport = max(1, min(int(str(pc_port)), 65535))
    except Exception:
        pport = DEFAULT_PC_PORT
    state = _load_state()
    tok = str(token).strip() or state.get("token") or secrets.token_urlsafe(24)
    try:
        os.makedirs(SHARE_DIR, exist_ok=True)
    except OSError as e:
        return "[错误] 建目录失败：" + str(e)

    helper_path = os.path.join(SHARE_DIR, HELPER_NAME)
    with open(helper_path, "w", encoding="utf-8", newline="") as f:
        f.write(HELPER_PS)

    ip = _lan_ip() or "<手机IP>"
    bat_lines = [
        "@echo off",
        "chcp 65001 >nul 2>&1",
        "setlocal",
        "echo.",
        "echo   xlly PC helper - starting...",
        "echo   phone will connect to this PC on port " + str(pport),
        "echo.",
        'powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0'
        + HELPER_NAME + '" -Port ' + str(pport) + " -Token " + tok,
        "echo.",
        "echo   helper stopped.",
        "pause",
        "",
    ]
    bat_path = os.path.join(SHARE_DIR, BAT_NAME)
    with open(bat_path, "wb") as f:
        f.write("\\r\\n".join(bat_lines).encode("utf-8-sig"))

    state.update({"token": tok, "pc_port": pport, "phone_ip": ip,
                  "helper_sha": _helper_sha()})
    _save_state(state)

    return "\\n".join([
        "已生成待送到电脑的文件：",
        "  " + helper_path,
        "  " + bat_path,
        "",
        "token（电脑和手机必须一致）：" + tok,
        "电脑侧监听端口：" + str(pport),
        "手机 IP：" + ip,
        "helper 指纹：" + _helper_sha()[:16],
        "",
        "下一步：pcrun_serve 把文件用 HTTP 发出去，",
        "然后按 pcrun_howto 在电脑上执行「一步法」。",
    ])


@tool("pcrun_serve",
      "在手机上起 HTTP 服务，把 pcrun_prepare 生成的文件发给电脑下载。"
      "绑 0.0.0.0，电脑用浏览器或 iwr 取。",
      {"port": {"type": "string"}}, [])
def _serve(port="8080"):
    try:
        p = max(1, min(int(str(port)), 65535))
    except Exception:
        p = DEFAULT_SERVE_PORT
    if not os.path.exists(os.path.join(SHARE_DIR, HELPER_NAME)):
        return "[错误] 还没生成文件。先跑 pcrun_prepare。"
    state = _load_state()
    state["serve_port"] = p
    _save_state(state)

    try:
        if os.path.exists(PIDFILE):
            old = open(PIDFILE).read().strip()
            if old.isdigit():
                os.kill(int(old), 15)
    except Exception as e:
        _qnote(e, "pc_bootstrap:stop old serve")
    try:
        logdir = "/data/data/com.termux/files/home/.xlly_harness/logs"
        os.makedirs(logdir, exist_ok=True)
        logf = open(os.path.join(logdir, "pcserve.log"), "ab")
        # [fix] 必须完全脱离会话：否则 ①adb shell 会一直挂着不返回
        #（子进程仍握着会话）②父进程退出可能带走子进程。
        # start_new_session 让子进程独立成会话首领，stdin 接 /dev/null。
        proc = subprocess.Popen(
            [sys.executable, "-m", "http.server", str(p),
             "--bind", "0.0.0.0", "--directory", SHARE_DIR],
            stdin=subprocess.DEVNULL, stdout=logf, stderr=logf,
            cwd=SHARE_DIR, start_new_session=True, close_fds=True)
        with open(PIDFILE, "w") as f:
            f.write(str(proc.pid))
    except Exception as e:
        return "[错误] 启动服务失败：" + type(e).__name__ + ": " + str(e)

    ip = _lan_ip() or "<手机IP>"
    return "\\n".join([
        "HTTP 分发服务已启动（pid " + str(proc.pid) + "）：",
        "  http://" + ip + ":" + str(p) + "/",
        "",
        "电脑上：浏览器打开上面地址下载 " + BAT_NAME + " 双击，",
        "或者用 pcrun_howto 里的「一步法」直接粘贴。",
    ])


@tool("pcrun_stop_serve",
      "停掉手机上的 HTTP 分发服务。", {}, [])
def _stop_serve():
    if not os.path.exists(PIDFILE):
        return "没有正在运行的分发服务"
    try:
        pid = int(open(PIDFILE).read().strip())
        os.kill(pid, 15)
        os.remove(PIDFILE)
        return "已停止（pid " + str(pid) + "）"
    except Exception as e:
        return "[错误] 停止失败：" + type(e).__name__ + ": " + str(e)


def _creds(port="", token=""):
    st = _load_state()
    return (str(port).strip() or str(st.get("pc_port") or DEFAULT_PC_PORT),
            str(token).strip() or str(st.get("token") or ""))


@tool("pcrun_ping",
      "检查电脑上的 helper 是否在跑。连电脑的第一步就用它。",
      {"host": {"type": "string"}, "port": {"type": "string"},
       "token": {"type": "string"}}, ["host"])
def _ping(host, port="", token=""):
    h = str(host).strip()
    if not h:
        return "[错误] 需要 host（电脑 IP）"
    p, tok = _creds(port, token)
    ok, out = _api(h, p, "/ping", tok, timeout=10)
    if not ok:
        return out
    if not out.get("auth"):
        return ("[提示] " + h + ":" + p + " 上有服务，但 token 不匹配。\\n"
                "用 pcrun_prepare 重新生成的 token 重跑电脑上的 helper。")
    return "\\n".join([
        "电脑在线：" + h + ":" + p,
        "  主机名：" + str(out.get("host")),
        "  用户  ：" + str(out.get("user")),
        "  OS    ：" + str(out.get("os")),
        "  PowerShell：" + str(out.get("ps")),
        "  工作目录：" + str(out.get("cwd")),
    ])


@tool("pcrun_exec",
      "在电脑上执行 PowerShell 命令。这是「串联」的核心——手机直接驱动电脑。"
      "需要电脑上已跑着 pcrun_prepare 生成的 helper。",
      {"host": {"type": "string"}, "command": {"type": "string"},
       "port": {"type": "string"}, "token": {"type": "string"}},
      ["host", "command"])
def _exec(host, command, port="", token=""):
    h = str(host).strip()
    cmd = str(command)
    if not cmd.strip():
        return "[错误] 需要 command"
    p, tok = _creds(port, token)
    ok, out = _api(h, p, "/exec", tok, data=cmd.encode("utf-8"), timeout=120)
    if not ok:
        return out
    text = (out.get("out") or "").strip()
    # [fix] helper 曾经把 code 序列化成字符串 "0"，导致 "0" == 0 为 False，
    # 成功被误报成"非零退出"。这里强制转 int，同时也容忍字符串/None。
    code = out.get("code")
    try:
        code = int(code)
    except (TypeError, ValueError):
        code = 0 if code is None else -1
    if code == 0:
        return "[电脑 exit=0]\\n" + (text or "(无输出)")
    return ("[电脑 exit=" + str(code) + "]（非零退出，可能命令报错）\\n"
            + (text or "(无输出)"))


@tool("pcrun_ls",
      "列电脑上的目录。",
      {"host": {"type": "string"}, "path": {"type": "string"},
       "port": {"type": "string"}, "token": {"type": "string"}}, ["host"])
def _ls(host, path=".", port="", token=""):
    h = str(host).strip()
    p, tok = _creds(port, token)
    q = urllib.parse.quote(str(path or "."))
    ok, out = _api(h, p, "/ls?path=" + q, tok, timeout=30)
    if not ok:
        return out
    items = out.get("items") or []
    if not items:
        return str(out.get("path")) + " 是空的"
    dirs = [i for i in items if i.get("dir")]
    files = [i for i in items if not i.get("dir")]
    lines = [str(out.get("path")) + "：" + str(len(dirs)) + " 目录 / "
             + str(len(files)) + " 文件"]
    for i in sorted(dirs, key=lambda x: x.get("name", ""))[:60]:
        lines.append("  [D] " + str(i.get("name")))
    for i in sorted(files, key=lambda x: x.get("name", ""))[:80]:
        lines.append("      " + str(i.get("name")) + "  ("
                     + str(i.get("size")) + "B)")
    if len(items) > 140:
        lines.append("  …共 " + str(len(items)) + " 项")
    return "\\n".join(lines)


@tool("pcrun_get",
      "从电脑下载文件到手机。",
      {"host": {"type": "string"}, "remote": {"type": "string"},
       "local": {"type": "string"}, "port": {"type": "string"},
       "token": {"type": "string"}}, ["host", "remote"])
def _get(host, remote, local=".", port="", token=""):
    h = str(host).strip()
    p, tok = _creds(port, token)
    lp = os.path.abspath(os.path.expanduser(str(local or ".")))
    if os.path.isdir(lp):
        lp = os.path.join(lp, os.path.basename(str(remote).rstrip("\\\\/")))
    q = urllib.parse.quote(str(remote))
    ok, body = _api(h, p, "/get?path=" + q, tok, timeout=300, raw=True)
    if not ok:
        return (body.decode("utf-8", "replace")[:300]
                if isinstance(body, bytes) else str(body)[:300])
    try:
        os.makedirs(os.path.dirname(lp) or ".", exist_ok=True)
        with open(lp, "wb") as f:
            f.write(body)
    except OSError as e:
        return "[错误] 写本地文件失败：" + str(e)
    return "已下载 " + h + ":" + str(remote) + " -> " + lp + "（" + str(len(body)) + " 字节）"


@tool("pcrun_put",
      "把手机上的文件上传到电脑。",
      {"host": {"type": "string"}, "local": {"type": "string"},
       "remote": {"type": "string"}, "port": {"type": "string"},
       "token": {"type": "string"}}, ["host", "local", "remote"])
def _put(host, local, remote, port="", token=""):
    h = str(host).strip()
    p, tok = _creds(port, token)
    lp = os.path.abspath(os.path.expanduser(str(local).strip()))
    if not os.path.exists(lp):
        return "[错误] 本机文件不存在：" + lp
    try:
        with open(lp, "rb") as f:
            data = f.read()
    except OSError as e:
        return "[错误] 读本地文件失败：" + str(e)
    q = urllib.parse.quote(str(remote))
    ok, out = _api(h, p, "/put?path=" + q, tok, data=data, timeout=300)
    if not ok:
        return out
    return ("已上传 " + lp + " -> " + h + ":" + str(remote) + "（"
            + str(out.get("size", len(data))) + " 字节）")


@tool("pcrun_howto",
      "USB 引导电脑的完整步骤：怎么把 helper 送到裸电脑并跑起来。",
      {}, [])
def _howto():
    st = _load_state()
    ip = st.get("phone_ip") or _lan_ip() or "<手机IP>"
    pport = st.get("pc_port") or DEFAULT_PC_PORT
    sport = st.get("serve_port") or DEFAULT_SERVE_PORT
    tok = st.get("token") or "<先跑 pcrun_prepare 生成>"
    return "\\n".join([
        "用 USB 把 helper 送到电脑并串联起来",
        "",
        "为什么需要这一步：",
        "  裸电脑上没有任何服务在监听，手机没法主动连它。",
        "  但每台 Windows 都自带 PowerShell，所以先让电脑跑起 helper，",
        "  之后手机就能驱动电脑。这是引导（bootstrap），只做一次。",
        "",
        "── 手机侧（agent 做）──",
        "  1. pcrun_prepare                生成 helper + 随机 token",
        "  2. pcrun_serve                  用 HTTP 把文件发出去",
        "",
        "── 建立 USB 网络（手机开一次）──",
        "  手机：设置 -> 网络 -> USB 网络共享（或下拉快捷开关）",
        "  -> 电脑会多出一个网卡；手机 IP 通常是 192.168.42.129",
        "  -> 用 Windows 自带 RNDIS 驱动，**不用装任何东西**",
        "",
        "── 电脑侧（人做一次，二选一）──",
        "  方法 A：浏览器打开 http://" + ip + ":" + str(sport) + "/",
        "          下载 " + BAT_NAME + " -> 双击运行（弹窗点是）",
        "",
        "  方法 B（更快，一步粘贴）：电脑上开 PowerShell，粘这一条：",
        "",
        "    iwr http://" + ip + ":" + str(sport) + "/" + HELPER_NAME
        + " -UseBasicParsing -OutFile $env:TEMP\\\\xlly.ps1;"
        + " powershell -NoProfile -ExecutionPolicy Bypass -File"
        + " $env:TEMP\\\\xlly.ps1 -Port " + str(pport) + " -Token " + str(tok),
        "",
        "  跑起来后会打印它自己的 IP（可能有多个，选和手机同网段的）。",
        "",
        "── 手机侧（agent 做）──",
        "  3. pcrun_ping host=<电脑IP>                 确认连通",
        "  4. pcrun_exec host=<电脑IP> command=\\\"dir\\\"    在电脑上执行命令",
        "  5. pcrun_get / pcrun_put                   双向传文件",
        "",
        "── 安全提醒 ──",
        "  带 token 的 helper 能在电脑上执行任意代码，token 等于密码。",
        "  不用时在电脑上按 Ctrl+C 关掉。无 token 的请求一律 401（已实测）。",
    ])
'''

body = TEMPLATE.replace("@@HASH@@", h).replace("@@PSBODY@@", ps_src)

# Round-trip check: the embedded helper must be byte-identical to the tested one.
m = re.search(r"HELPER_PS = r'''(.*?)'''", body, re.S)
assert m, "could not locate embedded helper"
embedded = m.group(1)
assert embedded == ps_src, (
    "embedded helper differs from the tested file! "
    f"embedded={len(embedded)}B tested={len(ps_src)}B")
assert hashlib.sha256(embedded.encode("utf-8")).hexdigest() == h

open(OUT, "w", encoding="utf-8", newline="\n").write(body)
print("wrote", OUT)
print("helper sha256 :", h)
print("helper bytes  :", len(ps_src))
print("module bytes  :", len(body))
print("round-trip    : OK (embedded == tested, byte-identical)")
