#!/usr/bin/env python3
"""长短命令自动匹配回归测试。

要解决的老问题：
    run_shell 用 subprocess.run(timeout=...)，超时会**直接 kill 掉进程**，
    然后回一句「长任务请用 run_shell_bg」。模型只能重跑一遍——重复安装、
    重复下载、重复写文件都是真实副作用，已经跑掉的那几十秒也白费。

现在的行为：
    短命令当场返回输出；到点还没结束就**不杀进程**，转交后台任务系统接管，
    返回 job_id。命令继续跑，用户拿 job_id 查进度。

本测试要钉死的三件事：
    1. 短命令不被误转后台
    2. 长命令转后台且**真的没被中断**（最后能跑完、有输出）
    3. job_tail 能读到接管进程的输出（这里踩过一个坑：tail 自己重算路径，
       读的是另一个文件，于是谎报「无输出」）
"""
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from xlly_harness.storage import jobs as J
from xlly_harness.tools import shell as SH

fails = []


def check(name, cond, extra=""):
    print("  %-38s %s %s" % (name, "[ok]" if cond else "[!!]", extra))
    if not cond:
        fails.append(name)


def main():
    import xlly_harness.config as C
    old_tmo = getattr(C, "SHELL_TIMEOUT", 30)

    try:
        # ── 1. 短命令：立即返回，不转后台 ──
        print("[短命令]")
        C.SHELL_TIMEOUT = 20
        before = set(J.JOBS.keys())
        t0 = time.time()
        out = SH._exec_auto("echo short-ok")
        dt = time.time() - t0
        check("输出正确", out.strip() == "short-ok", repr(out[:30]))
        check("没有转后台", not (set(J.JOBS.keys()) - before))
        check("响应够快", dt < 5, "%.2fs" % dt)

        # ── 2. 长命令：转后台，且不中断 ──
        print("\n[长命令：超时转后台]")
        C.SHELL_TIMEOUT = 3
        t0 = time.time()
        # [2026-10-04] 原来硬编码 sleep，Windows 没有这个命令，命令直接
        # 没跑起来 —— 测试红的是自己，不是产品。按平台给等价的长命令：
        # Windows 用 ping -n 7（约 6 秒），POSIX 用 sleep 6。
        _long = ("ping -n 7 127.0.0.1 >nul & echo finished-after-6s"
                 if os.name == "nt" else "sleep 6; echo finished-after-6s")
        r = SH._exec_auto(_long)
        dt = time.time() - t0
        check("提示已转后台", "已转后台" in r, r.split("\n")[0][:40])
        check("返回了 job_id", "job_id=" in r)
        check("在超时点附近返回", 2.5 <= dt <= 6, "%.1fs" % dt)

        jid = ""
        for line in r.split("\n"):
            if line.startswith("job_id="):
                jid = line.split("=", 1)[1].strip()
        check("job_id 可解析", bool(jid), jid)

        # 立刻查：应该是 running（说明进程还活着，没被杀）
        st = J.poll(jid) or {}
        check("转后台瞬间仍在运行", st.get("status") == "running", st.get("status"))

        # ── 3. 等它自然结束（证明没被中断）──
        print("\n[命令未被中断]")
        deadline = time.time() + 15
        while time.time() < deadline:
            st = J.poll(jid) or {}
            if st.get("status") == "done":
                break
            time.sleep(0.5)
        check("命令跑完了", st.get("status") == "done", str(st))
        check("退出码为 0", st.get("exit") == 0, str(st.get("exit")))

        tail = J.tail(jid, 10)
        check("job_tail 能读到接管进程的输出",
              "finished-after-6s" in tail, repr(tail[:40]))

        # 工具层接口（模型实际走的路径）也要能读
        from xlly_harness.tools.jobs_tools import _tail
        check("工具层 job_tail 一致",
              "finished-after-6s" in _tail(jid, 10))
    finally:
        C.SHELL_TIMEOUT = old_tmo

    # ── 3. 复杂命令"落地成脚本"必须**按平台**走对分支 ──
    # [2026-10-12 修·真 bug] 云 agent 实测：Linux 上含 `$变量`/多行/超长的命令会被
    # 误判成"复杂命令"，写成一个 .bat，再交给不存在的 `cmd` 去跑 —— 整条命令必失败，
    # 只能拆成单条重试。原因：判据与落地实现都是纯 Windows 口径。这里把两种平台都钉住。
    print("[复杂命令落地·平台感知]")
    _old_win = SH._IS_WIN
    tmpfiles = []
    try:
        SH._IS_WIN = False
        check("POSIX：含 $ 的命令不落地（交给 sh -c）",
              not SH._needs_script("echo $HOME && date +%Y"))
        check("POSIX：含 % 的命令不误判",
              not SH._needs_script("echo 100% done"))
        check("POSIX：多行仍落地", SH._needs_script("a\nb"))
        cmd, path = SH._maybe_rewrite("a\nb")
        if path:
            tmpfiles.append(path)
        check("POSIX：落地成 .sh 且用 sh 执行",
              bool(path) and path.endswith(".sh") and list(cmd)[:1] == ["sh"],
              "%s / %s" % (cmd[:2], os.path.basename(path or "")))
        check("POSIX：脚本带 shebang 与可执行位",
              bool(path) and os.path.exists(path)
              and open(path, encoding="utf-8").read().startswith("#!/bin/sh")
              and os.access(path, os.X_OK))

        SH._IS_WIN = True
        check("Windows：含 $ 仍落地（cmd 的痛点）",
              SH._needs_script("echo $HOME"))
        check("Windows：%VAR% 仍落地", SH._needs_script("echo %PATH%"))
        cmd2, path2 = SH._maybe_rewrite("echo $HOME && dir")
        if path2:
            tmpfiles.append(path2)
        check("Windows：落地成 .bat 且用 cmd /c 执行",
              bool(path2) and path2.endswith(".bat")
              and list(cmd2)[:2] == ["cmd", "/c"],
              "%s / %s" % (cmd2[:2], os.path.basename(path2 or "")))
    finally:
        SH._IS_WIN = _old_win
        for p in tmpfiles:
            try:
                os.remove(p)
            except OSError:
                pass

    print()
    if fails:
        print("结果：失败 %d 项 -> %s" % (len(fails), "；".join(fails)))
        return 1
    print("结果：全部通过——短的秒回，长的转后台且不中断")
    return 0


if __name__ == "__main__":
    sys.exit(main())
