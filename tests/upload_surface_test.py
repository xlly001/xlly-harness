#!/usr/bin/env python3
r"""上传面与请求体上限的回归测试（真起服务，不依赖外部实例）。

由来（2026-10-05）：
  · `_read_json` 原来按 `Content-Length` **无上限**读入内存（base64 解码还要再翻几倍）——
    一个声明了巨大长度的请求就能把本服务的内存打满。**CORS 挡不住它**：CORS 只限制
    "能不能读响应"，不阻止请求被发出。现已加 32MB 硬上限并回 413（且不读那个 body）。
  · 上传是唯一让外部往盘上写文件的口子，锁住三件事：文件名必须是服务端 uuid（忽略客户端 name）、
    `/v1/uploads/<name>` 必须挡住穿越、越界不落盘。

用法：python tests/upload_surface_test.py      （退出码 0 = 全通过）
"""
import base64
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
KEY = "sk-xly-local"
rows = []


def check(name, ok, detail=""):
    rows.append((name, bool(ok), detail))


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


def wait_port(port, secs=120):
    end = time.time() + secs
    while time.time() < end:
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=1):
                return True
        except OSError:
            time.sleep(0.5)
    return False


def post(port, path, obj):
    req = urllib.request.Request(
        "http://127.0.0.1:%d%s" % (port, path),
        data=json.dumps(obj).encode(),
        headers={"X-API-Key": KEY, "Content-Type": "application/json"},
        method="POST")
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return r.status, r.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8", "replace")


def get(port, path):
    req = urllib.request.Request("http://127.0.0.1:%d%s" % (port, path),
                                 headers={"X-API-Key": KEY})
    try:
        with urllib.request.urlopen(req, timeout=15) as r:
            return r.status, r.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8", "replace")


tmp = tempfile.mkdtemp(prefix="xllyupload-")
port = free_port()
env = dict(os.environ)
env.update({"XLLY_DATA": tmp, "XLLY_PORT": str(port), "XLLY_TEST": "1",
            "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"})
proc = subprocess.Popen([sys.executable, "run_server.py"], cwd=ROOT, env=env,
                        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
try:
    if not wait_port(port):
        print("agent 未能在 120s 内启动")
        sys.exit(1)

    # 秘密文件放在数据目录里，用于穿越读测试
    with open(os.path.join(tmp, "SECRET-MARKER.txt"), "w", encoding="utf-8") as f:
        f.write("UPLOAD-TRAVERSAL-SECRET")

    st, _ = post(port, "/v1/tools/call", {"name": "get_permission", "args": {}})
    check("正常小请求仍然 200（上限没误伤）", st == 200, "HTTP %s" % st)

    # 声明 32MB+1，实际只发极少量：必须立刻 413，且**不去读**那个 body
    s = socket.create_connection(("127.0.0.1", port), timeout=20)
    t0 = time.time()
    s.sendall(b"POST /v1/tools/call HTTP/1.1\r\nHost: 127.0.0.1\r\n"
              b"Content-Type: application/json\r\nX-API-Key: " + KEY.encode() + b"\r\n"
              b"Content-Length: 33554433\r\n\r\n")
    buf = b""
    s.settimeout(20)
    try:
        while True:
            chunk = s.recv(4096)
            if not chunk:
                break
            buf += chunk
            if len(buf) > 65536:
                break
    except OSError:
        pass
    dt = time.time() - t0
    s.close()
    text = buf.decode("utf-8", "replace")
    check("超大 Content-Length -> 413", "413" in text.split("\r\n")[0], text.split("\r\n")[0])
    check("超大请求被立刻拒绝（<2s，说明没去读那个 body）", dt < 2.0, "%.2fs" % dt)
    check("413 正文说明了原因", "请求体过大" in text, text[:120])

    # 上传：恶意 name 必须被忽略，文件名由服务端 uuid 生成
    png = base64.b64encode(bytes.fromhex("89504e470d0a1a0a")).decode()
    st, body = post(port, "/v1/web/upload",
                    {"data": "data:image/png;base64," + png, "name": "../../evil.py"})
    check("上传成功", st == 200, "HTTP %s %s" % (st, body[:80]))
    try:
        saved = json.loads(body).get("path") or ""
    except Exception:
        saved = ""
    check("存盘文件名是服务端生成的（不含客户端 name 里的 evil）", saved and "evil" not in saved, saved)
    check("落到 uploads/ 目录内", os.path.join(tmp, "uploads") in saved, saved)
    check("没有越界写出 evil.py",
          not os.path.exists(os.path.join(tmp, "evil.py"))
          and not os.path.exists(os.path.join(os.path.dirname(tmp), "evil.py")))

    # 穿越读
    for p in ("/v1/uploads/..%2f..%2fSECRET-MARKER.txt",
              "/v1/uploads/%2e%2e%2fSECRET-MARKER.txt",
              "/v1/uploads/..%5c..%5cSECRET-MARKER.txt",
              "/v1/uploads/SECRET-MARKER.txt"):
        st, body = get(port, p)
        check("穿越读 %s 不泄漏" % p, "UPLOAD-TRAVERSAL-SECRET" not in body, body[:60])
finally:
    proc.terminate()
    try:
        proc.wait(timeout=10)
    except Exception:
        proc.kill()
    shutil.rmtree(tmp, ignore_errors=True)

w = max(len(n) for n, _, _ in rows)
for n, ok, d in rows:
    print(("ok  " if ok else "X   ") + n.ljust(w) + (("  " + d) if d and not ok else ""))
bad = sum(1 for _, ok, _ in rows if not ok)
print("\n%d/%d checks passed" % (len(rows) - bad, len(rows)))
sys.exit(1 if bad else 0)