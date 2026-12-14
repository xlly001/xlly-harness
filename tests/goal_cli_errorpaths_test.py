# -*- coding: utf-8 -*-
"""用户可见入口的**坏输入**行为：给可读提示，不许抛栈、不许静默、不许穿越。

为什么（2026-10-20）：
  目标模式的取证/观察入口（ledger/verify/export/anchor/timeline/reset）和对应接口，
  新用户第一件事往往就是拿一个**不存在的 run_id** 或**乱码凭据**去试。如果那时候抛栈或
  静默返回空，用户会以为"功能坏了"，而不是"我参数写错了"。

本用例钉住：
  1. 每个 CLI 子命令在坏输入下 **返回字符串、不抛异常**，且带明确引导；
  2. `run_id` 一律被消毒：`../../goal_state` 这类**即使目标文件真实存在**也读不到
     （`run_path` 不许出现目录跳转）；
  3. 对应 HTTP 接口用坏参数也不抛：`ledger` 给 404 + error、`evidence/verify/timeline`
     给 `ok=False` 或空集 + 可读说明；
  4. 空库时的措辞是"还没有"，不是"失败"（不许把正常空状态说成错误）。
"""
import json
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
os.environ["XLLY_DATA"] = tempfile.mkdtemp(prefix="xlly_errp_")

FAILS = []


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + ("" if cond else "  %s" % (detail,)))
    if not cond:
        FAILS.append(name)


def _call(label, fn):
    """调用并断言：返回非空字符串、不抛异常。"""
    try:
        out = fn()
    except Exception as e:                                       # noqa: BLE001
        check("%s 不抛异常" % label, False, "%s: %s" % (type(e).__name__, e))
        return ""
    ok = isinstance(out, str) and bool(out.strip())
    check("%s 返回可读文本" % label, ok, repr(out)[:160])
    return out if ok else ""


def main():
    from xlly_harness.cli import slash_commands as SC
    from xlly_harness.server import routes_mode as M
    from xlly_harness.goal_mode import ledger as L
    from xlly_harness import config

    print("=" * 62)
    print("入口坏输入：可读提示 / 不抛 / 不穿越 / 空状态不叫错")
    print("=" * 62)

    print()
    print("1. CLI 子命令：坏输入不抛、给引导")
    txt = _call("ledger(不存在 run)", lambda: SC._goal_ledger("no-such-run"))
    check("ledger 指出找不到并给下一步", "找不到" in txt and "/goal ledger" in txt,
          txt[:140])
    txt = _call("verify(不存在 run)", lambda: SC._goal_verify("no-such-run"))
    check("verify 说明没有匹配 runlog", "没有匹配的 runlog" in txt, txt[:160])
    txt = _call("export(不存在 run)", lambda: SC._goal_export("no-such-run"))
    check("export 指出找不到 run", "找不到 run" in txt, txt[:140])
    txt = _call("timeline(乱码条数)", lambda: SC._goal_timeline("abc"))
    check("timeline 乱码条数不炸（照常出时间线）", "目标时间线" in txt, txt[:120])
    txt = _call("anchor(check 乱码)", lambda: SC._goal_anchor("check xly1:bad"))
    check("anchor 明确说格式不对", "格式不对" in txt, txt[:160])
    # 注意：不要在这里断言"空状态/空库"的措辞 —— 共享数据根里跑到本用例时库里早就有东西了，
    # 那组断言改到第 4 组用**独立空数据根的子进程**验（顺序无关）。

    print()
    print("2. run_id 消毒：`..` 不许跳出 goal_runs 目录")
    # 造一个**真实存在**的上级文件，确认即使存在也读不到
    target = os.path.join(config.ROOT_DIR, "goal_state.json")
    backup = open(target, "rb").read() if os.path.isfile(target) else None
    try:
        with open(target, "w", encoding="utf-8") as f:
            json.dump({"goal_id": "LEAK", "goal": "不该被读到"}, f, ensure_ascii=False)
        bad_ids = ["../../goal_state", "..\\..\\goal_state", "....//goal_state",
                   "../goal_ledger/runs/../../goal_state"]
        _runs = os.path.abspath(L.runs_dir())
        for rid in bad_ids:
            p = os.path.abspath(L.run_path(rid))
            # 安全性判据不是"字面没有 .."，而是"**路径仍在 goal_runs 目录内**"
            # （实现把 `/` `\` 换成 `_`，`..` 字面保留但已无跳转能力）
            check("run_path 仍落在 goal_runs 内：%r" % rid,
                  os.path.dirname(p) == _runs, p)
            check("run_path 文件名不含路径分隔符：%r" % rid,
                  os.sep not in os.path.basename(p)
                  and "/" not in os.path.basename(p), p)
            check("非法 run_id 读不到内容：%r" % rid, not L.load_run(rid),
                  L.load_run(rid))
    finally:
        if backup is not None:
            with open(target, "wb") as f:
                f.write(backup)
        else:
            try:
                os.unlink(target)
            except OSError:
                pass

    print()
    print("3. HTTP 接口：坏参数不抛，且语义正确")
    try:
        r = M.ledger("no-such-run")
        ok = isinstance(r, tuple) and isinstance(r[0], dict) and int(r[1]) == 404
        check("API ledger 不存在 -> 404 + error", ok, r)
    except Exception as e:                                       # noqa: BLE001
        check("API ledger 不存在 -> 404 + error", False, "%s: %s" % (type(e).__name__, e))
    try:
        r = M.evidence("no-such-run")
        check("API evidence 不存在 -> ok=False + reason",
              isinstance(r, dict) and r.get("ok") is False and r.get("reason"), r)
    except Exception as e:                                       # noqa: BLE001
        check("API evidence 不存在 -> ok=False + reason", False, str(e))
    try:
        r = M.verify_runlog("no-such-run", "5", "")
        check("API verify 不存在 run -> count=0 且不抛",
              isinstance(r, dict) and int(r.get("count") or 0) == 0, r)
        check("API verify 仍给出账本链结论（不因过滤而空转）",
              isinstance(r.get("ledger_chain"), dict), r.get("ledger_chain"))
    except Exception as e:                                       # noqa: BLE001
        check("API verify 不存在 run -> count=0 且不抛", False, str(e))
    try:
        r = M.timeline("abc")
        check("API timeline 乱码 limit -> 仍返回 dict",
              isinstance(r, dict) and r.get("ok") is True, r)
    except Exception as e:                                       # noqa: BLE001
        check("API timeline 乱码 limit -> 仍返回 dict", False, str(e))

    print()
    print("4. 空库措辞（不许把「正常空」说成「出错」）")
    # [2026-10-20 修·顺序无关] 这一组必须验"**空库**时的措辞"，但在 run_quick 的共享数据根里
    # 跑到本用例时，前面上百个套件早已留下 run 账本 / runlog / goal_state —— 原来在本进程里
    # 直接调 CLI 断言"还没有…"，整套跑就红、单跑就绿（我自己造的同类坑，见 §103/§110）。
    # 做法：**起一个子进程 + 自己的空数据根**，验的才是"空库"这个词本身的行为。
    import subprocess
    _fresh = tempfile.mkdtemp(prefix="xlly_errp_empty_")
    _env = dict(os.environ)
    _env["XLLY_DATA"] = _fresh
    _env.setdefault("PYTHONUTF8", "1")
    _env.setdefault("PYTHONIOENCODING", "utf-8")
    _code = (
        "from xlly_harness.cli import slash_commands as SC\n"
        "print(SC._goal_ledger(''))\nprint('<<<>>')\n"
        "print(SC._goal_verify(''))\nprint('<<<>>')\n"
        "print(SC._goal_status(''))\nprint('<<<>>')\n"
        "print(SC._goal_export('00000000-000000-00000000'))\n"
    )
    try:
        p = subprocess.run([sys.executable, "-X", "utf8", "-c", _code],
                           cwd=ROOT, env=_env, capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=120)
        out = p.stdout or ""
        err = p.stderr or ""
        check("空库子进程正常退出（无异常）", p.returncode == 0,
              (p.returncode, err[-300:]))
        check("空账本说「还没有任何 run 账本」",
              "还没有任何 run 账本" in out, out[:200])
        check("空 runlog 说「没有匹配的 runlog」", "没有匹配的 runlog" in out, out[:300])
        check("空目标说「还没有目标」", "还没有目标" in out, out[:400])
        check("空库 export 仍是「找不到 run」而非异常",
              "找不到 run" in out, out[-300:])
    finally:
        import shutil
        shutil.rmtree(_fresh, ignore_errors=True)

    print()
    print("=" * 62)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "; ".join(FAILS)))
        return 1
    print("入口坏输入测试全部通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())
