"""server 包：HTTP 后端与静态资源路径助手。

[2026-09-28 fix] 原 __init__.py 未随 0.16.0 源码包分发，app.py 的
`from . import static_dir` 在访问静态页面时 ImportError。
按调用方约定补回：static_dir() 返回 web/static 目录
（app.py 的 _serve_static 拼接页面资源；sw.js 位于其父目录 web/ 下）。

[2026-10-04 变更] web/static 与 sw.js 已随「只保留 saas 版 Web」删除。
本函数仍保留（路径良构），但目录不存在时 _resolve_static() 返回 None，
访问 / 会得到 server/app.py 的 _web_moved() 迁移说明页。
"""

import os


def static_dir():
    """返回 Web 静态资源目录 xlly_harness/web/static 的绝对路径。"""
    return os.path.join(os.path.dirname(os.path.dirname(
        os.path.abspath(__file__))), "web", "static")
