"""连电脑的替代通道：SMB 共享 + HTTP（2026-09-30）。

为什么要这个（回答"电脑非要 SSH 吗"）：
    Windows **默认有文件共享（SMB），默认没有 SSH 服务端**。
    让普通用户装 OpenSSH 服务端比"右键共享一个文件夹"难得多。
    所以对 Windows 来说 SMB 才是更自然的路，而且**电脑侧零安装**。

三条通道对比（都实测过可行性）：
    SMB   : 电脑零安装（用系统共享）；手机装 pysmb（已装）
    HTTP  : 两边都零安装客户端；电脑跑 `python -m http.server` 即可
    SSH   : 两端都要配（见 pc_link），但只有它能**在电脑上跑命令**

诚实的边界：
    SMB/HTTP 只能**读写文件**，不能在电脑上执行命令。
    要在电脑上跑命令，SSH 或 WinRM 是必需的——这是协议决定的，不是实现偷懒。
"""
import json
import os
import socket
import sys

from .registry import tool
from ..quiet import note as _qnote

try:
    from .. import config as _cfg
    _DATA_ROOT = _cfg.ROOT_DIR
except Exception:
    _DATA_ROOT = os.path.expanduser("~/.xlly_harness")
CRED_FILE = os.path.join(_DATA_ROOT, "smb_creds.json")


def _load_creds():
    try:
        with open(CRED_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception as e:
        _qnote(e, "pc_smb:load creds")
        return {}


def _save_creds(d):
    os.makedirs(os.path.dirname(CRED_FILE), exist_ok=True)
    try:
        # [2026-10-18 修·非原子写] 凭据文件写一半 = 密码全丢；且**不能**用备份
        # （.bak 就是另一份明文密码）。save_json 的 tmp 是 mkstemp（0600），replace 后仍 600。
        from ..utils.io import save_json
        _ok, _why = save_json(CRED_FILE, d, backup=False)
        if not _ok:
            raise RuntimeError("写凭据失败：%s" % _why)
        os.chmod(CRED_FILE, 0o600)      # 里面有密码，只能自己读
    except Exception as e:
        _qnote(e, "pc_smb:save creds")
        return False
    return True


def _creds_for(host, user="", password=""):
    """取凭据：显式给的优先，否则查已保存的。"""
    if user and password:
        return user, password
    saved = _load_creds().get(str(host).strip()) or {}
    return (user or saved.get("user", ""),
            password or saved.get("password", ""))


def _smb_conn(host, user, password, timeout=12):
    """建立 SMB 连接。返回 (conn, err)。"""
    try:
        from smb.SMBConnection import SMBConnection
    except ImportError:
        return None, ("[错误] 缺少 pysmb。装它：\n"
                      "  pip install pysmb\n"
                      "（纯 Python，无原生依赖，已在本机验证可装）")
    h = str(host).strip()
    if not h:
        return None, "[错误] 需要 host（电脑 IP）"
    # NetBIOS 名不能太长，且要唯一
    client_name = "xlly-harness"
    server_name = "SERVER"
    try:
        conn = SMBConnection(user or "", password or "",
                             client_name, server_name,
                             use_ntlm_v2=True, is_direct_tcp=True)
        ok = conn.connect(h, 445, timeout=timeout)
        if not ok:
            return None, f"[错误] SMB 连接被拒绝：{h}:445"
        return conn, None
    except Exception as e:
        _qnote(e, "pc_smb:connect")
        msg = str(e)
        _low = msg.lower()
        # [2026-09-30 fix] 原来只认 timed out / refused，导致
        # 「errno 103 Software caused connection abort」掉进兜底通用文案，
        # 用户拿不到可照做的排查清单。实测目标机不可达时就踩这个。
        _unreach = ("timed out", "refused", "abort", "errno 103",
                    "unreachable", "no route", "network is down",
                    "connection reset", "reset by peer")
        if any(k in _low for k in _unreach):
            return None, (f"[错误] 连不上 {h}:445。\n"
                          f"电脑侧检查：①开了「网络发现」和「文件和打印机共享」"
                          f"②防火墙放行 445 ③手机和电脑在同一网段\n"
                          f"原始错误：{msg[:160]}")
        if "STATUS_LOGON_FAILURE" in msg or "denied" in msg.lower():
            return None, (f"[错误] 认证失败。\n"
                          f"用 smb_login 保存正确的用户名/密码。\n"
                          f"Windows 用户如果是微软账号，用户名写邮箱或 "
                          f"『微软账号\\用户名』。原始错误：{msg[:160]}")
        return None, f"[错误] SMB 失败：{msg[:220]}"


@tool("smb_login",
      "保存电脑的 SMB 共享账号（存到本地 600 权限文件），后续 smb_* 工具就不用再传密码。"
      "Windows 共享用的账号，不是 SSH 的。",
      {"host": {"type": "string"}, "user": {"type": "string"},
       "password": {"type": "string"}}, ["host", "user", "password"])
def _smb_login(host, user, password):
    h = str(host).strip()
    if not h:
        return "[错误] 需要 host（电脑 IP）"
    conn, err = _smb_conn(h, user, password)
    if err:
        return err
    try:
        shares = conn.listShares(timeout=10)
        names = [s.name for s in shares
                 if not getattr(s, "isSpecial", False)
                 or s.name in ("C$", "ADMIN$")]
    except Exception as e:
        _qnote(e, "pc_smb:login listShares")
        names = []
    finally:
        try:
            conn.close()
        except Exception:
            # 连接可能已经断了，关不掉不算问题；仍留痕以便排查
            _qnote(sys.exc_info()[1], "pc_smb:close")
    d = _load_creds()
    d[h] = {"user": str(user), "password": str(password)}
    if not _save_creds(d):
        return "[错误] 凭据保存失败"
    lines = [f"已保存 {h} 的 SMB 凭据（{CRED_FILE}，权限 600）"]
    if names:
        lines.append(f"可见共享 {len(names)} 个：")
        for n in sorted(names):
            lines.append(f"  - {n}")
        lines.append(f"\n用 smb_ls host={h} share=<名字> 列文件。")
    else:
        lines.append("（没能列出共享名，但连接成功。"
                     "用 smb_ls 直接指定 share 试）")
    return "\n".join(lines)


@tool("smb_ls",
      "列出电脑 SMB 共享里的文件。不传 share 时列出所有共享名。",
      {"host": {"type": "string"}, "share": {"type": "string"},
       "path": {"type": "string"}, "limit": {"type": "string"}}, ["host"])
def _smb_ls(host, share="", path="/", limit="100"):
    h = str(host).strip()
    user, pw = _creds_for(h)
    conn, err = _smb_conn(h, user, pw)
    if err:
        return err
    try:
        lim = max(1, min(int(str(limit)), 500))
    except Exception:
        lim = 100
    try:
        if not str(share).strip():
            shares = conn.listShares(timeout=10)
            lines = [f"{h} 的共享 {len(shares)} 个："]
            for s in shares:
                tag = " (隐藏)" if getattr(s, "isSpecial", False) else ""
                lines.append(f"  - {s.name}{tag}")
            lines.append("\n用 smb_ls host/share=<名字> 看里面。")
            return "\n".join(lines)
        files = conn.listPath(str(share), str(path or "/"), timeout=15)
        dirs, fs = [], []
        for f in files:
            if f.filename in (".", ".."):
                continue
            item = (f"{f.filename}/" if f.isDirectory else
                    f"{f.filename}  ({f.file_size}B)")
            (dirs if f.isDirectory else fs).append(item)
        if not dirs and not fs:
            return f"{share}:{path} 是空的"
        out = [f"{h} / {share} / {path}：{len(dirs)} 目录 / {len(fs)} 文件"]
        for d in sorted(dirs)[:lim]:
            out.append(f"  [D] {d}")
        for f in sorted(fs)[:lim]:
            out.append(f"      {f}")
        if len(dirs) + len(fs) > lim:
            out.append(f"  …共 {len(dirs) + len(fs)} 项")
        return "\n".join(out)
    except Exception as e:
        _qnote(e, "pc_smb:ls")
        return (f"[错误] 列目录失败：{str(e)[:200]}\n"
                f"确认 share 名字正确（先不传 share 看列表）。")
    finally:
        try:
            conn.close()
        except Exception:
            # 连接可能已经断了，关不掉不算问题；仍留痕以便排查
            _qnote(sys.exc_info()[1], "pc_smb:close")


@tool("smb_get",
      "从电脑 SMB 共享下载文件到手机。",
      {"host": {"type": "string"}, "share": {"type": "string"},
       "remote": {"type": "string"}, "local": {"type": "string"}},
      ["host", "share", "remote"])
def _smb_get(host, share, remote, local="."):
    h = str(host).strip()
    user, pw = _creds_for(h)
    conn, err = _smb_conn(h, user, pw)
    if err:
        return err
    lp = os.path.abspath(os.path.expanduser(str(local).strip() or "."))
    if os.path.isdir(lp):
        lp = os.path.join(lp, os.path.basename(str(remote).rstrip("/")))
    try:
        os.makedirs(os.path.dirname(lp) or ".", exist_ok=True)
        with open(lp, "wb") as f:
            n = conn.retrieveFile(str(share), str(remote), f, timeout=300)
        return f"已下载 {share}:{remote} -> {lp}（{n} 字节）"
    except Exception as e:
        _qnote(e, "pc_smb:get")
        return f"[错误] 下载失败：{str(e)[:200]}"
    finally:
        try:
            conn.close()
        except Exception:
            # 连接可能已经断了，关不掉不算问题；仍留痕以便排查
            _qnote(sys.exc_info()[1], "pc_smb:close")


@tool("smb_put",
      "把手机上的文件上传到电脑 SMB 共享。",
      {"host": {"type": "string"}, "share": {"type": "string"},
       "local": {"type": "string"}, "remote": {"type": "string"}},
      ["host", "share", "local", "remote"])
def _smb_put(host, share, local, remote):
    h = str(host).strip()
    user, pw = _creds_for(h)
    conn, err = _smb_conn(h, user, pw)
    if err:
        return err
    lp = os.path.abspath(os.path.expanduser(str(local).strip()))
    if not os.path.exists(lp):
        return f"[错误] 本机文件不存在：{lp}"
    try:
        with open(lp, "rb") as f:
            n = conn.storeFile(str(share), str(remote), f, timeout=300)
        return f"已上传 {lp} -> {share}:{remote}（{n} 字节）"
    except Exception as e:
        _qnote(e, "pc_smb:put")
        return f"[错误] 上传失败：{str(e)[:200]}"
    finally:
        try:
            conn.close()
        except Exception:
            # 连接可能已经断了，关不掉不算问题；仍留痕以便排查
            _qnote(sys.exc_info()[1], "pc_smb:close")


# ── HTTP：两边都零安装 ──────────────────────────

@tool("http_fetch",
      "从 HTTP 地址下载文件到手机。电脑上跑 `python -m http.server 8000` 就能用，"
      "两边都不用装东西。也可下载公网文件。",
      {"url": {"type": "string"}, "save_as": {"type": "string"},
       "max_mb": {"type": "string"}}, ["url"])
def _http_fetch(url, save_as="", max_mb="200"):
    import urllib.request
    u = str(url).strip()
    if not u:
        return "[错误] 需要 url"
    if not u.startswith(("http://", "https://")):
        u = "http://" + u
    try:
        mb = max(1, min(int(str(max_mb)), 4096))
    except Exception:
        mb = 200
    limit = mb * 1024 * 1024
    dest = str(save_as).strip()
    if not dest:
        base = u.rstrip("/").split("/")[-1] or "download.bin"
        dest = os.path.join(
            os.path.expanduser("~/storage/downloads"), base) \
            if os.path.isdir(os.path.expanduser("~/storage/downloads")) \
            else os.path.expanduser(f"~/{base}")
    dest = os.path.abspath(os.path.expanduser(dest))
    try:
        os.makedirs(os.path.dirname(dest) or ".", exist_ok=True)
        req = urllib.request.Request(u, headers={"User-Agent": "xlly-harness"})
        with urllib.request.urlopen(req, timeout=60) as r:
            total = 0
            with open(dest, "wb") as f:
                while True:
                    chunk = r.read(65536)
                    if not chunk:
                        break
                    total += len(chunk)
                    if total > limit:
                        f.close()
                        os.remove(dest)
                        return f"[错误] 超过 {mb}MB 上限，已中止并清理"
                    f.write(chunk)
        return f"已下载 {u} -> {dest}（{total} 字节）"
    except Exception as e:
        _qnote(e, "pc_smb:http_fetch")
        return (f"[错误] 下载失败：{type(e).__name__}: {str(e)[:200]}\n"
                f"若连的是电脑，确认电脑上跑着服务，且地址端口对。")


@tool("pc_alt_howto",
      "连电脑除了 SSH 还有什么办法、各自要装什么。选路线前看这个。",
      {}, [])
def _alt_howto():
    def local():
        try:
            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            s.settimeout(2)
            s.connect(("8.8.8.8", 80))
            ip = s.getsockname()[0]
            s.close()
            return ip
        except Exception:
            return None
    return "\n".join([
        "连电脑的三条路（不必用 SSH）",
        "",
        "── 共同前提：手机和电脑在同一网段 ──",
        "   手机现在没连 WiFi，默认出口是移动数据。必须先连 WiFi，",
        "   或者用 USB 让电脑主动连手机（见最后一节）。",
        "",
        "【路线 1】SMB 共享 —— Windows 推荐，电脑零安装",
        "   电脑侧（只需一次）：",
        "     右键要共享的文件夹 -> 属性 -> 共享 -> 高级共享 -> 勾选共享",
        "     权限里给用户「读取」（要上传就给「更改」）",
        "     设置 -> 网络 -> 确保「网络发现」+「文件和打印机共享」是开",
        "     防火墙放行「文件和打印机共享」",
        "   手机侧：",
        "     smb_login host=<电脑IP> user=<Windows用户名> password=<密码>",
        "     smb_ls    host=<电脑IP>                看有哪些共享",
        "     smb_ls    host=<电脑IP> share=共享名    列文件",
        "     smb_get   host=<电脑IP> share=共享名 remote=路径 local=保存到",
        "     smb_put   host=<电脑IP> share=共享名 local=本地文件 remote=目标名",
        "   限制：只能读写文件，**不能在电脑上跑命令**。",
        "",
        "【路线 2】HTTP —— 两边零安装，最简单",
        "   电脑侧：在该目录下跑  python -m http.server 8000",
        "   手机侧：http_fetch http://<电脑IP>:8000/文件名",
        "   限制：只能下载，不能上传、不能跑命令。",
        "",
        "【路线 3】SSH —— 唯一能在电脑上执行命令的",
        "   电脑侧要装 OpenSSH 服务端（Windows 默认没有）。",
        "   见 pc_howto。",
        "",
        "── 不想连 WiFi？走 USB 让电脑连手机 ──",
        "   方向反过来：手机开 Termux 的 sshd，电脑 SSH 进手机。",
        "   或者用 adb 反向转发（电脑已用 USB 连着手机）：",
        "     电脑上执行：adb reverse tcp:8000 tcp:8000",
        "     然后在手机里 http_fetch http://127.0.0.1:8000/xxx",
        "     —— USB 线直通，完全不需要 WiFi。",
        "   （adb reverse 需要电脑侧执行一次，agent 在手机上做不了这步）",
        "",
        f"手机当前出口 IP：{local() or '无'}",
    ])
