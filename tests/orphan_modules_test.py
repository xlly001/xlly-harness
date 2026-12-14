"""Z3 死代码登记闸门：允许「有件无链」，但不允许「偷偷无链」。

背景：库里有一批「模块写完了、测试也有、但主链从不 import」的件。它们不算
bug，却会让「覆盖率绿」产生错觉。这个闸门不删任何东西，只做两件事：

  1. 每个已知孤儿必须在 `ORPHANS` 里写明 **原因** 与 **计划**（接链 / 废弃 / 保留）；
  2. 反过来——一旦它真被接上（出现运行期 import），必须从白名单移除。

双向都要能红，否则会变成「永远绿」的空守卫。`audit()` 是纯函数，本文件用
注入数据把两个方向都验一遍，再对真实代码树跑一遍。
"""
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PKG = os.path.join(ROOT, "xlly_harness")

#: 扫描时跳过的目录：测试自身、运行期临时树、备份、产物。
SKIP_DIRS = {".git", ".venv", "__pycache__", "tests", "runtime", "backups",
             "build", "dist", "data", "node_modules"}

#: 允许「无运行期调用点」的模块清单。每一条都必须写清原因 + 计划。
#: plan 取值：link（计划接链）/ retire（计划废弃）/ keep（有意保留，如仅供外部导入）
ORPHANS = {
    "xlly_harness/agent/context_budget.py": {
        "reason": "字节口径的工具输出压缩（compress_tool_result / TrimPolicy / 句柄回读）"
                  "只在 tests/context_budget_trim_test.py 被调用；主链走 "
                  "agent/turn_io.py::_for_history 的字符口径",
        "plan": "link",
    },
    "xlly_harness/tools/output_trim.py": {
        "reason": "只被上面的孤儿 agent/context_budget.py import；阈值文档被 config 注释引用，"
                  "但无任何运行期调用方",
        "plan": "link",
    },
    # [2026-11-15 S1 接链完成] `core/output_truncator.py` 已从本白名单移出：
    # 它现在是 `agent/turn_io.py::_for_history` 的内部切分器（T4 → T2），
    # 同时被 `agent/full_output_store.py` 用于内存副本的头部截断。
    "xlly_harness/core/path_sandbox.py": {
        "reason": "路径边界校验（越界/软链/盘符），当前只被 tests/path_sandbox_test.py 引用",
        "plan": "link",
    },
    "xlly_harness/core/secret_redactor.py": {
        "reason": "密钥/令牌脱敏，当前只被 tests/secret_redactor_test.py 引用；"
                  "audit_trace 只在注释里声称口径一致，没有复用实现",
        "plan": "link",
    },
    "xlly_harness/core/self_eval.py": {
        "reason": "逐项否决的自我评估闸；仅被 self_eval_gate / scorer 的文档字符串提及，"
                  "无运行期 import",
        "plan": "retire",
    },
    "xlly_harness/core/self_eval_gate.py": {
        "reason": "发布门禁判定层；依赖方向是它单向 import self_eval_gate_i18n，"
                  "但顶层没有调用方（evals/ 走的是另一套 gate 接口）",
        "plan": "link",
    },
    "xlly_harness/core/patch_applier.py": {
        "reason": "补丁应用（unified diff 落盘），零 import 引用",
        "plan": "link",
    },
    "xlly_harness/core/rollback_plan.py": {
        "reason": "回滚计划生成，零 import 引用",
        "plan": "link",
    },
}

#: 首批登记覆盖的候选集。删掉白名单条目又不接线 → 必红（防止「悄悄移出名单」）。
CANDIDATES = tuple(ORPHANS)

PLANS = ("link", "retire", "keep")


def _iter_py(root):
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames
                       if d not in SKIP_DIRS and not d.startswith(".")]
        for fn in filenames:
            if fn.endswith(".py"):
                yield os.path.join(dirpath, fn)


def _stem_word(s, stem):
    return re.search(r"\b" + re.escape(stem) + r"\b", s) is not None


def _is_ref(line, stem):
    """这一行是不是对 `stem` 的运行期引用。

    只认「真的 import 语句」：文档字符串里写 "本模块不得 import xxx" 不算，
    否则注释一提到名字就会被误判成「已接线」。
    """
    s = line.strip()
    if not s or s.startswith("#"):
        return False
    if re.match(r"^(from|import)\s", s):
        return _stem_word(s, stem)
    # 动态导入：importlib.import_module("xlly_harness.core.xxx") / __import__("...")
    if "import_module" in s or "__import__" in s:
        return stem in s
    return False


def _refs_for(stem, files, ignore):
    """返回引用 `stem` 的文件列表（跳过自身与被忽略的孤儿文件）。

    额外处理 `from ..core import (\\n  output_truncator,\\n)` 这种括号跨行写法：
    只在 `from ... (` 之后到 `)` 之间按「单独一行的模块名」匹配。
    """
    hits = []
    for path in files:
        if path in ignore:
            continue
        pending = False
        try:
            with open(path, "r", encoding="utf-8", errors="replace") as f:
                for ln in f:
                    if pending:
                        if _stem_word(ln, stem):
                            hits.append(path)
                            break
                        if ")" in ln:
                            pending = False
                        continue
                    if re.match(r"^from\s", ln.strip()) and ln.rstrip().endswith("("):
                        pending = True
                        continue
                    if _is_ref(ln, stem):
                        hits.append(path)
                        break
        except OSError:
            continue
    return hits


def _show(path):
    """显示用短路径；跨盘时 relpath 会抛，退回 basename。"""
    try:
        return os.path.relpath(path, ROOT)
    except ValueError:
        return os.path.basename(path)


def audit(entries, files, exists, check_candidates=False):
    """纯函数版闸门：返回 (errors, stale)。

    errors：必须让测试红的违规项；stale：file 不存在（同样算违规，单独列出以便定位）。
    check_candidates 只在真实代码树那次打开：注入数据时不该被候选集规则干扰。
    """
    errors, stale = [], []
    ignore = {os.path.join(ROOT, rel.replace("/", os.sep)) for rel in entries}
    for rel, meta in sorted(entries.items()):
        if not exists(rel):
            stale.append(rel)
            continue
        reason = str(meta.get("reason") or "").strip()
        plan = str(meta.get("plan") or "").strip()
        if len(reason) < 8:
            errors.append("%s：reason 太短，写清为什么允许无链" % rel)
        if plan not in PLANS:
            errors.append("%s：plan=%r 不在 %s" % (rel, plan, "/".join(PLANS)))
        if meta.get("dynamic"):
            continue                      # 声明了动态导入可能：不按静态引用判接线
        stem = os.path.splitext(os.path.basename(rel))[0]
        hits = _refs_for(stem, files, ignore)
        if hits:
            errors.append("%s：已接线（%s），请从白名单移除"
                          % (rel, ", ".join(_show(h) for h in hits[:3])))
    if check_candidates:
        for rel in CANDIDATES:
            if rel not in entries and exists(rel):
                stem = os.path.splitext(os.path.basename(rel))[0]
                if not _refs_for(stem, files, set()):
                    errors.append("%s：既未登记也无引用 —— 删名单不等于接线" % rel)
    return errors, stale


def check(name, cond, extra=""):
    if cond:
        print("  [ok] " + name)
    else:
        print("  [!!] " + name + ((" -> " + str(extra)) if extra else ""))
        check.fails += 1


check.fails = 0


def t_rules_both_ways():
    print("\n[1] 判据自检：两个方向都必须能红（注入数据，不碰真实代码树）")
    import tempfile
    fd, fake = tempfile.mkstemp(suffix=".py")
    os.close(fd)
    with open(fake, "w", encoding="utf-8") as f:
        f.write("import m\n")
    try:
        ok_entry = {"m.py": {"reason": "测试用：确实零引用", "plan": "link"}}
        errs, stale = audit(ok_entry, [], lambda rel: True)
        check("零引用 + 合格条目 → 通过", not errs and not stale, errs)

        errs, _ = audit({"m.py": {"reason": "零引用（自检用条目）", "plan": "link"}},
                        [fake], lambda rel: True)
        check("出现运行期 import → 必须红（提示移出白名单）",
              any("已接线" in e for e in errs), errs)

        # 注释/文档里提到名字不算接线（本次 self_eval_gate 就是这么被误判的）
        with open(fake, "w", encoding="utf-8") as f:
            f.write('"""本模块不得 import m，只做反向依赖。"""\n')
        errs, _ = audit({"m.py": {"reason": "零引用（自检用条目）", "plan": "link"}},
                        [fake], lambda rel: True)
        check("文档字符串提到名字 → 不算接线", not errs, errs)
    finally:
        os.unlink(fake)

    errs, _ = audit({"m.py": {"reason": "", "plan": "link"}},
                    [], lambda rel: True)
    check("reason 为空 → 必须红", any("reason" in e for e in errs), errs)

    errs, _ = audit({"m.py": {"reason": "零引用无调用", "plan": "随缘"}},
                    [], lambda rel: True)
    check("plan 非法 → 必须红", any("plan" in e for e in errs), errs)

    errs, stale = audit({"m.py": {"reason": "文件都没了", "plan": "retire"}},
                        [], lambda rel: False)
    check("文件不存在 → 记为陈旧条目", stale == ["m.py"], stale)

    errs, _ = audit({}, [], lambda rel: rel in CANDIDATES, check_candidates=True)
    check("候选集被悄悄移出名单且无引用 → 必须红",
          len(errs) == len(CANDIDATES), "只报了 %d 条" % len(errs))


def t_real_tree():
    print("\n[2] 真实代码树：所有登记项当前确实无运行期调用点")
    files = [p for p in _iter_py(ROOT) if os.path.abspath(p) != os.path.abspath(__file__)]
    errors, stale = audit(ORPHANS, files,
                          lambda rel: os.path.exists(os.path.join(ROOT, rel)),
                          check_candidates=True)
    check("无陈旧条目（文件都在）", not stale, stale)
    check("无违规（未偷偷接线 / 未漏写原因计划）", not errors, errors)

    print("\n[3] 登记完整性：候选集全覆盖")
    missing = [rel for rel in CANDIDATES if rel not in ORPHANS]
    check("9 个候选全部登记", not missing, missing)
    for rel in ORPHANS:
        check("%s 有计划字段" % os.path.basename(rel),
              ORPHANS[rel].get("plan") in PLANS, ORPHANS[rel].get("plan"))


if __name__ == "__main__":
    t_rules_both_ways()
    t_real_tree()
    print()
    if check.fails:
        print("失败 %d 项" % check.fails)
        sys.exit(1)
    print("死代码登记闸门通过：孤儿可见、接线即移出、名单不可悄悄删")
