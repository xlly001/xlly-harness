"""Windows 文件工具：哈希校验 / 压缩解压 / 打开文件 / 权限查看。

[2026-10-02 新增 · 第二批] 这三个场景在 Windows 上一直被"手敲命令"顶着：
校验下载的文件、把目录打包发给别人、看某个目录为什么写不进去。

实现说明：
    哈希和压缩走 PowerShell（Get-FileHash / Compress-Archive），
    权限走 icacls（系统自带，输出比 Get-Acl 好读）。
"""
from __future__ import annotations

import base64
import os
import subprocess
import sys

from .registry import tool

IS_WIN = os.name == "nt"


def _decode(b):
    for enc in ("utf-8", "gbk"):
        try:
            s = b.decode(enc)
            if "\ufffd" not in s:
                return s
        except Exception:
            continue
    return b.decode("utf-8", "ignore")


def _q(s):
    return "'" + str(s).replace("'", "''") + "'"


def _ps(script, timeout=120):
    if not IS_WIN:
        return 1, "[错误] 这是 Windows 专用工具，当前系统是 %s" % sys.platform
    pre = ("$ProgressPreference='SilentlyContinue';"
           "$OutputEncoding=[Console]::OutputEncoding=[System.Text.Encoding]::UTF8;")
    try:
        enc = base64.b64encode((pre + script).encode("utf-16-le")).decode("ascii")
        r = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive",
             "-ExecutionPolicy", "Bypass", "-EncodedCommand", enc],
            capture_output=True, timeout=timeout, shell=False)
        return r.returncode, (_decode(r.stdout or b"") + _decode(r.stderr or b"")).strip()
    except subprocess.TimeoutExpired:
        return 124, "[超时] PowerShell 超时（%ss）" % timeout
    except FileNotFoundError:
        return 127, "[错误] 找不到 powershell.exe"
    except Exception as e:
        return 1, "[错误] %s: %s" % (type(e).__name__, e)


def _run(cmd, timeout=60):
    try:
        r = subprocess.run(cmd, capture_output=True, timeout=timeout, shell=False)
        return r.returncode, (_decode(r.stdout or b"") + _decode(r.stderr or b"")).strip()
    except FileNotFoundError:
        return 127, "[错误] 命令不存在：%s" % cmd[0]
    except subprocess.TimeoutExpired:
        return 124, "[超时] 超时（%ss）" % timeout
    except Exception as e:
        return 1, "[错误] %s: %s" % (type(e).__name__, e)


@tool("win_hash",
      "算文件哈希（用于校验下载/拷贝是否完整）：path 是文件，"
      "algo 可选 sha256(默认)/md5/sha1/sha512。也可以用 verify 参数比对期望值。",
      {"path": {"type": "string"}, "algo": {"type": "string"},
       "verify": {"type": "string"}},
      ["path"])
def win_hash(path, algo="sha256", verify=""):
    p = os.path.abspath(path)
    if not os.path.exists(p):
        return "[错误] 文件不存在：%s" % p
    rc, out = _ps("(Get-FileHash -LiteralPath %s -Algorithm %s).Hash"
                  % (_q(p), (algo or "sha256").upper()))
    if rc != 0 or not out:
        return out or "[错误] 计算失败"
    # PowerShell 有时会把 XML 进度流混进 stdout，只认十六进制哈希本身
    import re as _re
    m = _re.search(r"^[0-9A-Fa-f]{16,}$", out, _re.M)
    got = m.group(0) if m else out.strip().splitlines()[-1].strip()
    size = os.path.getsize(p)
    if verify:
        same = got.lower() == verify.strip().lower()
        return ("[%s] %s\n%s  %s\n期望 %s\n实际 %s\n大小 %d 字节"
                % ("ok" if same else "!!", "哈希一致" if same else "哈希不一致！",
                   algo.upper(), os.path.basename(p), verify.strip(), got, size))
    return "[ok] %s\n%s  %s\n%s\n大小 %d 字节" % (
        "哈希计算完成", algo.upper(), os.path.basename(p), got, size)


@tool("win_zip",
      "压缩/解压：action=compress 压缩（src 可为目录或文件），"
      "extract 解压，list 不解压只看内容。dst 是目标 zip 路径或解压目录。",
      {"action": {"type": "string"}, "src": {"type": "string"},
       "dst": {"type": "string"}},
      ["action", "src"])
def win_zip(action, src, dst=""):
    a = (action or "").strip().lower()
    s = os.path.abspath(src)
    if not os.path.exists(s):
        return "[错误] 源不存在：%s" % s
    if a == "compress":
        out_zip = os.path.abspath(dst) if dst else (s.rstrip("\\/") + ".zip")
        if not out_zip.lower().endswith(".zip"):
            out_zip += ".zip"
        rc, out = _ps("Compress-Archive -LiteralPath %s -DestinationPath %s -Force"
                      % (_q(s), _q(out_zip)), timeout=600)
        if os.path.exists(out_zip):
            return "[ok] 已压缩：%s（%d 字节）" % (out_zip, os.path.getsize(out_zip))
        return out or "[错误] 压缩未生成文件"
    if a == "extract":
        out_dir = os.path.abspath(dst) if dst else os.path.splitext(s)[0]
        rc, out = _ps("Expand-Archive -LiteralPath %s -DestinationPath %s -Force"
                      % (_q(s), _q(out_dir)), timeout=600)
        return "[ok] 已解压到：%s" % out_dir if rc == 0 else out
    if a == "list":
        script = ("Add-Type -AssemblyName System.IO.Compression.FileSystem;"
                  "$z = [System.IO.Compression.ZipFile]::OpenRead(%s);"
                  "$z.Entries | Select-Object -First 200 | "
                  "ForEach-Object { $_.FullName + '  ' + $_.Length };"
                  "$z.Dispose()" % _q(s))
        return _ps(script, timeout=90)[1]
    return "[错误] 未知 action：%s（可用 compress/extract/list）" % action


@tool("win_open",
      "用系统默认程序打开东西：文件、目录、网址、或可执行程序（target 传路径或 URL）。",
      {"target": {"type": "string"}, "args": {"type": "string"}},
      ["target"])
def win_open(target, args=""):
    t = target.strip()
    if os.path.exists(t):
        t = os.path.abspath(t)
    script = ("Start-Process -FilePath %s %s"
              % (_q(t), ("-ArgumentList %s" % _q(args)) if args else ""))
    rc, out = _ps(script, timeout=30)
    return "[ok] 已请求打开：%s" % t if rc == 0 else out


@tool("win_acl",
      "查看或修改 Windows 文件权限：action=show 看 ACL 摘要，"
      "grant 授权（user 必填，perm 默认 modify），deny 拒绝，reset 重置继承。"
      "grant/deny/reset 需要管理员权限。",
      {"action": {"type": "string"}, "path": {"type": "string"},
       "user": {"type": "string"}, "perm": {"type": "string"}},
      ["action", "path"])
def win_acl(action, path, user="", perm="modify"):
    a = (action or "").strip().lower()
    p = os.path.abspath(path)
    if not os.path.exists(p):
        return "[错误] 路径不存在：%s" % p
    if a == "show":
        rc, out = _run(["icacls", p])
        return out
    if a in ("grant", "deny"):
        if not user:
            return "[错误] %s 需要 user 参数（如 %USERNAME% 或 Everyone）" % a
        rc, out = _run(["icacls", p, "/%s" % a, "%s:%s" % (user, perm or "modify")])
        return out
    if a == "reset":
        rc, out = _run(["icacls", p, "/reset", "/t"])
        return out
    return "[错误] 未知 action：%s（可用 show/grant/deny/reset）" % action


@tool("win_share_file",
      "把文件交给系统处理：action=show 在资源管理器里定位并选中该文件，"
      "pick 打开「打开方式」对话框让用户挑程序，sendto 打开「发送到」菜单"
      "（可发到蓝牙/压缩/邮件等）。path 必填。",
      {"action": {"type": "string"}, "path": {"type": "string"}},
      ["path"])
def win_share_file(action="show", path=""):
    a = (action or "show").strip().lower()
    p = os.path.abspath(path)
    if not os.path.exists(p):
        return "[错误] 路径不存在：%s" % p
    if a == "show":
        # explorer /select 会打开所在文件夹并高亮该文件
        _run(["explorer", "/select,%s" % p], timeout=20)
        return "[ok] 已在资源管理器中定位：%s" % p
    if a == "pick":
        script = (
            "$si = New-Object System.Diagnostics.ProcessStartInfo;"
            "$si.FileName = %s;"
            "$si.Verb = 'openas';"
            "$si.UseShellExecute = $true;"
            "[System.Diagnostics.Process]::Start($si) | Out-Null;"
            "'[ok] 已请求「打开方式」对话框（可能需要几秒才弹）'" % _q(p))
        rc, out = _ps(script, timeout=30)
        return out or "[ok] 已请求打开方式对话框"
    if a == "sendto":
        script = (
            "$sh = New-Object -ComObject Shell.Application;"
            "$item = $sh.ParseName(%s);"
            "if (-not $item) { 'NOT_FOUND' } else {"
            "  $item.InvokeVerb('SendTo');"
            "  '[ok] 已打开「发送到」菜单' }" % _q(p))
        rc, out = _ps(script, timeout=30)
        return "[错误] 找不到该文件" if "NOT_FOUND" in out else (out or "[ok] 已打开发送到菜单")
    return "[错误] 未知 action：%s（可用 show/pick/sendto）" % action
