# -*- coding: utf-8 -*-
"""续接提示词（P3-B 精确重放）的离线回归。

口径
----
· journal 只有步号/最后动作；`checkpoint_context()` 从该会话最新「运行中」断点
  取钉住结论、子任务状态、最近历史尾巴；
· `build_prompt()` 有断点时写「断点现场」段，并加「done 的子任务不要重跑」；
· 没有断点时提示词与旧版行为一致（只有原任务 + 中断点 + 续接要求）；
· 明确边界：这是精确重放，不是「从第 N 步直接接着跑」（半截 history 无法安全注入）。

纯离线：临时数据根 + 本地断点文件，不启动服务。
"""
import os
import shutil
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _testpath import ROOT  # noqa: E402,F401

from xlly_harness import config  # noqa: E402
from xlly_harness.boot import resume as R  # noqa: E402
from xlly_harness.state import STATE  # noqa: E402
from xlly_harness.storage import task_checkpoint as CP  # noqa: E402

FAILS = []


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + (("  " + str(detail)) if detail and not cond else ""))
    if not cond:
        FAILS.append(name)


class _Env:
    def __enter__(self):
        self.old_root = config.ROOT_DIR
        self.dir = tempfile.mkdtemp(prefix="xlly-resume-")
        config.ROOT_DIR = self.dir
        self.old_state = {k: STATE.get(k) for k in ("session", "workspace")}
        STATE["session"] = "main"
        STATE["workspace"] = "default"
        CP.reset()
        return self.dir

    def __exit__(self, *exc):
        config.ROOT_DIR = self.old_root
        for k, v in self.old_state.items():
            if v is None:
                STATE.pop(k, None)
            else:
                STATE[k] = v
        CP.reset()
        shutil.rmtree(self.dir, ignore_errors=True)
        return False


def _history():
    return [
        {"role": "system", "content": "S"},
        {"role": "user", "content": "把任务做完"},
        {"role": "assistant", "content": "先看看目录"},
        {"role": "tool", "tool_call_id": "t1", "content": "文件列表：a.py b.py"},
    ]


# ── 1. 有断点：写出「断点现场」────────────────────────────
def t1_with_checkpoint():
    print("[1] 有断点：钉住结论/子任务/历史尾巴进提示词")
    with _Env():
        sid = CP.save(_history(), title="续接测试", step=7,
                      last_tool="run_shell", last_content="列出文件",
                      pins=["结论A：别动 config.toml"],
                      subtasks=[{"id": "1", "title": "写码", "status": "done"},
                                {"id": "2", "title": "测试", "status": "running"}])
        check("断点已落盘", bool(sid), sid)
        ck = R.checkpoint_context("main")
        check("checkpoint_context 找得到", ck.get("task_id") == sid, ck.get("task_id"))
        check("带断点文件路径", bool(ck.get("path")), ck.get("path"))
        d = {"text": "把任务做完", "step": 7, "session": "main",
             "workspace": "default"}
        p = R.build_prompt(d, 1, 3)
        check("含「断点现场」", "断点现场" in p, p[:300])
        check("含钉住结论", "结论A" in p)
        check("含子任务状态", "写码(done)" in p and "测试(running)" in p)
        check("含历史尾巴", "文件列表" in p)
        check("含断点文件路径", "断点文件" in p)
        check("含「done 不要重跑」", "不要重跑" in p)


# ── 2. 无断点：退回旧提示词 ──────────────────────────────
def t2_no_checkpoint():
    print("[2] 没有断点：提示词与旧版一致")
    with _Env():
        d = {"text": "继续干", "step": 3, "session": "main", "workspace": "default"}
        p = R.build_prompt(d, 2, 3)
        check("没有断点段", "断点现场" not in p, p[:200])
        check("仍有续接要求", "续接要求" in p and "第 2/3 次" in p)
        check("仍有关键禁令", "restart_safely" in p)


# ── 3. 坏断点 / 空会话不炸 ──────────────────────────────
def t3_robust():
    print("[3] 坏断点/空会话：checkpoint_context 返回空而不抛")
    with _Env():
        check("空库返回 {}", R.checkpoint_context("main") == {})
        p = R.build_prompt({"text": "x", "step": 1, "session": "",
                            "workspace": ""}, 1, 1)
        check("空会话也能拼提示词", "续接要求" in p)


def main():
    print("[*] 续接提示词（精确重放，离线）")
    t1_with_checkpoint()
    t2_no_checkpoint()
    t3_robust()
    print("\n" + "=" * 46)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "、".join(FAILS)))
        return 1
    print("续接提示词测试全部通过（离线）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
