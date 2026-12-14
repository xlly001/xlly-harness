#!/usr/bin/env python3
# -*- coding: utf-8 -*-
r"""跨设备一键：把"设备插上后该做的一串事"收成一条命令。

用户口径：**XLLY 是跨设备快速使用 agent** —— 换设备要快，就不该让人记五条命令、
更不该靠回忆哪一步先哪一步后。

    python scripts/xlly_quickstart.py                 # 预演（默认）：本地体检 + 计划，不需要设备
    python scripts/xlly_quickstart.py --go            # 真跑：体检 -> 设备 -> 代码+规则 -> 数据 -> 汇总
    python scripts/xlly_quickstart.py --go --with-db  # 连 sqlite 行级并库一起
    python scripts/xlly_quickstart.py --go --only code,data
    python scripts/xlly_quickstart.py --go --keep-going   # 某步失败也继续后面（默认遇错停）

设计原则（照本项目铁律）：
  · **默认预演**，`--go` 才动数据；每一步都是调用**已存在且已被测试覆盖**的脚本，
    不在这里重写同步/并库逻辑（薄编排，厚复用）；
  · 需要设备却在预演里 -> 只说明"需要设备"，**不假装成功**；
  · 并库（会要求手机侧 agent 停一下）默认**不做**，并说明怎么开 —— 不静默跳过；
  · 每步打印实际命令与耗时，最后给"下一步"（手机侧要重启服务才用上新代码）。
"""
import argparse
import os
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)                     # 仓库根
VERIFY_DEFAULT = True


def _py():
    return sys.executable or "python3"


# ── 可注入的三块（测试替换它们，不碰真实 adb/子进程）──────────
def preflight():
    """本地跨设备体检：返回 (ok, 文本, 修法)。"""
    try:
        sys.path.insert(0, ROOT)
        from xlly_harness import health
        r = health._check_cross_device()
        return bool(r.get("ok")), str(r.get("detail") or ""), str(r.get("fix") or "")
    except Exception as e:                                       # noqa: BLE001
        return False, "本地体检跑不起来：%s: %s" % (type(e).__name__, e), ""


def find_adb() -> str:
    try:
        sys.path.insert(0, ROOT)
        from xlly_harness import health
        return health._find_adb()
    except Exception:                                            # noqa: BLE001
        return ""


def probe_device(adb: str = ""):
    """返回 (ok, 设备号或说明)。"""
    exe = adb or find_adb()
    if not exe:
        return False, "找不到 adb（装 platform-tools 或设 ADB 环境变量）"
    try:
        p = subprocess.run([exe, "devices"], capture_output=True, timeout=20)
        out = (p.stdout or b"").decode("utf-8", "replace")
        live = [l.split()[0] for l in out.splitlines()[1:]
                if len(l.split()) >= 2 and l.split()[1] == "device"]
        if live:
            return True, live[0]
        return False, "没有可用的 adb 设备（adb devices 输出为空）—— 设备没插？"
    except Exception as e:                                       # noqa: BLE001
        return False, "adb 探测失败：%s: %s" % (type(e).__name__, e)


def run_step(step: dict, dry: bool = False, adb: str = "", timeout=None):
    """跑一步。返回 (rc, 耗时秒, 输出尾巴)。dry 时**不执行**。"""
    argv = list(step.get("argv") or [])
    if adb and "--adb" in argv:
        argv[argv.index("--adb") + 1] = adb
    if dry:
        return 0, 0.0, "(预演，未执行)"
    t0 = time.time()
    try:
        p = subprocess.run(argv, cwd=ROOT, capture_output=True, timeout=timeout)
        out = ((p.stdout or b"") + (p.stderr or b"")).decode("utf-8", "replace")
        tail = "\n".join([x for x in out.strip().splitlines() if x.strip()][-6:])
        return int(p.returncode), time.time() - t0, tail
    except subprocess.TimeoutExpired:
        return 124, time.time() - t0, "超时"
    except Exception as e:                                       # noqa: BLE001
        return 1, time.time() - t0, "%s: %s" % (type(e).__name__, e)


# ── 计划（纯函数，可离线断言）──────────────────────────────
def build_steps(only=None, with_db=False, verify=VERIFY_DEFAULT,
                to="", adb="", no_phone_db=False) -> list:
    """按固定顺序生成步骤。only 为空表示全做（并库仍受 with_db 控制）。"""
    want = set(only) if only else {"code", "data", "db", "verify"}
    steps = []

    code_argv = [_py(), os.path.join(HERE, "xlly_adb_sync.py"), "--both", "--go"]
    if verify:
        code_argv.append("--verify")
    if to:
        code_argv += ["--to", to]
    if adb:
        code_argv += ["--adb", adb]
    if "code" in want:
        steps.append({"key": "code", "title": "代码 + 根级规则双向同步",
                      "argv": code_argv,
                      "why": "两端都不丢：手机独有拉回、U盘独有推过去、真分叉留档"})

    data_argv = [_py(), os.path.join(HERE, "xlly_data_sync.py"), "--go", "--skip-db"]
    if adb:
        data_argv += ["--adb", adb]
    if "data" in want:
        steps.append({"key": "data", "title": "数据双向合并（sqlite 除外）",
                      "argv": data_argv,
                      "why": "sqlite 交给行级并库，避免整库互相覆盖"})

    if "db" in want and with_db:
        db_argv = [_py(), os.path.join(HERE, "xlly_sqlite_merge.py"),
                   "--from-current", "--go"]
        if no_phone_db:
            db_argv.append("--no-phone")
        if adb:
            db_argv += ["--adb", adb]
        steps.append({"key": "db", "title": "sqlite 行级并库",
                      "argv": db_argv,
                      "why": "两边当前库逐行合并；会要求手机侧 agent 停一下"})
    return steps


def _load_dual_health():
    """载入同目录的 xlly_dual_health.py（复用它的体检/对比/渲染，不重写）。"""
    import importlib.util
    p = os.path.join(HERE, "xlly_dual_health.py")
    spec = importlib.util.spec_from_file_location("xlly_dual_health", p)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def check_only(args) -> int:
    """只读预检：本机体检 + 设备 + 两端对比 + 下一步。**不写任何东西、不花钱**。"""
    M = _load_dual_health()
    fast = not args.check_full
    print("\n[只读预检] 不写任何东西；要看同步计划用不带 --check 的预演，要真同步加 --go")
    local = M.local_report(fast=fast)
    print("  本机：平台 %s ｜ python %s ｜ %d/%d 通过%s"
          % (local["platform"], local["python"], local["passed"],
             local["passed"] + local["failed"], "（快速档）" if fast else ""))
    dev_ok, dev = probe_device(args.adb)
    if not dev_ok:
        print("  设备：%s" % dev)
        bad = [c for c in local["checks"] if not c["ok"]]
        for c in bad:
            print("    [!!] %s：%s" % (c["name"], str(c["detail"])[:110]))
        print("[ok] 只有本机结论（设备插上后再跑一次 --check 就能看两端对比）")
        return 1 if bad else 0
    print("  设备：%s" % dev)
    _repo = args.to or getattr(M, "DEFAULT_REPO", "") or ""
    remote = M.remote_report(args.adb, _repo, timeout=args.check_timeout, fast=fast)
    cmp_ = M.compare(local, remote)
    if remote.get("ok"):
        print("  手机：平台 %s ｜ python %s ｜ %d/%d 通过%s"
              % (remote.get("platform") or "?", remote.get("python") or "?",
                 remote.get("passed", 0), remote.get("passed", 0) + remote.get("failed", 0),
                 "（快速档）" if fast else ""))
    else:
        print("  手机：**未取到**（%s）—— 不拿本机结果顶替" % (remote.get("reason") or "未知"))
    print("  对比：" + " ｜ ".join("%s %d" % (k, v) for k, v in sorted(cmp_["counts"].items())))
    for row in cmp_["rows"]:
        if row["status"] == "一致通过":
            continue
        print("    [%s] %s" % (row["status"], row["name"]))
        print("        本机: %s" % (row["local"] or "(无)"))
        if remote.get("ok"):
            print("        手机: %s" % (row["remote"] or "(无)"))
    print("  说明：「结论不同」多是平台滤镜（如仅 Termux 可用的工具），不等于故障；")
    print("        它现在被列出来是为了**两端状态可比**，不是要你消除差异。")
    print("[ok] 预检完成。想同步：python scripts/xlly_quickstart.py --go")
    # 退出码：只反映真问题（平台滤镜造成的「结论不同」不算失败）
    return 1 if M.needs_attention(cmp_["counts"], local["checks"],
                                  remote.get("ok", False)) else 0


def _fmt_cmd(argv) -> str:
    out = []
    for a in argv:
        out.append('"%s"' % a if (" " in str(a)) else str(a))
    return " ".join(out)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(add_help=True)
    ap.add_argument("--go", action="store_true", help="真执行（默认只预演）")
    ap.add_argument("--only", default="",
                    help="只做某几步：code,data,db（逗号分隔）")
    ap.add_argument("--with-db", action="store_true",
                    help="连 sqlite 行级并库一起做（会要求手机侧 agent 停一下）")
    ap.add_argument("--no-verify", action="store_true", help="不同步后跑手机侧关键套件")
    ap.add_argument("--no-phone-db", action="store_true", help="并库只写回 U盘，不推手机")
    ap.add_argument("--keep-going", action="store_true", help="某步失败也继续后面（默认遇错停）")
    ap.add_argument("--check", action="store_true",
                    help="只做只读预检（本机体检 + 设备 + 两端对比），不同步")
    ap.add_argument("--check-full", action="store_true", help="预检跑全部体检项（默认快速档）")
    ap.add_argument("--check-timeout", type=int, default=300, help="手机侧体检超时（秒）")
    ap.add_argument("--to", default="", help="手机侧仓库目录（透传给 adb 同步）")
    ap.add_argument("--adb", default="", help="adb 可执行文件路径")
    args = ap.parse_args(argv)

    only = [x.strip() for x in args.only.split(",") if x.strip()]
    bad = [x for x in only if x not in ("code", "data", "db", "verify")]
    if bad:
        print("[xx] --only 不认识：%s（可用 code,data,db,verify）" % "、".join(bad))
        return 2

    if args.check:
        return check_only(args)

    print("=" * 68)
    print("XLLY 跨设备一键（%s）" % ("真执行" if args.go else "预演"))
    print("=" * 68)

    # ① 本地体检：规则/同步工具/adb 就绪情况
    ok, detail, fix = preflight()
    print("[%s] 本地体检：%s" % ("ok" if ok else "!!", detail))
    if not ok:
        if fix:
            print("      修法：%s" % fix)
        print("[xx] 本地就不就绪，先修上面这条。")
        return 1

    steps = build_steps(only=only, with_db=args.with_db,
                        verify=not args.no_verify, to=args.to, adb=args.adb,
                        no_phone_db=args.no_phone_db)
    if not steps:
        print("[xx] 没选中任何步骤（检查 --only）。")
        return 2
    if "db" in (only or ["code", "data", "db", "verify"]) and not args.with_db:
        print("[--] 并库默认不做（会要求手机侧 agent 停一下）：要做得显式加 --with-db")

    print("\n计划（%d 步，顺序执行）：" % len(steps))
    for i, s in enumerate(steps, 1):
        print("  %d. %s" % (i, s["title"]))
        print("     %s" % s["why"])
        print("     $ %s" % _fmt_cmd(s["argv"]))

    # ② 设备探测
    dev_ok, dev = probe_device(args.adb)
    if not dev_ok:
        print("\n[--] 设备：%s" % dev)
        if args.go:
            print("[xx] 要真同步必须先插上设备（预演到此结束，计划如上）。")
            return 1
        print("[ok] 预演结束（上面的计划已可在设备插上后直接 --go 执行）。")
        return 0
    print("\n[ok] 设备：%s" % dev)

    if not args.go:
        print("[ok] 预演结束（加 --go 才真执行）。")
        return 0

    # ③ 逐步执行
    failed = []
    print("\n执行：")
    for i, s in enumerate(steps, 1):
        rc, dt, tail = run_step(s, dry=False, adb=args.adb)
        mark = "ok" if rc == 0 else "!!"
        print("  [%s] %d/%d %s（%.1fs，rc=%d）" % (mark, i, len(steps), s["title"], dt, rc))
        if tail:
            for line in tail.splitlines()[-4:]:
                print("        %s" % line[:150])
        if rc != 0:
            failed.append((s["title"], rc))
            if not args.keep_going:
                print("  [xx] 这一步失败，按默认策略停下（要跳过请加 --keep-going）。")
                break

    print("\n" + "=" * 68)
    if failed:
        print("结果：%d 步失败 -> %s" % (len(failed),
                                       "；".join("%s(rc=%d)" % (t, c) for t, c in failed)))
    else:
        print("结果：全部完成")
    print("下一步：")
    print("  · 手机侧若在跑 agent 服务，需重启才用上新代码：")
    print("      adb shell run-as com.termux sh -c 'pkill -f xlly_harness.server.app'")
    print("  · 看成本账本 / 体检：/ledger、/doctor")
    print("=" * 68)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())