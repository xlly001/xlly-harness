#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""XLLY 后端服务入口。

默认走原来的标准库 `http.server`（server/app.py，行为零变化）。
需要 ASGI 传输层时（starlette + uvicorn，可选依赖）：

    python run_server.py --asgi
    XLLY_SERVER_ASGI=1 python run_server.py

缺库时 --asgi 会打印一行原因 + 回退提示并以退出码 2 结束，不会抛 traceback。
"""
import os
import sys


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    want_asgi = "--asgi" in argv
    if not want_asgi:
        env = (os.environ.get("XLLY_SERVER_ASGI") or "").strip()
        want_asgi = env not in ("", "0", "false", "False")
    if want_asgi:
        from xlly_harness.server import asgi
        return asgi.main(argv)
    from xlly_harness.server.app import main as _app_main
    return _app_main()


if __name__ == "__main__":
    sys.exit(main() or 0)
