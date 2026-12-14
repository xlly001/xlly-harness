# -*- coding: utf-8 -*-
"""0.34 仓库卫生：敏感/运行态路径不得再进 Git 索引。"""
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SENSITIVE = ("data/", "runtime/", "mode_jobs/", "bugscan/", ".selftest/")
FAILS = []
sys.path.insert(0, os.path.join(ROOT, "scripts"))
import secret_scan as SS  # noqa: E402


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + (("  " + str(detail)) if detail and not cond else ""))
    if not cond:
        FAILS.append(name)


def main():
    try:
        p = subprocess.run(["git", "ls-files"], cwd=ROOT, capture_output=True,
                           text=True, encoding="utf-8", errors="replace")
        files = [x.strip() for x in (p.stdout or "").splitlines() if x.strip()]
    except Exception as e:                                    # noqa: BLE001
        print("  [skip-env] 不在 git 工作区：%s" % e)
        return 0
    bad = [f for f in files if f.startswith(SENSITIVE)]
    check("Git 索引无 data/runtime/mode_jobs/bugscan/.selftest", not bad, bad[:10])
    check("Git 索引无 __pycache__ 文件",
          not any("__pycache__" in f or f.endswith(".pyc") for f in files))
    junk = [f for f in files if (
        f == "engine.lock"
        or f.startswith("engine.lock.")
        or f.startswith("scripts/tmp-")
        or f.startswith("assets/_")
        or (f.startswith("ops/") and f.endswith(".tar.gz"))
        or ".orig-" in os.path.basename(f)
        or f.endswith(".orig")
        or f in ("web/whale-hd.html",)
    )]
    check("Git 索引无锁文件/临时探针/备份等无关文件", not junk, junk[:10])
    gi = ""
    try:
        with open(os.path.join(ROOT, ".gitignore"), encoding="utf-8") as f:
            gi = f.read()
    except OSError:
        pass
    for pat in ("data/", "runtime/", "mode_jobs/", "bugscan/", ".selftest/",
                "*.db", "secrets.toml", "engine.lock", "scripts/tmp-*/",
                "*.orig-*"):
        check(".gitignore 覆盖 %s" % pat, pat in gi)
    # 凭据形状守卫：拦截方向与放行方向都要验（只验拦截会把坏守卫当好守卫）。
    secret_key = "sk-" + ("0123456789abcdef" * 2)
    check("凭据形状：真形状 key 能被拦截",
          bool(SS.scan_text('x = "%s"' % secret_key, "tests/demo.py")))
    check("凭据形状：假占位符放行",
          not SS.scan_text('MK.validate_key("fake-test-key-not-a-secret-0001")',
                           "tests/demo.py"))
    try:
        hits = SS.scan_tracked(ROOT)
    except Exception as e:                                         # noqa: BLE001
        hits = [("", 0, "error", str(e))]
    check("Git 跟踪文件无凭据形状命中", not hits, hits[:5])
    if FAILS:
        print("\n失败 %d 项：%s" % (len(FAILS), "；".join(FAILS)))
        return 1
    print("\n仓库卫生测试通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())