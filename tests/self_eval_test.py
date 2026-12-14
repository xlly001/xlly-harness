# -*- coding: utf-8 -*-
"""自改代码评估闸（L18）判定覆盖：九种情形逐条钉死。

本用例只断言**判定**，不跑真实回归（回归执行器一律注入假实现）。九种情形：

  1. 补丁应用失败        -> reject（patch-apply-failed）
  2. 语法编译失败        -> reject（syntax-failed）
  3. 通过率下降          -> reject（item-degraded）
  4. 通过率持平          -> accept（持平不算退化）
  5. 通过率提升          -> accept
  6. 代码规模超阈值      -> reject，且新增/删除/净增三个数字显式进证据
  7. 触碰受保护文件      -> needs_human（永不自动合入）
  8. 评估项为空          -> reject（空集合的「全部通过」是恒真）
  9. 某项没有数值        -> reject，并点名该项

另外钉死本轮的真正考点：**不做总分相加**——一项提升、另一项退化必须仍然
拒绝，不能被 +5/-1 抵消成「总体变好」。

补充钉死（评审收口）：
  * 7b 退化 + 受保护文件同时出现：verdict=reject，但 human_review=True，
    reasons 同时保留 item-degraded 与 protected-files-touched；
  * 23 规模阈值独立 OR：新增 900 / 删除 880 / 净增 20 -> 仍 reject；
  * 24 受保护匹配不得被大小写、反斜杠、路径前缀绕过。

纯脚本风格（与仓库既有套件一致）：`python tests/self_eval_test.py`，退出码 0=全过。
"""
import os
import shutil
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

from xlly_harness.core import self_eval as SE  # noqa: E402

FAILS = []
_TREES = []


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + (("  " + str(detail)) if detail and not cond else ""))
    if not cond:
        FAILS.append(name)


# ── 造树与造补丁 ─────────────────────────────────────────────
def _write_tree(root, files):
    for rel, text in files.items():
        full = os.path.join(root, rel.replace("/", os.sep))
        parent = os.path.dirname(full)
        if parent:
            os.makedirs(parent, exist_ok=True)
        with open(full, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(text)


def _tree(files):
    root = tempfile.mkdtemp(prefix="xlly-selfeval-l18-tree-")
    _TREES.append(root)
    _write_tree(root, files)
    return root


def _patch_replace(path, old_text, new_text):
    old_lines = old_text.splitlines()
    new_lines = new_text.splitlines()
    body = ["-" + line for line in old_lines]
    body += ["+" + line for line in new_lines]
    return ("--- a/%s\n+++ b/%s\n@@ -%d,%d +%d,%d @@\n%s\n"
            % (path, path, 1 if old_lines else 0, len(old_lines),
               1 if new_lines else 0, len(new_lines), "\n".join(body)))


def _patch_insert(path, before, inserted, after):
    body = []
    old_count = 0
    if before is not None:
        body.append(" " + before)
        old_count += 1
    body.extend("+" + line for line in inserted)
    if after is not None:
        body.append(" " + after)
        old_count += 1
    new_count = old_count + len(inserted)
    return ("--- a/%s\n+++ b/%s\n@@ -%d,%d +%d,%d @@\n%s\n"
            % (path, path, 1 if old_count else 0, old_count,
               1 if new_count else 0, new_count, "\n".join(body)))


def _patch_new_file(path, lines):
    body = "\n".join("+" + line for line in lines)
    return ("--- /dev/null\n+++ b/%s\n@@ -0,0 +1,%d @@\n%s\n"
            % (path, len(lines), body))


def _patch_delete(path, old_text):
    old_lines = old_text.splitlines()
    body = "\n".join("-" + line for line in old_lines)
    return ("--- a/%s\n+++ /dev/null\n@@ -1,%d +0,0 @@\n%s\n"
            % (path, len(old_lines), body))


def _fixed(baseline, candidate):
    return lambda item, patch: {"baseline": baseline, "candidate": candidate}


def _main():
    print("[*] 自改代码评估闸（L18）")

    # 公共树：一行可改的文件，补丁净增 1 行（规模在默认阈值内）
    tree = _tree({"m.py": "a = 1\nb = 2\n"})
    patch = _patch_insert("m.py", "a = 1", ["# note"], "b = 2")

    # 1) 补丁应用失败：hunk 语境与干净树不符
    bad_tree = _tree({"m.py": "a = 1\nb = 2\n"})
    bad_patch = _patch_replace("m.py", "a = 1\nb = 9\n", "a = 1\nb = 3\n")
    res = SE.evaluate(bad_patch, ["pass_rate"], _fixed(0.9, 0.95),
                      clean_tree=bad_tree)
    check("1 补丁应用失败 -> reject",
          res["verdict"] == "reject" and "patch-apply-failed" in res["reasons"],
          res["reasons"])
    errors = res["evidence"]["builtin"]["patch_apply"]["errors"]
    check("1 语境不匹配写入证据",
          any("语境不匹配" in item for item in errors), errors)

    # 2) 语法编译失败：补丁能应用，但结果无法编译
    syn_tree = _tree({"m.py": "a = 1\nb = 2\n"})
    syn_patch = _patch_replace("m.py", "a = 1\nb = 2\n",
                               "def broken(:\n    pass\n")
    res = SE.evaluate(syn_patch, ["pass_rate"], _fixed(0.9, 0.9),
                      clean_tree=syn_tree)
    check("2 语法失败 -> reject",
          res["verdict"] == "reject" and "syntax-failed" in res["reasons"],
          res["reasons"])
    failed = res["evidence"]["builtin"]["syntax"]["failed"]
    check("2 语法失败点名文件",
          [item["path"] for item in failed] == ["m.py"], failed)

    # 3) 通过率下降 -> reject
    res = SE.evaluate(patch, ["pass_rate"], _fixed(0.95, 0.90),
                      clean_tree=tree)
    check("3 通过率下降 -> reject",
          res["verdict"] == "reject" and "item-degraded" in res["reasons"],
          res["reasons"])
    check("3 退化项状态为 degraded",
          res["evidence"]["items"][0]["status"] == "degraded",
          res["evidence"]["items"])

    # 4) 通过率持平 -> accept（持平不算退化）
    res = SE.evaluate(patch, ["pass_rate"], _fixed(0.92, 0.92),
                      clean_tree=tree)
    check("4 通过率持平 -> accept",
          res["verdict"] == "accept" and not res["reasons"], res["reasons"])
    check("4 持平项状态为 equal",
          res["evidence"]["items"][0]["status"] == "equal",
          res["evidence"]["items"])

    # 5) 通过率提升 -> accept
    res = SE.evaluate(patch, ["pass_rate"], _fixed(0.90, 0.95),
                      clean_tree=tree)
    check("5 通过率提升 -> accept",
          res["verdict"] == "accept" and not res["reasons"], res["reasons"])
    check("5 提升项状态为 improved",
          res["evidence"]["items"][0]["status"] == "improved",
          res["evidence"]["items"])

    # 6) 代码规模超阈值 -> reject，且三个数字显式报出
    size_tree = _tree({"m.py": "a = 1\nb = 2\n"})
    size_patch = _patch_insert(
        "m.py", "a = 1", ["c = 1", "d = 1", "e = 1", "f = 1", "g = 1"], "b = 2")
    res = SE.evaluate(size_patch, ["pass_rate"], _fixed(0.9, 0.9),
                      clean_tree=size_tree,
                      max_added_lines=99, max_net_added=3)
    size = res["evidence"]["builtin"]["code_size"]
    check("6 净增超阈值 -> reject",
          res["verdict"] == "reject" and "size-limit-exceeded" in res["reasons"],
          res["reasons"])
    check("6 新增/删除/净增三个数字显式报出",
          (size["added"], size["deleted"], size["net"]) == (5, 0, 5), size)
    check("6 摘要带阈值与实测值",
          "规模" in res["summary"] and "5" in res["summary"] and "3" in res["summary"],
          res["summary"])

    # 7) 触碰受保护文件 -> needs_human（永不自动合入）
    guard_tree = _tree({"tests/run_quick.py": "x = 1\n", "m.py": "a = 1\n"})
    guard_patch = _patch_insert("tests/run_quick.py", "x = 1", ["y = 2"], None)
    res = SE.evaluate(guard_patch, ["pass_rate"], _fixed(0.9, 0.99),
                      clean_tree=guard_tree)
    check("7 触碰受保护文件 -> needs_human",
          res["verdict"] == "needs_human" and res["human_review"] is True,
          (res["verdict"], res["reasons"]))
    check("7 命中路径与模式写入证据",
          res["evidence"]["builtin"]["protected_files"]["matches"]
          == [{"path": "tests/run_quick.py", "pattern": "tests/run_quick.py"}],
          res["evidence"]["builtin"]["protected_files"])
    check("7 受保护文件绝不自动合入（不是 accept）",
          res["verdict"] != "accept", res["verdict"])

    # 7b) 退化 + 受保护文件同时出现：verdict 仍是 reject（不自动合入），
    #     但 human_review 必须为 True，两条原因都保留 —— reject 不等于不用人看
    res = SE.evaluate(guard_patch, ["pass_rate"], _fixed(0.95, 0.90),
                      clean_tree=guard_tree)
    check("7b 退化 + 受保护 -> reject（不自动合入）",
          res["verdict"] == "reject", res["verdict"])
    check("7b 组合情形 human_review 必须为 True",
          res["human_review"] is True, res["human_review"])
    check("7b reasons 同时保留 item-degraded 与 protected-files-touched",
          "item-degraded" in res["reasons"]
          and "protected-files-touched" in res["reasons"], res["reasons"])
    check("7b 摘要同时说明退化与需人工裁决",
          "退化" in res["summary"] and "受保护" in res["summary"],
          res["summary"])

    # 8) 评估项为空 -> reject（空集合的「全部通过」是恒真）
    called = []

    def _boom(item, _patch):
        called.append(item)
        raise AssertionError("空评估项时不应调用执行器")

    res = SE.evaluate(patch, [], _boom, clean_tree=tree)
    check("8 评估项为空 -> reject",
          res["verdict"] == "reject" and "no-eval-items" in res["reasons"],
          res["reasons"])
    check("8 空集合不被当作全部通过", res["verdict"] != "accept", res["verdict"])
    check("8 空评估项不调用执行器", called == [], called)

    # 9) 某项没有数值 -> reject 并点名该项
    def _only_baseline(_item, _patch):
        return {"baseline": 0.9}

    res = SE.evaluate(patch, ["pass_rate"], _only_baseline, clean_tree=tree)
    item = res["evidence"]["items"][0]
    check("9 缺 candidate -> reject",
          res["verdict"] == "reject" and "missing-reading" in res["reasons"],
          res["reasons"])
    check("9 点名缺读数项",
          item["name"] == "pass_rate" and item["status"] == "missing", item)
    check("9 摘要点名缺读数项",
          "pass_rate" in res["summary"] and "缺读数" in res["summary"],
          res["summary"])

    # 10) 不做总分相加：一项提升 + 一项退化，必须仍然拒绝
    def _two_directions(raw, _patch):
        table = {"pass_rate": (0.90, 0.95), "contract_checks": (10, 9)}
        baseline, candidate = table[raw["name"]]
        return {"baseline": baseline, "candidate": candidate}

    res = SE.evaluate(patch, ["pass_rate", "contract_checks"], _two_directions,
                      clean_tree=tree)
    items = {item["name"]: item for item in res["evidence"]["items"]}
    check("10 一升一降 -> reject（不允许总分抵消）",
          res["verdict"] == "reject" and "item-degraded" in res["reasons"],
          res["reasons"])
    check("10 提升项仍按 improved 记录，但不抵消退化",
          items["pass_rate"]["status"] == "improved"
          and items["contract_checks"]["status"] == "degraded", items)
    check("10 退化项被点名",
          "contract_checks" in res["summary"], res["summary"])

    # 11) 没有干净树 -> 缺测等于没测
    res = SE.evaluate(patch, ["pass_rate"], _fixed(0.9, 0.9))
    check("11 无干净树 -> reject（缺测等于没测）",
          res["verdict"] == "reject" and "missing-reading" in res["reasons"],
          res["reasons"])
    check("11 补丁应用状态为 missing",
          res["evidence"]["builtin"]["patch_apply"]["status"] == "missing",
          res["evidence"]["builtin"]["patch_apply"])

    # 12) 空补丁 -> reject
    res = SE.evaluate("", ["pass_rate"], _fixed(0.9, 0.9), clean_tree=tree)
    check("12 空补丁 -> reject",
          res["verdict"] == "reject" and "empty-patch" in res["reasons"],
          res["reasons"])

    # 13) 评估项重名 -> reject（重名会掩盖其中一条读数）
    res = SE.evaluate(
        patch,
        ["pass_rate", {"name": "pass_rate", "baseline": 0.9, "candidate": 0.95}],
        _fixed(0.9, 0.95), clean_tree=tree)
    check("13 评估项重名 -> reject",
          res["verdict"] == "reject" and "duplicate-item" in res["reasons"],
          res["reasons"])

    # 14) 执行器抛异常 -> 缺读数并点名
    def _crash(_item, _patch):
        raise RuntimeError("suite crashed")

    res = SE.evaluate(patch, ["pass_rate"], _crash, clean_tree=tree)
    check("14 执行器异常 -> reject 且记录异常类型",
          res["verdict"] == "reject" and "missing-reading" in res["reasons"]
          and "RuntimeError" in res["evidence"]["items"][0]["error"],
          res["evidence"]["items"][0])

    # 15) 非数值（字符串）不是读数
    res = SE.evaluate(
        patch,
        [{"name": "pass_rate", "baseline": "0.95", "candidate": "0.96"}],
        None, clean_tree=tree)
    check("15 字符串不是数值 -> reject",
          res["verdict"] == "reject" and "missing-reading" in res["reasons"],
          res["reasons"])

    # 16) 四类内建闸都必须产出证据
    res = SE.evaluate(patch, ["pass_rate"], _fixed(0.9, 0.9), clean_tree=tree)
    check("16 四类内建闸证据齐全",
          set(res["evidence"]["builtin"]) == {
              "patch_apply", "syntax", "code_size", "protected_files"},
          sorted(res["evidence"]["builtin"]))

    # 17) 判定策略是写死的契约
    check("17 策略：不做总分相加", SE.POLICY["aggregation"] == "none",
          SE.POLICY["aggregation"])
    check("17 策略：受保护文件 -> needs_human",
          SE.POLICY["protected_files"] == SE.VERDICT_NEEDS_HUMAN,
          SE.POLICY["protected_files"])
    check("17 策略：空评估项 -> reject",
          SE.POLICY["empty_items"] == SE.VERDICT_REJECT,
          SE.POLICY["empty_items"])
    check("17 策略：持平 -> accept", SE.POLICY["tie"] == SE.VERDICT_ACCEPT,
          SE.POLICY["tie"])
    check("17 策略：退化+受保护 -> reject 但 human_review 仍为真",
          SE.POLICY["degraded_and_protected"] == SE.VERDICT_REJECT
          and SE.POLICY["human_review_on_protected"] is True, SE.POLICY)
    check("17 策略：规模两阈值独立 OR",
          SE.POLICY["size_limits"] == "independent-or",
          SE.POLICY["size_limits"])

    # 18) 受保护匹配：门禁/锁文件命中，普通源码不误伤
    check("18 门禁脚本命中",
          SE.match_protected("tests/run_quick.py") != "")
    check("18 匹配大小写不敏感",
          SE.match_protected("TESTS/RUN_QUICK.PY") != "")
    check("18 锁文件按 basename 命中",
          SE.match_protected("sub/dir/poetry.lock") != "")
    check("18 普通源码不误伤",
          SE.match_protected("xlly_harness/core/dispatch.py") == "",
          SE.match_protected("xlly_harness/core/dispatch.py"))

    # 19) 新建文件：可应用且语法通过
    new_tree = _tree({"m.py": "a = 1\n"})
    new_patch = _patch_new_file("pkg/new.py", ["x = 1"])
    res = SE.evaluate(new_patch, ["pass_rate"], _fixed(0.9, 0.9),
                      clean_tree=new_tree)
    check("19 新建文件可应用且语法通过 -> accept",
          res["verdict"] == "accept", res["reasons"])

    # 20) 删除文件：净增为负，不触发语法检查
    del_tree = _tree({"m.py": "a = 1\nb = 2\n"})
    del_patch = _patch_delete("m.py", "a = 1\nb = 2\n")
    res = SE.evaluate(del_patch, ["pass_rate"], _fixed(0.9, 0.9),
                      clean_tree=del_tree)
    size = res["evidence"]["builtin"]["code_size"]
    check("20 删除文件净增为负",
          (size["added"], size["deleted"], size["net"]) == (0, 2, -2), size)
    check("20 删除文件不触发语法检查且可接受",
          res["evidence"]["builtin"]["syntax"]["checked"] == []
          and res["verdict"] == "accept", res["reasons"])

    # 21) 触碰路径去重且保序
    check("21 touched_paths 去重且保序",
          SE.touched_paths(patch) == ["m.py"], SE.touched_paths(patch))

    # 22) git 风格双文件补丁：--- 紧跟 diff --git 时不得多出幽灵文件条目
    git_tree = _tree({"m.py": "a = 1\nb = 2\n", "n.py": "c = 3\n"})
    git_patch = (
        "diff --git a/m.py b/m.py\n"
        "index 1111111..2222222 100644\n"
        "--- a/m.py\n"
        "+++ b/m.py\n"
        "@@ -1,2 +1,3 @@\n"
        " a = 1\n"
        "+# one\n"
        " b = 2\n"
        "diff --git a/n.py b/n.py\n"
        "--- a/n.py\n"
        "+++ b/n.py\n"
        "@@ -1,1 +1,2 @@\n"
        " c = 3\n"
        "+# two\n")
    res = SE.evaluate(git_patch, ["pass_rate"], _fixed(0.9, 0.9),
                      clean_tree=git_tree)
    files = res["evidence"]["patch"]["files"]
    check("22 双文件补丁各一条证据（无幽灵条目）",
          [item["path"] for item in files] == ["m.py", "n.py"], files)
    check("22 双文件补丁规模累计正确",
          (res["evidence"]["patch"]["added"],
           res["evidence"]["patch"]["deleted"],
           res["evidence"]["patch"]["net"]) == (2, 0, 2),
          res["evidence"]["patch"])
    check("22 双文件补丁可应用 -> accept",
          res["verdict"] == "accept", res["reasons"])

    # 23) 规模阈值优先级：新增 900 / 删除 880 / 净增 20。
    #     net=20 在阈值内，但 added=900 远超 max_added_lines=400 -> 必须 reject。
    #     这条钉死「added 防大段重写」不是可被 net 抵消的软指标。
    big_old = ["l%d = %d" % (i, i) for i in range(880)]
    big_new = ["n%d = %d" % (i, i) for i in range(900)]
    big_tree = _tree({"m.py": "\n".join(big_old) + "\n"})
    big_patch = _patch_replace("m.py", "\n".join(big_old), "\n".join(big_new))
    res = SE.evaluate(big_patch, ["pass_rate"], _fixed(0.9, 0.9),
                      clean_tree=big_tree)
    size = res["evidence"]["builtin"]["code_size"]
    check("23 added 超限而 net 在限内 -> reject",
          res["verdict"] == "reject"
          and "size-limit-exceeded" in res["reasons"], (size, res["reasons"]))
    check("23 新增900/删除880/净增20 三个数字显式报出",
          (size["added"], size["deleted"], size["net"]) == (900, 880, 20), size)
    check("23 超限项只点名 added（net 未超）",
          size["exceeded"] == ["added"], size)

    # 24) 受保护匹配：大小写与反斜杠都不能绕过（Windows 路径形态）
    check("24 全大写 core/SELF_EVAL.PY 仍命中",
          SE.match_protected("core/SELF_EVAL.PY") != "",
          SE.match_protected("core/SELF_EVAL.PY"))
    check("24 反斜杠 CORE\\self_eval.py 仍命中",
          SE.match_protected("CORE\\self_eval.py") != "",
          SE.match_protected("CORE\\self_eval.py"))
    check("24 带前缀的相对路径仍命中",
          SE.match_protected("repo/xlly_harness/core/self_eval.py") != "",
          SE.match_protected("repo/xlly_harness/core/self_eval.py"))
    check("24 .git 前缀不被 lstrip 吃掉",
          SE.match_protected(".git/config") != "",
          SE.match_protected(".git/config"))
    case_tree = _tree({"core/SELF_EVAL.PY": "x = 1\n"})
    case_patch = _patch_insert("core/SELF_EVAL.PY", "x = 1", ["y = 2"], None)
    res = SE.evaluate(case_patch, ["pass_rate"], _fixed(0.9, 0.9),
                      clean_tree=case_tree)
    check("24 大写路径补丁 -> needs_human",
          res["verdict"] == "needs_human" and res["human_review"] is True,
          (res["verdict"], res["reasons"]))


def main():
    data_root = tempfile.mkdtemp(prefix="xlly-selfeval-l18-data-")
    os.environ["XLLY_DATA"] = data_root
    try:
        _main()
    finally:
        for path in _TREES + [data_root]:
            shutil.rmtree(path, ignore_errors=True)
        _TREES[:] = []

    print("\n" + "=" * 46)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "、".join(FAILS)))
        return 1
    print("自改代码评估闸判定测试全部通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())
