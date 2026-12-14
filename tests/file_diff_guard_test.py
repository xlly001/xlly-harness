# -*- coding: utf-8 -*-
"""文件写保护（写前 diff 预览 + 确认 + 防误覆盖）回归测试。

覆盖：
  A. preview_diff / unified 的输出形态
  B. freshness 守卫（没读过拒绝 -> 读过放行 -> 被外部改动后再次拒绝）
  C. 无人值守（没有 ask 通道）：不阻塞照写 + 工作区外留 .bak
  D. 用户取消 / 用户确认 / 回序号
  E. config.FILES_* 三个开关真的能关掉行为（证明是开关在起作用）
  F. _file_reads 台账：上限淘汰、失败即"未知"、stats
全部在 tmpdir 里跑，绝不碰真实数据。
"""
import os
import shutil
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _testpath import ROOT, tmpdir  # noqa: E402

from xlly_harness import config  # noqa: E402
from xlly_harness.state import STATE  # noqa: E402
from xlly_harness.tools import _file_reads as FR  # noqa: E402
from xlly_harness.tools import ask_tools as ASK  # noqa: E402
from xlly_harness.tools import file_diff as FD  # noqa: E402
from xlly_harness.tools import files as F  # noqa: E402
from xlly_harness.tools.registry import result_ok  # noqa: E402

fails = []


def check(name, got, want):
    ok = got == want
    print("  %-46s %-14r %s" % (name, got, "[ok]" if ok else "!! 期望 %r" % want))
    if not ok:
        fails.append(name)


def check_true(name, cond, extra=""):
    print("  %-46s %s %s" % (name, "[ok]" if cond else "[!!]", extra))
    if not cond:
        fails.append(name)


# ── 隔离：工作区指到临时目录，另开一个"工作区外"的目录 ──────────
WS = tmpdir("filediff")
OUT = tmpdir("filediff-out")       # 与 WS 不同子树 -> 算工作区外
STATE["cwd"] = WS                  # abs_path 的相对路径基准

_CFG_KEYS = ("FILES_DIFF_PREVIEW", "FILES_FRESHNESS_GUARD", "FILES_BACKUP")
_CFG_ORIG = {k: getattr(config, k) for k in _CFG_KEYS}


def set_cfg(**kw):
    for k, v in kw.items():
        setattr(config, k, v)


def rf(p):
    with open(p, "r", encoding="utf-8") as f:
        return f.read() if os.path.exists(p) else None


def wf(p, text):
    d = os.path.dirname(p)
    if d:
        os.makedirs(d, exist_ok=True)
    with open(p, "w", encoding="utf-8") as f:
        f.write(text)
    return p


def wp(name, text):
    return wf(os.path.join(WS, name), text)


def op(name, text):
    return wf(os.path.join(OUT, name), text)


def clean_bak(p):
    """清掉这条路径的历史 .bak，并解除"本会话已留过"的记忆。"""
    for n in range(1, 6):
        b = "%s.bak-%s-%d" % (p, F._BAK_TAG, n)
        if os.path.exists(b):
            os.remove(b)
    F._BAK_DONE.discard(os.path.normcase(os.path.abspath(p)))


# ── 假提问通道 ──────────────────────────────────────────────
_ORIG_ASK = ASK.ask_raw
_ORIG_HOOK = ASK.HOOK.get("fn")


def with_ask(state, answer):
    """装一个"有通道 + 用户这么回"的假前端。"""
    ASK.HOOK["fn"] = lambda ev, payload: None
    ASK.ask_raw = lambda q, o=None, a=True, t=None: (state, answer)


def no_channel():
    """无人值守：HOOK 为空（_has_ask_channel 为假），ask_raw 回 no_channel。"""
    ASK.HOOK["fn"] = None
    ASK.ask_raw = lambda q, o=None, a=True, t=None: ("no_channel", None)


def restore_ask():
    ASK.HOOK["fn"] = _ORIG_HOOK
    ASK.ask_raw = _ORIG_ASK


print("=== A) preview_diff / unified ===")
ap = wp("a.txt", "第一行\n第二行\n第三行\n")
d = FD.preview_diff(ap, new_text="第一行\n改过的第二行\n第三行\n")
check_true("含 --- / +++ / @@", all(m in d for m in ("---", "+++", "@@")),
           repr(d[:160]))
check_true("含被删的旧行", "-第二行" in d, repr(d))
check_true("含新增的新行", "+改过的第二行" in d, repr(d))
check_true("a/ b/ 前缀", "a/" in d and "b/" in d, repr(d[:80]))
check("内容一致 -> (无差异)", FD.preview_diff(ap, new_text=rf(ap)), "(无差异)")
check("unified 无差异 -> 空串", FD.unified(ap, "x\n", "x\n"), "")
check_true("给出 old_text 时不读盘",
           "-旧内容" in FD.preview_diff(ap, new_text="新内容", old_text="旧内容\n"))
newp = os.path.join(WS, "brand-new.txt")
dn = FD.preview_diff(newp, new_text="全新的\n")
check_true("文件不存在也能预览（按新建）", "+++" in dn and "+全新的" in dn,
           repr(dn))
check("目录 -> [错误]", FD.preview_diff(WS).startswith("[错误]"), True)
check("abs_path 相对路径可用", FD.preview_diff("a.txt", new_text="x") != "", True)

print()
print("=== B) freshness 守卫 ===")
set_cfg(FILES_DIFF_PREVIEW=False, FILES_FRESHNESS_GUARD=True, FILES_BACKUP=False)
gp = wp("guard.txt", "原始内容\n")
FR.forget(gp)
r = F._write(gp, "覆盖1\n")
check_true("没读过就覆盖 -> 拒绝", str(r).startswith("[错误]"), r)
check_true("拒绝结果被算作失败", not result_ok(r))
check("拒绝后盘上没动", rf(gp), "原始内容\n")
check("read_file 拿到内容", F._read(gp), "原始内容\n")
check_true("读过之后写入成功", F._write(gp, "覆盖1\n").startswith("已写入"))
check("盘上已是新内容", rf(gp), "覆盖1\n")
check_true("紧接着第二次写不被误判（刚写完=已知）",
           F._write(gp, "覆盖2\n").startswith("已写入"))
check("第二次写也生效", rf(gp), "覆盖2\n")

wf(gp, "外部改过的内容，长度明显不一样\n")          # 模拟用户手工编辑
r3 = F._write(gp, "覆盖3\n")
check_true("外部改动后覆盖 -> 拒绝", str(r3).startswith("[错误]"), r3)
check("拒绝后保留外部改动", rf(gp), "外部改过的内容，长度明显不一样\n")
F._read(gp)
check_true("重新读之后又能写", F._write(gp, "覆盖3\n").startswith("已写入"))
check("重新读后写入生效", rf(gp), "覆盖3\n")

npath = os.path.join(WS, "never-existed.txt")
# [2026-10-10 fix] tmpdir() 是**持久**目录（.selftest/tmp-filediff），
# 上一次运行写下的同名文件会让"新建文件不拦"这条断言第二次跑必红 ——
# 测的就不再是"新建"了。断言前提要自己造，不能指望历史环境干净。
if os.path.exists(npath):
    os.remove(npath)
FR.forget(npath)
check_true("新建文件（不存在）不拦", F._write(npath, "hi").startswith("已写入"))
check("新建文件内容正确", rf(npath), "hi")
missing = os.path.join(WS, "no-such-file.txt")
check_true("读不存在的文件 -> [错误]", str(F._read(missing)).startswith("[错误]"))
check("读失败不登记台账", FR.snapshot_of(missing), None)

ep = wp("edit-guard.txt", "aaa\nbbb\n")
FR.forget(ep)
r4 = F._edit(ep, "aaa", "zzz")
check_true("edit 没读过 -> 拒绝", str(r4).startswith("[错误]"), r4)
check("edit 拒绝后没改", rf(ep), "aaa\nbbb\n")
F._read(ep)
check_true("edit 读过 -> 成功", F._edit(ep, "aaa", "zzz").startswith("已替换"))
check("edit 结果正确", rf(ep), "zzz\nbbb\n")
check_true("edit 未命中 old_text 仍报原话",
           F._edit(ep, "不存在的内容", "x") == "[错误] 未找到要替换的内容")

print()
print("=== C) 无人值守：不阻塞 + 工作区外 .bak ===")
set_cfg(FILES_DIFF_PREVIEW=True, FILES_FRESHNESS_GUARD=True, FILES_BACKUP=True)
no_channel()
op1 = op("unattended.txt", "工作区外的原始内容\n")
clean_bak(op1)
F._read(op1)
rc = F._write(op1, "工作区外的新内容\n")
check_true("无通道也照常写（不阻塞）", str(rc).startswith("已写入"), rc)
check("盘上已更新", rf(op1), "工作区外的新内容\n")
check_true("生成了 .bak-<tag>-1", os.path.exists((op1 + ".bak-%s-1" % F._BAK_TAG)))
check("备份=改动前的原始内容", rf((op1 + ".bak-%s-1" % F._BAK_TAG)), "工作区外的原始内容\n")
check_true("返回值里提到备份", "备份" in str(rc), rc)

inp = wp("in-ws.txt", "区内原始\n")
clean_bak(inp)
F._read(inp)
check_true("工作区内写成功", F._write(inp, "区内新内容\n").startswith("已写入"))
check_true("工作区内不留 .bak（靠回合快照）",
           not os.path.exists((inp + ".bak-%s-1" % F._BAK_TAG)))

F._read(op1)
F._write(op1, "工作区外第二版\n")
check_true("同一路径只留一份 .bak",
           not os.path.exists((op1 + ".bak-%s-2" % F._BAK_TAG)))

op2 = op("pre-existing-bak.txt", "新内容\n")
clean_bak(op2)
wf((op2 + ".bak-%s-1" % F._BAK_TAG), "别人早先留下的备份\n")
F._read(op2)
F._write(op2, "又新内容\n")
check_true("不覆盖已存在的 .bak（顺延到 -2）",
           rf((op2 + ".bak-%s-2" % F._BAK_TAG)) == "新内容\n", rf((op2 + ".bak-%s-2" % F._BAK_TAG)))
check("老备份没被动", rf((op2 + ".bak-%s-1" % F._BAK_TAG)), "别人早先留下的备份\n")

print()
print("=== D) 取消 / 确认 ===")
set_cfg(FILES_DIFF_PREVIEW=True, FILES_FRESHNESS_GUARD=True, FILES_BACKUP=False)
cp = wp("confirm.txt", "原件\n")
F._read(cp)
with_ask("ok", "取消")
rc = F._write(cp, "改后的\n")
check_true("用户取消 -> [已取消]", str(rc).startswith("[已取消]"), rc)
check_true("取消算失败", not result_ok(rc))
check("取消后盘上没变", rf(cp), "原件\n")
with_ask("ok", "2")
check_true("回序号 2（=取消）也拦住",
           str(F._write(cp, "改后的2\n")).startswith("[已取消]"))
check("序号取消后盘上没变", rf(cp), "原件\n")
with_ask("ok", "确认写入")
check_true("用户确认 -> 写入成功", F._write(cp, "改后的\n").startswith("已写入"))
check("确认后盘上已更新", rf(cp), "改后的\n")
with_ask("ok", "取消")
check_true("edit_file 同样走确认",
           str(F._edit(cp, "改后的", "又改")).startswith("[已取消]"))
check("edit 取消后没变", rf(cp), "改后的\n")
with_ask("timeout", None)
check_true("超时按最合理默认继续（不阻塞自动化）",
           F._write(cp, "超时后的\n").startswith("已写入"), rf(cp))
restore_ask()

print()
print("=== E) FILES_* 开关 ===")
set_cfg(FILES_FRESHNESS_GUARD=False, FILES_DIFF_PREVIEW=False, FILES_BACKUP=False)
sp = wp("switch.txt", "开关前\n")
FR.forget(sp)
check_true("关掉 freshness -> 恢复旧的直接覆盖",
           F._write(sp, "开关后\n").startswith("已写入"))
check("内容确实被覆盖", rf(sp), "开关后\n")

with_ask("ok", "取消")
check_true("关掉 diff 预览 -> 连问都不问，直接写",
           F._write(sp, "再改一次\n").startswith("已写入"), rf(sp))
check("确实写下去了", rf(sp), "再改一次\n")

set_cfg(FILES_DIFF_PREVIEW=True)
check_true("打开 diff 预览 -> 同一场景被拦住",
           str(F._write(sp, "第三次\n")).startswith("[已取消]"), rf(sp))
check("被拦后盘上没变", rf(sp), "再改一次\n")

set_cfg(FILES_FRESHNESS_GUARD=True, FILES_DIFF_PREVIEW=False, FILES_BACKUP=False)
ob = op("nobak.txt", "无备份原始\n")
clean_bak(ob)
F._read(ob)
check_true("关掉 backup -> 工作区外也不留 .bak",
           F._write(ob, "无备份新版\n").startswith("已写入")
           and not os.path.exists((ob + ".bak-%s-1" % F._BAK_TAG)))
set_cfg(FILES_FRESHNESS_GUARD=False)
ob2 = op("nobak2.txt", "也没读过\n")
clean_bak(ob2)
check_true("关掉 freshness + backup -> 旧行为完全恢复",
           F._write(ob2, "直接覆盖\n").startswith("已写入")
           and not os.path.exists((ob2 + ".bak-%s-1" % F._BAK_TAG)))
restore_ask()

print()
print("=== F) _file_reads 台账 ===")
cap_orig = FR.MAX_ENTRIES
try:
    FR.MAX_ENTRIES = 3
    keys = []
    for i in range(5):
        p = wp("cap-%d.txt" % i, "内容%d\n" % i)
        check_true("登记 %d" % i, FR.note_read(p))
        keys.append(p)
    check("超上限后只剩 cap 条", FR.stats()["entries"], 3)
    check("最旧的被丢掉", FR.snapshot_of(keys[0]), None)
    check_true("最新的还在", FR.snapshot_of(keys[4]) is not None)
    check_true("forget 能删掉", FR.forget(keys[4]) and FR.snapshot_of(keys[4]) is None)
finally:
    FR.MAX_ENTRIES = cap_orig
check_true("stats 结构正常",
           set(("entries", "cap")) <= set(FR.stats().keys()), FR.stats())
check_true("反复 check_fresh 不抛",
           isinstance(FR.check_fresh(os.path.join(WS, "cap-0.txt")), tuple))
check("对不存在且没读过的路径 -> 放行（新建）",
      FR.check_fresh(os.path.join(WS, "nothing-here.txt"))[0], True)
check("对目录也算未知/陈旧而不抛",
      isinstance(FR.check_fresh(WS)[0], bool), True)

# ── 收尾 ────────────────────────────────────────────────────
for k, v in _CFG_ORIG.items():
    setattr(config, k, v)
STATE["cwd"] = os.getcwd()
shutil.rmtree(WS, ignore_errors=True)
shutil.rmtree(OUT, ignore_errors=True)

print()
if fails:
    print("失败 %d 项：%s" % (len(fails), "; ".join(fails)))
    sys.exit(1)
print("file_diff + 写保护测试全部通过")
