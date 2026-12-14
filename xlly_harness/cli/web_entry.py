"""xlly-web：确保后端在跑，然后打开浏览器。"""

# [2026-10-11 修] 这个作用域里用了 _qnote(_e, ...) 但没绑定它 ——
# except 真触发时就是 NameError（静态扫描抓到 29 处，全在这一类）。
try:
    from ..quiet import note as _qnote
except Exception:                                    # pragma: no cover
    def _qnote(*_a, **_k):
        return None

import os
import sys
import time
import shutil
import subprocess
from ..ui import C


def _ensure_server(timeout=8.0):
    from ..client.api import is_server_running
    if is_server_running():
        return True
    print(f"{C.DIM}后端未运行，正在自动拉起…{C.RESET}")
    try:
        subprocess.Popen(
            [sys.executable, "-m", "xlly_harness.server.app"],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
    except Exception as e:
        print(f"{C.RED}拉起失败：{e}{C.RESET}")
        return False
    t0 = time.time()
    while time.time() - t0 < timeout:
        time.sleep(0.3)
        if is_server_running():
            print(f"{C.GREEN}后端已就绪{C.RESET}")
            return True
    return False


def _open_browser(url):
    if shutil.which("termux-open-url"):
        try:
            subprocess.run(["termux-open-url", url], check=False, timeout=8)
            return
        except Exception as _e:
            from ..quiet import note as _qnote
            _qnote(_e, "cli/web_entry:38")
    try:
        import webbrowser
        webbrowser.open(url)
    except Exception:
        print(f"{C.DIM}请手动打开：{url}{C.RESET}")


def _saas_url():
    """SaaS 网关（8780）在跑就返回它的地址，否则空串。

    [2026-10-02] 内置 Web（8765）功能少，SaaS 是正式 Web 端。
    用户点「Web」应优先打开 SaaS，没有才回退内置。
    """
    import urllib.request
    u = os.environ.get("XLLY_SAAS_URL", "http://127.0.0.1:8780")
    try:
        with urllib.request.urlopen(u.rstrip("/") + "/healthz", timeout=2) as r:
            if getattr(r, "status", 200) == 200:
                return u.rstrip("/") + "/"
    except Exception as _e:
        _qnote(_e, "cli/web_entry.py:60")
    return ""


def main():
    # 优先 SaaS（8780）；没起才回退内置 Web（8765）。
    _saas = _saas_url()
    if _saas:
        print(f"{C.GREEN}SaaS Web 前端：{_saas}{C.RESET}")
        print(f"{C.DIM}（内置 Web 仍可用：http://127.0.0.1:8765/）{C.RESET}")
        _open_browser(_saas)
        return 0
    base = os.environ.get("XLLY_SERVER", "http://127.0.0.1:8765")
    if not _ensure_server():
        print(f"{C.RED}后端启动失败，请检查{C.RESET}")
        return 1
    url = base.rstrip("/") + "/"
    print(f"{C.GREEN}XLLY 内置 Web 前端：{url}{C.RESET}")
    print(f"{C.DIM}未检测到 SaaS 网关（8780），回退到内置版。{C.RESET}")
    _open_browser(url)
    return 0


if __name__ == "__main__":
    sys.exit(main() or 0)
