#!/usr/bin/env python3
"""运行态行真 TTY 测试：并发下不串行、不残留、不死锁。

做法：父进程开一个 pty，把子进程的 stderr 顶到伪终端上，
子进程里 _LIVE_ENABLED 就会是 True（走原地刷新分支），
再开 8 个线程混跑 _status/_emit，最后读回原始字节流做断言。
"""
import os
# [2026-10-04] pty/termios 是 POSIX 专有模块，Windows 上不存在。
# 这个用例本身就是测 Unix TTY 行为的，在 Windows 上明确跳过
# （退出码 0），而不是当作失败红着遮蔽真问题。
import os as _os
if _os.name != "posix":
    print("跳过：live_tty 依赖 pty/termios，仅 POSIX 可用")
    raise SystemExit(0)
import pty
import select
import subprocess
import sys
import textwrap

CHILD = textwrap.dedent(
    """
    import threading, time
    from xlly_harness.agents import orchestrator as o

    assert o._LIVE_ENABLED is True, "不是 TTY，测试无效"

    errs = []
    def worker(k):
        try:
            for i in range(150):
                o._status(f"子 agent {k} 运行中 {i}s 中文宽字符测试")
                o._emit(f"LOG {k}-{i}")
        except Exception as e:      # 死锁会卡住而不是抛错，这里兜底
            errs.append(e)

    ts = [threading.Thread(target=worker, args=(k,)) for k in range(8)]
    t0 = time.monotonic()
    for t in ts: t.start()
    for t in ts: t.join(timeout=30)
    alive = [t for t in ts if t.is_alive()]
    o._live_done()
    print(f"ALIVE={len(alive)} ERR={len(errs)} COST={time.monotonic()-t0:.2f}")
    """
)


def main():
    m, s = pty.openpty()
    # [2026-10-04 fix] cwd 原先写死 os.path.expanduser("~/xlly-harness")，
    # 便携部署下仓库不在 ~ 下就会在错误的目录里起子进程。
    # 按 __file__ 定位仓库根，与其它套件一致。
    repo_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    p = subprocess.Popen([sys.executable, "-c", CHILD], stderr=s,
                         stdout=subprocess.PIPE, cwd=repo_root)
    os.close(s)
    chunks = []
    while True:
        r, _, _ = select.select([m], [], [], 30)
        if not r:
            p.kill()
            print("[!!] 30 秒没结束，疑似死锁")
            return 1
        try:
            data = os.read(m, 65536)
        except OSError:
            break
        if not data:
            break
        chunks.append(data)
    out = b"".join(chunks).decode("utf-8", "replace")
    tail = p.stdout.read().decode()
    os.close(m)
    p.wait(timeout=10)

    import re

    # 原地刷新是拿 \r 回行首，所以物理行里本来就会叠多段，
    # 正确切法是按 \r 切段，逐段判断是不是一条完整的行。
    segs = []
    for seg in out.split("\r"):
        seg = seg.replace("\x1b[K", "").strip()
        if seg:
            segs.append(seg)

    stat = re.compile(r"^\[\.\.\] 子 agent \d+ 运行中 \d+s 中文宽字符测试$")
    log = re.compile(r"^LOG (\d+)-(\d+)$")
    bad = []
    pairs = set()
    n_status = 0
    for s in segs:
        if "运行中" in s:
            n_status += 1
            if not stat.match(s):
                bad.append("残字/串台状态行: " + repr(s))
            continue
        m = log.match(s)
        if m:
            pairs.add((int(m.group(1)), int(m.group(2))))
            continue
        bad.append("无法归类的段: " + repr(s))

    # 每条 LOG 必须恰好出现一次；状态行必须完整不残字
    dup = len([s for s in segs if log.match(s)]) - len(pairs)
    missing = {(k, i) for k in range(8) for i in range(150)} - pairs

    print("子进程自报：" + tail.strip())
    print(f"完整 LOG 行={len(pairs)}（期望 1200，重复={dup}，缺失={len(missing)}）")
    print(f"完整状态行刷新={n_status}")
    print(f"异常段数={len(bad)}")
    for b in bad[:5]:
        print("   " + b)

    ok = (not bad and not dup and not missing and n_status > 0
          and "ALIVE=0" in tail and "ERR=0" in tail)
    print("[ok] 全过" if ok else "[!!] 有失败")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
