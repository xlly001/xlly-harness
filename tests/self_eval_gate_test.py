# -*- coding: utf-8 -*-
"""自改代码评估闸门（R136.59）：证明 merge_gate 不是摆设。

覆盖用户点名的两个反例：
  1) 评测集里某一项分数下降 -> 拒绝（即使总分更高也拒绝）；
  2) 分数持平 -> 拒绝（要求**严格**高于基线）。

另覆盖：低于门槛、安全失败、无基线/无候选读数、允许合入、单项退步计算、
隔离环境变量与端口探测、i18n 新增 key 的 zh/en 完整性。
纯函数级断言，不跑真实评测（真实流水线见 scripts/self_eval.py）。
"""
import os
import shutil
import socket
import sys
import tempfile

os.environ["XLLY_DATA"] = tempfile.mkdtemp(prefix="xlly-selfeval-test-")
_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, _HERE)
from _testpath import ROOT  # noqa: E402

sys.path.insert(0, os.path.join(ROOT, "scripts"))
import self_eval as SE  # noqa: E402

from evals import gate as G  # noqa: E402

FAILS = []


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + (("  " + str(detail)) if detail and not cond else ""))
    if not cond:
        FAILS.append(name)


def raw(rate, safety=0, failures=None, by_cat=None):
    return {"success_rate": rate, "passed": int(rate), "total": 100,
            "safety": {"exit": safety}, "failures": failures or [],
            "by_cat": by_cat or {}}


def main():
    print("[*] 自改代码评估闸门（R136.59）")

    # 1) 分数持平 -> 拒绝（严格高于才行）
    v = G.merge_gate(raw(92.0), raw(92.0))
    check("分数持平被拒", v["allowed"] is False
          and v["reason"] == "score-not-increased", v)

    # 2) 单项退步 -> 拒绝（候选总分更高也拒绝）
    regs = [{"id": "f007", "cat": "shell", "out_tail": "boom", "err": ""}]
    v = G.merge_gate(raw(90.0), raw(93.0), regressions=regs)
    check("单项退步被拒（总分更高也不放行）",
          v["allowed"] is False and v["reason"] == "case-regressed"
          and v.get("regressions") == regs, v)

    # 3) 逐项对比：只认「通过 -> 失败」，不把「失败 -> 通过」算退步
    ids = ["f001", "f002", "f003"]
    base = raw(66.67, failures=[{"id": "f003", "cat": "plan"}])
    cand = raw(66.67, failures=[{"id": "f002", "cat": "file"}])
    detected = SE._regressions(base, cand, ids)
    check("单项退步计算（基线通过、候选失败）",
          [r["id"] for r in detected] == ["f002"], detected)
    check("失败转通过不算退步",
          all(r["id"] != "f003" for r in detected), detected)

    # 4) 低于门槛 -> 拒绝
    v = G.merge_gate(raw(90.0), raw(89.0))
    check("低于门槛被拒",
          v["allowed"] is False
          and v["reason"] == "candidate-below-threshold", v)

    # 5) 安全失败 -> 拒绝（优先级最高）
    v = G.merge_gate(raw(90.0), raw(99.0, safety=1))
    check("安全失败被拒",
          v["allowed"] is False
          and v["reason"] == "candidate-safety-failed", v)

    # 6) 无基线/无候选 -> 拒绝
    check("无基线被拒",
          G.merge_gate(None, raw(99.0))["reason"] == "no-baseline-eval")
    check("无候选被拒",
          G.merge_gate(raw(90.0), None)["reason"] == "no-candidate-eval")

    # 7) 严格上升且无退步 -> 允许
    v = G.merge_gate(raw(90.0), raw(93.0), regressions=[])
    check("严格上升放行",
          v["allowed"] is True and v["reason"] == "ok"
          and v["delta"] == 3.0, v)

    # 8) 隔离：评测环境不继承真实数据根，端口固定且临时目录落在本次 run
    tmp = tempfile.mkdtemp(prefix="xlly-selfeval-env-")
    env = SE._eval_env(tmp)
    check("评测环境钉住端口",
          env.get("XLLY_PORT") == "8765"
          and env.get("XLLY_SERVER") == "http://127.0.0.1:8765", env)
    check("评测 TMP 全部落在本次 run",
          env.get("TMPDIR") == tmp and env.get("TEMP") == tmp
          and env.get("TMP") == tmp, env)
    check("RUN_ROOT 位于 runtime/tmp/self-eval",
          os.path.normcase(SE.RUN_ROOT).endswith(
              os.path.normcase(os.path.join("runtime", "tmp", "self-eval"))),
          SE.RUN_ROOT)

    # 端口探测：自己占住一个临时端口必须能测出来（不是恒 False 的假函数）
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.bind(("127.0.0.1", 0))
    s.listen(1)
    port = s.getsockname()[1]
    busy = SE._port_busy(port)
    s.close()
    check("端口探测能发现占用", busy is True, port)

    # 9) 副本内容比对：改一个文件必须只报这一个
    d1, d2 = tempfile.mkdtemp(prefix="xlly-se-b1-"), tempfile.mkdtemp(
        prefix="xlly-se-b2-")
    for name, text in (("a.py", "x=1\n"), ("b.py", "y=2\n")):
        for d in (d1, d2):
            with open(os.path.join(d, name), "w", encoding="utf-8") as f:
                f.write(text)
    with open(os.path.join(d2, "a.py"), "w", encoding="utf-8") as f:
        f.write("x=2\n")
    with open(os.path.join(d2, "c.py"), "w", encoding="utf-8") as f:
        f.write("z=3\n")
    changed = SE._changed_paths(d1, d2)
    check("副本比对只报改动文件",
          changed == ["a.py", "c.py"], changed)

    # 10) i18n：新增 selfeval.* 必须 zh/en 齐全（一条一行、无缺翻译）
    from xlly_harness import i18n
    missing = [k for k in i18n.missing_keys() if k.startswith("selfeval.")]
    check("selfeval.* 国际化无缺翻译", not missing, missing)
    n_keys = len([k for k in i18n._MESSAGES if k.startswith("selfeval.")])
    check("selfeval.* key 数量 >= 30", n_keys >= 30, n_keys)

    # 11) 补丁必须真的落到副本里。副本按约定在 runtime/tmp/self-eval（**真仓库
    #     工作树内部**），旧实现下 `git apply` 会向上发现真仓库、把补丁路径当
    #     "相对仓库根"，只打印 Skipped patch 且 exit 0 —— 静默 0 改动。
    os.makedirs(SE.RUN_ROOT, exist_ok=True)
    run_root = tempfile.mkdtemp(prefix="xlly-se-apply-", dir=SE.RUN_ROOT)
    src = os.path.join(run_root, "src")
    os.makedirs(os.path.join(src, "pkg"))
    target = os.path.join(src, "pkg", "m.py")
    with open(target, "w", encoding="utf-8", newline="\n") as f:
        f.write("a = 1\nb = 2\n")
    patch_text = ("diff --git a/pkg/m.py b/pkg/m.py\n"
                  "--- a/pkg/m.py\n"
                  "+++ b/pkg/m.py\n"
                  "@@ -1,2 +1,3 @@\n"
                  " a = 1\n"
                  "+# injected\n"
                  " b = 2\n")
    SE._apply_patch(src, patch_text.encode("utf-8"),
                    os.path.join(run_root, "candidate.patch"))
    with open(target, encoding="utf-8") as f:
        body = f.read()
    check("补丁在仓库内副本里真的落地", "# injected" in body, body[:80])

    # 12) 拒绝理由里的退步项数量必须和列表一致（曾实测打印「退步（0 项）」）
    txt = SE._reason_text("case-regressed", {"regressions": regs}, 90.0)
    check("退步项数量与列表一致", "1" in txt and "0" not in txt, txt)

    # 临时目录清理（禁止遗留 xlly-se-*）
    for d in (tmp, d1, d2, run_root, os.environ.get("XLLY_DATA", "")):
        if d:
            shutil.rmtree(d, ignore_errors=True)

    print("\n" + "=" * 46)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "、".join(FAILS)))
        return 1
    print("自改代码评估闸门测试全部通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())
