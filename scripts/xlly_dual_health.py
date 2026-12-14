#!/usr/bin/env python3
# -*- coding: utf-8 -*-
r"""双机体检：同一套行为自检在两台设备各跑一遍，并把结论并排摆出来。

用户口径：**XLLY 是跨设备快速使用 agent** —— 换设备不只是"文件有没有同步过去"，
更是"那台设备的 harness 状态是不是也正常"。这个脚本把两端的 `health.run_all()`
（13 项行为自检）拉齐对比：

    python scripts/xlly_dual_health.py              # 本机 + 手机（自动配 adb 模板）
    python scripts/xlly_dual_health.py --local-only # 只跑本机
    python scripts/xlly_dual_health.py --json       # 机器可读
    python scripts/xlly_dual_health.py --repo /data/data/com.termux/files/home/xlly-agent

设计原则：
  · 体检是**只读/自检**性质，不调模型、不花钱（真跑零成本）；
  · 手机侧脚本推上去跑，用 **哨兵行 + JSON** 回来（输出里混了别的行也能可靠解析）；
  · 拿不到手机侧结果就**如实说"未取到"并给原因**，绝不用本机结果顶替（不假装两端一致）；
  · 两端结论不同时逐项列出（尤其"平台滤镜"造成的工具可用性差异，属预期）。
"""
import argparse
import io
import json
import os
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

SENTINEL = "XLLY-DUAL-HEALTH:"
REMOTE_SCRIPT_NAME = "xlly_dual_health_remote.py"
DEFAULT_REPO = "/data/data/com.termux/files/home/xlly-agent"

REMOTE_SRC = r'''# -*- coding: utf-8 -*-
import json, os, sys
FAST = __FAST__
repo = os.environ.get("XLLY_REPO") or os.path.join(os.path.expanduser("~"), "xlly-agent")
os.chdir(repo); sys.path.insert(0, repo)
from xlly_harness.tools import ensure_loaded
try:
    ensure_loaded()
except Exception:
    pass
from xlly_harness import health
_names = health.FAST_CHECKS if FAST else None
passed, failed, results = health.run_all(names=_names)
try:
    from xlly_harness import platforms as _P
    _plat = str(_P.current_platform_name())
except Exception:
    _plat = "?"
print("__SENTINEL__" + json.dumps({
    "passed": passed, "failed": len(failed), "platform": _plat,
    "python": ".".join(str(x) for x in sys.version_info[:3]), "repo": repo,
    "checks": [{"name": r["name"], "ok": r["ok"], "detail": r["detail"],
                "fix": r.get("fix", "")} for r in results]}, ensure_ascii=False))
'''


def local_report(fast: bool = False) -> dict:
    """本机体检（工具先加载，避免"注册表为空"的假失败）。fast=True 只跑关键几项。"""
    try:
        from xlly_harness.tools import ensure_loaded
        ensure_loaded()
    except Exception:                                            # noqa: BLE001
        pass
    from xlly_harness import health
    buf, old = io.StringIO(), sys.stdout
    sys.stdout = buf                    # 体检里若有打印，先兜住，别污染 JSON
    try:
        passed, failed, results = health.run_all(
            names=health.FAST_CHECKS if fast else None)
    finally:
        sys.stdout = old
    return {"side": "local", "fast": bool(fast), "passed": passed, "failed": len(failed),
            "platform": _platform_name(), "python": ".".join(str(x) for x in sys.version_info[:3]),
            "repo": ROOT,
            "checks": [{"name": r["name"], "ok": r["ok"], "detail": r["detail"],
                        "fix": r.get("fix", "")} for r in results],
            "stdout_noise": buf.getvalue()[:400]}


def _platform_name() -> str:
    try:
        from xlly_harness import platforms as _P
        return str(_P.current_platform_name())
    except Exception:                                            # noqa: BLE001
        return "?"


def parse_remote(text) -> dict:
    """从手机侧输出里取哨兵 JSON；取不到返回 None（宁可说"没取到"）。"""
    for line in str(text or "").splitlines():
        line = line.strip()
        if line.startswith(SENTINEL):
            try:
                return json.loads(line[len(SENTINEL):])
            except Exception:                                    # noqa: BLE001
                return None
    return None


def auto_config_remote(adb: str = "", repo: str = DEFAULT_REPO) -> bool:
    """没配 ARCH_PORT_REMOTE_CMD 时自动按 adb 配好（跨设备体检开箱可用）。"""
    from xlly_harness import config
    if str(getattr(config, "ARCH_PORT_REMOTE_CMD", "") or "").strip() and not adb:
        return True
    if not adb:
        try:
            from xlly_harness import health
            adb = health._find_adb()
        except Exception:                                        # noqa: BLE001
            adb = ""
    if not adb:
        return False
    config.ARCH_PORT_REMOTE_CMD = json.dumps(
        [adb, "shell", "run-as", "com.termux", "sh", "-c", "{cmd_shq}"])
    config.ARCH_PORT_REMOTE_PRELUDE = (
        "export HOME=/data/data/com.termux/files/home; "
        "export PATH=/data/data/com.termux/files/usr/bin:/system/bin; cd %s;" % repo)
    return True


def remote_report(adb: str = "", repo: str = DEFAULT_REPO, timeout: int = 300,
                  fast: bool = False) -> dict:
    """在手机上跑同一套自检；任何一步不成就如实报未取到 + 原因。"""
    out = {"side": "remote", "ok": False, "reason": "", "repo": repo,
           "checks": [], "platform": "", "python": "", "passed": 0, "failed": 0}
    if not auto_config_remote(adb, repo):
        out["reason"] = "找不到 adb 或未配置远端模板（可用 --adb 指定）"
        return out
    from xlly_harness.arch.port import remote_runner
    runner, why = remote_runner(None)
    if runner is None:
        out["reason"] = "没有远端执行器：%s" % why
        return out
    try:
        import tempfile
        tmp = tempfile.mkdtemp(prefix="dual-health-")
        local_py = os.path.join(tmp, REMOTE_SCRIPT_NAME)
        with io.open(local_py, "w", encoding="utf-8", newline="\n") as f:
            f.write(REMOTE_SRC.replace("__SENTINEL__", SENTINEL)
                    .replace("__FAST__", "True" if fast else "False"))
        from xlly_harness import config
        adb_exe = ""
        try:
            tmpl = json.loads(str(config.ARCH_PORT_REMOTE_CMD))
            adb_exe = tmpl[0]
        except Exception:                                        # noqa: BLE001
            adb_exe = ""
        if adb_exe:                       # 把脚本推上去（run-as 能读 /data/local/tmp 的 644 文件）
            remote_tmp = "/data/local/tmp/" + REMOTE_SCRIPT_NAME
            subprocess.run([adb_exe, "push", local_py, remote_tmp],
                           capture_output=True, timeout=120)
            subprocess.run([adb_exe, "shell", "chmod 644 " + remote_tmp],
                           capture_output=True, timeout=120)
        t0 = time.time()
        r = runner(["python3", "/data/local/tmp/" + REMOTE_SCRIPT_NAME]) or {}
        out["elapsed"] = round(time.time() - t0, 1)
        data = parse_remote(r.get("stdout"))
        if data is None:
            tail = " / ".join((str(r.get("stdout") or "") + str(r.get("stderr") or "")
                               + str(r.get("error") or "")).splitlines()[-2:])
            out["reason"] = "未取到手机侧结果（rc=%s）：%s" % (r.get("rc"), tail[:200])
            return out
        out.update({"ok": True, "passed": data.get("passed", 0),
                    "failed": data.get("failed", 0),
                    "platform": data.get("platform") or "",
                    "python": data.get("python") or "",
                    "repo": data.get("repo") or out.get("repo") or "",
                    "checks": data.get("checks") or []})
    except Exception as e:                                       # noqa: BLE001
        out["reason"] = "跑手机侧体检失败：%s: %s" % (type(e).__name__, e)
    return out


def needs_attention(counts: dict, local_checks=None, remote_ok: bool = True) -> bool:
    """退出码只反映**真问题**。

    「结论不同」多是平台滤镜（仅 Termux 可用的工具等），不是故障 —— 把它算成失败，
    预检就会永远报警、也就没人看了。所以：一致失败/仅本机/仅远端/本机失败/手机未取到
    才算需要关注。
    """
    c = counts or {}
    if any(not x.get("ok") for x in (local_checks or [])):
        return True
    if not remote_ok:
        return True
    return bool(c.get("一致失败") or c.get("仅本机") or c.get("仅远端"))


def compare(local: dict, remote: dict) -> dict:
    """逐项比对。状态：一致通过 / 一致失败 / 结论不同 / 仅本机 / 仅远端。"""
    lmap = {c["name"]: c for c in (local.get("checks") or [])}
    rmap = {c["name"]: c for c in (remote.get("checks") or [])}
    rows = []
    for name in list(lmap) + [n for n in rmap if n not in lmap]:
        l, r = lmap.get(name), rmap.get(name)
        if l and not r:
            status = "仅本机"
        elif r and not l:
            status = "仅远端"
        elif l["ok"] and r["ok"]:
            status = "一致通过"
        elif not l["ok"] and not r["ok"]:
            status = "一致失败"
        else:
            status = "结论不同"
        rows.append({"name": name, "status": status,
                     "local": (l or {}).get("detail", "")[:150],
                     "remote": (r or {}).get("detail", "")[:150],
                     "local_ok": (l or {}).get("ok"), "remote_ok": (r or {}).get("ok")})
    counts = {}
    for x in rows:
        counts[x["status"]] = counts.get(x["status"], 0) + 1
    return {"rows": rows, "counts": counts,
            "remote_available": bool(remote.get("ok")),
            "remote_reason": remote.get("reason", "")}


def render(rep: dict) -> str:
    loc, rem, cmp_ = rep["local"], rep["remote"], rep["compare"]
    out = ["双机体检（同一套行为自检，两端各跑一遍%s）"
           % ("·快速档" if (loc.get("fast") or rem.get("fast")) else "")]
    out.append("  本机：平台 %s ｜ python %s ｜ %s ｜ %d/%d 通过"
               % (loc["platform"], loc["python"], loc["repo"],
                  loc["passed"], loc["passed"] + loc["failed"]))
    if rem.get("ok"):
        out.append("  手机：平台 %s ｜ python %s ｜ %s ｜ %d/%d 通过（耗时 %ss）"
                   % (rem.get("platform") or "-", rem.get("python") or "-", rem["repo"],
                      rem.get("passed", 0), rem.get("passed", 0) + rem.get("failed", 0),
                      rem.get("elapsed", "-")))
    else:
        out.append("  手机：**未取到**（%s）—— 不拿本机结果顶替" % (rem.get("reason") or "未知原因"))
    out.append("")
    out.append("逐项：")
    for row in cmp_["rows"]:
        mark = {"一致通过": "=", "一致失败": "!!", "结论不同": "≠", "仅本机": "-", "仅远端": "+"}[row["status"]]
        out.append("  [%s] %-14s %s" % (mark, row["name"], row["status"]))
        out.append("        本机: %s" % (row["local"] or "(无)"))
        if rem.get("ok"):
            out.append("        手机: %s" % (row["remote"] or "(无)"))
    out.append("")
    out.append("汇总：" + " ｜ ".join("%s %d" % (k, v) for k, v in sorted(cmp_["counts"].items())))
    out.append("说明：")
    out.append("  · 「结论不同」不一定是故障 —— 平台滤镜（如仅 Termux 可用的工具）会让某些项"
               "在两端本就不同；要看的是**同一平台是否比上次更差**。")
    out.append("  · 手机侧体检跑在它自己的环境里（读它自己的 data 目录），不调模型、不花钱。")
    return "\n".join(out)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(add_help=True)
    ap.add_argument("--local-only", action="store_true", help="只跑本机")
    ap.add_argument("--adb", default="", help="adb 路径（默认自动找）")
    ap.add_argument("--repo", default=DEFAULT_REPO, help="手机侧仓库目录")
    ap.add_argument("--json", action="store_true", help="输出 JSON")
    ap.add_argument("--timeout", type=int, default=300, help="手机侧体检超时（秒）")
    ap.add_argument("--fast", action="store_true",
                    help="只跑关键几项（注册表/配置/模型出口/上下文计量/跨设备就绪）")
    # 退出码语义：真问题才非零；「结论不同」（平台滤镜）不算失败
    args = ap.parse_args(argv)

    local = local_report(fast=args.fast)
    if args.local_only:
        rep = {"local": local, "remote": {"side": "remote", "ok": False,
                                         "reason": "按 --local-only 跳过"},
               "compare": compare(local, {"checks": []})}
    else:
        remote = remote_report(args.adb, args.repo, args.timeout, fast=args.fast)
        rep = {"local": local, "remote": remote, "compare": compare(local, remote)}
    if args.json:
        print(json.dumps(rep, ensure_ascii=False, indent=2))
    else:
        print(render(rep))
    # 退出码：只反映真问题（见 needs_attention 的说明）；「结论不同」不视为失败
    return 1 if needs_attention(rep["compare"]["counts"], local["checks"],
                                rep["remote"].get("ok", False)) else 0


if __name__ == "__main__":
    sys.exit(main())