# -*- coding: utf-8 -*-
r"""从机轮询器（pull 模式）：主连不到我的时候，我自己去主那里领活。

为什么需要它 —— 主人的口径是「一个主 agent，在设置里加设备就能用」：
  · 常见情况：主的到从机网络可达（同内网 / 从机有公网 IP）-> 主直接 push，从机什么都不用配；
  · 另一种情况：**只有主有 IP**（从机在 NAT 后面）-> 主连不到从机，
    这时从机跑这个轮询器，定期去主那里取活、跑完把结果回传。

用法（在从机那一台）：
    python scripts/xlly_lang_poll.py 主IP:8765 [--once]
    python scripts/xlly_lang_poll.py 主IP:8765 --interval 10     # 旧行为（不等、定期问）
    python scripts/xlly_lang_poll.py 主IP:8765 --wait 25         # 指定长轮询等待秒数

口径：
  · [v2 M6] 默认**长轮询**（设计稿 §5.6.3）：wait=配置 `[agents] max_wait`（默认 25），
    有活即回、超时再问 —— 把拉取延迟从"一个轮询周期"降到"有活就拿到"；
    显式给 `--interval` = 旧行为（wait=0、每 N 秒问一次）；旧主不认 wait 时自动退避；
  · 两端 `[agents] token` 必须一致（不然 401）；
  · 主那边的白名单照旧生效（从机名字要在主的 agents 组里，fetch 才拿得到活）；
  · 领到的活还是走正常的一轮 agent（审批/权限门不变），不给自己开后门；
  · 结果回传后落在主的队列里，主用 `/agents results` 看。
"""
from __future__ import annotations

import argparse
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="agent's lang 从机轮询器（pull 模式）")
    ap.add_argument("master", help="主的地址：主机[:端口]（默认端口 8765）")
    ap.add_argument("--interval", type=int, default=None,
                    help="兼容路径：给这个值=不等（wait=0）、每 N 秒问一次（旧行为）")
    ap.add_argument("--wait", type=int, default=None,
                    help="长轮询等待秒数（有活即回）；缺省=用配置 AGENTS_LANG_MAX_WAIT")
    ap.add_argument("--once", action="store_true", help="只跑一轮（测试用）")
    ap.add_argument("--limit", type=int, default=3, help="一次最多领几件")
    args = ap.parse_args(argv)

    from xlly_harness import config_loader as CL, config as C
    C.apply(CL.load())
    from xlly_harness.agents_lang import registry as R
    from xlly_harness.agents_lang import service as S
    from xlly_harness.agents_lang import transport as T
    from xlly_harness.agents_lang import protocol as P

    # [v2 M6] 长轮询口径（设计稿 §5.6.3）：默认 wait=AGENTS_LANG_MAX_WAIT（有活即回，
    # 把拉取延迟从一个轮询周期降到"有活就拿到"）；显式 --interval = 旧行为（wait=0）。
    try:
        _max_wait = int(getattr(C, "AGENTS_LANG_MAX_WAIT", 25) or 0)
    except (TypeError, ValueError):
        _max_wait = 25
    if args.wait is not None:
        wait = max(0, int(args.wait))
    elif args.interval is not None:
        wait = 0
    else:
        wait = _max_wait

    # [测试钩子] 自动化测试里不调真模型：XLLY_LANG_TEST=1 时用桩执行器。
    # [v2 M7] 两个配套旋钮（设计稿 §8.2 真机清单用，零模型花费）：
    #   XLLY_LANG_TEST_SLEEP=<秒>        桩里先睡再完成（租约/取消/进度场景）
    #   XLLY_LANG_TEST_COUNT_FILE=<路径>  每次**完成**追加一行（验重投/幂等计数）
    if os.environ.get("XLLY_LANG_TEST"):
        import time as _time

        def _stub(t):
            _s = 0.0
            try:
                _s = float(os.environ.get("XLLY_LANG_TEST_SLEEP") or 0)
            except (TypeError, ValueError):
                _s = 0.0
            if _s > 0:
                _time.sleep(_s)
            _out = "[桩·%s] 收到并完成：%s" % (R.self_name(), str(t)[:80])
            _cf = str(os.environ.get("XLLY_LANG_TEST_COUNT_FILE") or "")
            if _cf:
                try:
                    with open(_cf, "a", encoding="utf-8") as _f:
                        _f.write("%s\t%s\n" % (_time.strftime("%H:%M:%S"),
                                               str(t)[:60].replace("\n", " ")))
                except Exception:                                # noqa: BLE001
                    pass
            return _out

        S._default_runner = _stub

    try:
        me = R.parse_target(args.master)
    except ValueError as e:
        print("[!!] 主的地址看不懂：%s" % e, file=sys.stderr)
        return 2
    if not P.secret():
        print("[!!] 没配群口令：设 config 的 [agents] token，或环境变量 XLLY_AGENTS_TOKEN",
              file=sys.stderr)
        return 2

    # 地址可能自带端口（[v6]:443），所以只拼一次（实测踩过 ...:443:443）
    _addr = (me["host"] if (":" in me["host"].rsplit("]", 1)[-1])
             else "%s:%s" % (me["host"], me["port"]))
    if wait > 0:
        print("[i] 我是 %s（%s）｜ 主 %s ｜ 长轮询 wait=%ss（有活即回）"
              % (R.self_name(), S.role(), _addr, wait))
    else:
        print("[i] 我是 %s（%s）｜ 主 %s ｜ 每 %ss 问一次"
              % (R.self_name(), S.role(), _addr, args.interval or 10))
    while True:
        _t0 = time.time()
        r = T.fetch_tasks(me, limit=args.limit, wait=wait)
        if not r.get("ok"):
            print("[..] 取活失败：%s" % r.get("error"))
        else:
            tasks = r.get("tasks") or []
            cancels = set(str(x) for x in (r.get("cancels") or []))
            if tasks:
                print("[+] 领到 %d 件活" % len(tasks))
            for t in tasks:
                tid = str(t.get("id") or "")
                if tid in cancels:
                    # [v2 M1] 开工前就知道这活被取消了：不跑，回一条 cancelled（幂等）
                    print("    - %s: 已被取消（未开工）" % tid)
                    pr = T.post_result(me, tid, "（未开工即收到取消，没有执行）",
                                       status="cancelled")
                    print("      回传：%s" % ("ok" if pr.get("ok") else pr.get("error")))
                    continue
                print("    - %s: %s" % (tid, str(t.get("text"))[:70]))
                # [v2 M1] run_pull_task：跑的过程中会按 CANCEL_POLL_INTERVAL
                # 去问主"还要不要继续"；重复领到同一件活走 done 存档不重跑
                res = S.run_pull_task(t.get("text") or "", me, tid)
                print("      -> %s（%ss）" % (res.get("status"), res.get("seconds")))
                pr = T.post_result(me, tid, res.get("text") or "",
                                   status=res.get("status") or "done")
                print("      回传：%s" % ("ok" if pr.get("ok") else pr.get("error")))
                R.push_inbox({"ts": R._now_str(), "kind": "pull-task", "from": t.get("to", ""),
                              "task_id": tid, "text": str(res.get("text"))[:4000],
                              "status": res.get("status")})
        if args.once:
            return 0
        if wait > 0:
            # 长轮询：正常时服务端会等到有活/超时才回。若回得太快（旧主不认 wait、
            # 或出错），睡 1 秒退避，别把旧主问成热循环。
            if (time.time() - _t0) < 0.5:
                time.sleep(1.0)
        else:
            time.sleep(max(1, int(args.interval if args.interval is not None else 10)))


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        print("\n[ok] 停了")
