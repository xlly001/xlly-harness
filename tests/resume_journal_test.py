#!/usr/bin/env python3
"""续接机制测试：journal 落盘/清标记 + resume 判定/提示词 + 重连等待。

为什么需要它：
    boot/journal.py 与 boot/resume.py 是「进程被硬杀后自动把任务接上」的
    安全网。这类代码写错了不会抛异常，只会静默失效——任务永远接不上，或者
    反复重跑已经做完（甚至破坏性）的步骤。真实事故就是 agent 执行
    pkill -f xlly 把自己杀了、任务断在半路，重启后无人接手。
    所以要对「判定逻辑」逐条做真实断言，而不是只看能不能 import。

隔离：
    整个测试跑在临时 XLLY_ROOT 下，绝不碰真实 ~/.xlly_harness/running_turn.json。

用法：
    python3 tests/resume_journal_test.py [-v]
"""
import os
import subprocess
import sys
import tempfile
import time
import traceback

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

# 关键：必须在 import config 之前设好，否则 ROOT_DIR 会指向真实运行目录
_TMP = tempfile.mkdtemp(prefix="xlly-resume-test-")
# [2026-10-04 fix] config.ROOT_DIR 是 XLLY_DATA 优先于 XLLY_ROOT 的。
# 环境里若带着 XLLY_DATA，这里设 XLLY_ROOT 会被顶掉，隔离失效——
# 测试会跑进真实 data 目录，可能碰运行中的数据。先清掉它。
os.environ.pop("XLLY_DATA", None)
os.environ["XLLY_ROOT"] = _TMP

from xlly_harness import config                      # noqa: E402
from xlly_harness.boot import journal, resume        # noqa: E402

VERBOSE = "-v" in sys.argv or "--verbose" in sys.argv
_results = []

# 一个几乎不可能存在的 pid，用来模拟「写入进程已经死了」
GHOST_PID = 4194304


def case(name):
    def deco(fn):
        _results.append((name, fn))
        return fn
    return deco


def _ok(msg):
    print(f"  [ok] {msg}")


def _fail(msg):
    print(f"  [!!] {msg}")


def _fresh():
    """清空内存缓存，模拟「另一个刚起来的进程」在判断残留。"""
    journal._CACHE["data"] = None
    journal._CACHE["ts"] = 0.0


# ── 1. 隔离 ─────────────────────────────────────
@case("测试跑在临时 XLLY_ROOT，不碰真实运行态")
def t_isolation():
    assert config.ROOT_DIR == _TMP, f"ROOT_DIR 未隔离：{config.ROOT_DIR}"
    p = journal._path()
    assert p.startswith(_TMP), f"journal 路径未隔离：{p}"
    _ok(f"ROOT_DIR={config.ROOT_DIR}")
    return True


# ── 2. 落盘 ─────────────────────────────────────
@case("begin 落盘：字段完整、状态 running")
def t_begin():
    d = journal.begin("turn-1", "sess-a", "ws-x", "把站点爬下来")
    assert d["status"] == "running", d.get("status")
    assert d["text"] == "把站点爬下来"
    assert d["pid"] == os.getpid(), "pid 应记成写入进程"
    assert os.path.exists(journal._path()), "begin 之后没有落盘"
    got = journal.read()
    assert got and got["turn_id"] == "turn-1"
    assert got["session"] == "sess-a" and got["workspace"] == "ws-x"
    journal.finish()
    _ok(f"turn_id/session/workspace/pid({d['pid']}) 均正确")
    return True


@case("heartbeat 更新步数、最后动作、工具尾窗")
def t_heartbeat():
    journal.begin("turn-2", "s", "w", "任务B")
    journal.heartbeat(step=7, last_tool="run_shell", last_content="ls 输出")
    d = journal.read()
    assert d["step"] == 7, f"step 未更新：{d['step']}"
    assert d["last_tool"] == "run_shell", d["last_tool"]
    assert d["last_content"].startswith("ls 输出"), d["last_content"]
    journal.heartbeat(step=8, last_tool="write_file")
    assert "write_file" in journal.read()["tools"], "工具名没进尾窗"
    journal.finish()
    _ok("step / last_tool / last_content / tools 均更新")
    return True


@case("finish 清标记：文件删除、read 为空")
def t_finish():
    journal.begin("turn-3", "s", "w", "任务C")
    assert os.path.exists(journal._path())
    journal.finish()
    assert journal.read() is None, "finish 后内存缓存应清空"
    assert not os.path.exists(journal._path()), "finish 没删掉文件"
    _ok("正常结束不留残留标记")
    return True


# ── 3. 残留判定（核心）───────────────────────────
@case("pending：本进程正在跑的回合不算残留")
def t_pending_self():
    journal.begin("turn-4", "s", "w", "任务D")
    _fresh()
    assert journal.pending() is None, "把自己正在跑的回合误判成残留"
    journal.finish()
    _ok("pid == 当前进程 -> 不续接")
    return True


@case("pending：写入进程已死 -> 判定为残留")
def t_pending_dead():
    journal.begin("turn-5", "s", "w", "任务E")
    d = journal.read()
    d["pid"] = GHOST_PID
    d["heartbeat_ts"] = time.time()
    journal._write(d, force=True)
    _fresh()
    got = journal.pending()
    assert got is not None, "死进程留下的 journal 没被识别为残留"
    assert got["turn_id"] == "turn-5", got.get("turn_id")
    journal.finish()
    _ok("死 pid -> 识别为待续接")
    return True


@case("pending：进程活着但心跳超时 -> 判定为卡死")
def t_pending_stale():
    p = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
    try:
        journal.begin("turn-6", "s", "w", "任务F")
        d = journal.read()
        d["pid"] = p.pid
        d["heartbeat_ts"] = time.time() - 999          # 远超 stale_seconds(90)
        journal._write(d, force=True)
        _fresh()
        assert journal.pending() is not None, "卡死进程没被识别成残留"

        d["heartbeat_ts"] = time.time()                # 心跳新鲜
        journal._write(d, force=True)
        _fresh()
        assert journal.pending() is None, \
            "活着的进程被误判为残留，会两个回合抢同一任务"
    finally:
        p.terminate()
        journal.finish()
    _ok("旧心跳 -> 续接；新心跳 -> 不打扰")
    return True


@case("_pid_alive：活进程真、幽灵 pid 假")
def t_pid_alive():
    assert journal._pid_alive(os.getpid()) is True, "本进程被误判为死"
    assert journal._pid_alive(GHOST_PID) is False, "幽灵 pid 被误判为活"
    assert journal._pid_alive(0) is False, "pid=0 不应算活"
    _ok("本进程活 / 幽灵 pid 死 / 0 为死")
    return True


# ── 4. 计数与渲染 ───────────────────────────────
@case("bump_attempt 累加续接次数")
def t_bump():
    journal.begin("turn-7", "s", "w", "任务G", attempt=0)
    assert journal.bump_attempt() == 1, "第一次续接计数错误"
    assert journal.bump_attempt() == 2, "第二次续接计数错误"
    assert journal.read()["attempt"] == 2
    journal.finish()
    _ok("attempt 跨调用累计到 2")
    return True


@case("describe 渲染成人话")
def t_describe():
    # describe 默认走 pending 判定；本进程正在跑的回合不算残留，
    # 所以这里模拟成「已死进程留下的残留」来测真实渲染分支
    journal.begin("turn-8", "sess", "wsp", "把报告生成出来")
    d = journal.read()
    d["pid"] = GHOST_PID
    journal._write(d, force=True)
    _fresh()
    txt = journal.describe()
    assert "把报告生成出来" in txt, txt
    assert "sess" in txt and "wsp" in txt, txt
    journal.finish()
    assert journal.describe() == "（没有需要续接的任务）", journal.describe()
    _ok("有残留 / 无残留两种渲染都正确")
    return True


@case("续接提示词：交代中断点 + 禁用自杀式重启 + 可自识别")
def t_build_prompt():
    d = {"text": "部署新版本", "step": 12, "last_tool": "run_shell",
         "last_content": "pip install ..."}
    p = resume.build_prompt(d, 2, 3)
    assert resume.WRAP_KEY in p, "缺少续接指纹，无法自识别"
    assert "部署新版本" in p, "丢了原任务"
    assert "第 12 步" in p, "没交代中断点"
    assert "restart_safely" in p, "没提醒用安全重启，可能重犯 pkill 自杀"
    assert "pkill" in p, "没点明禁用命令"
    assert resume.is_resume_prompt(p) is True
    assert resume.is_resume_prompt("普通任务") is False
    _ok("含原任务/中断点/安全重启要求，且能自识别")
    return True


# ── 5. 续接编排 ─────────────────────────────────
@case("check_and_resume：无残留时明确返回、不误投")
def t_check_no_pending():
    journal.finish()
    _fresh()
    r = resume.check_and_resume(verbose=False)
    assert r["resumed"] is False, r
    assert "没有残留任务" in r["reason"], r
    _ok(f"reason={r['reason']}")
    return True


@case("cancel：无残留不误报")
def t_cancel():
    journal.finish()
    _fresh()
    assert resume.cancel() is False, "无残留却报清除成功"
    journal.begin("turn-9", "s", "w", "任务H")
    # cancel 走 pending 判定，本进程的回合不算残留
    assert resume.cancel() is False, "把自己正在跑的回合当成残留"
    journal.finish()
    _ok("无残留 / 自己的回合，两种情况都不误报")
    return True


@case("sync_progress：本进程 running -> wait；结束后 -> stop")
def t_sync_progress():
    journal.finish()
    assert resume.sync_progress() == "stop", "无标记时应交棒"
    journal.begin("turn-10", "s", "w", "任务I")
    assert resume.sync_progress() == "wait", "活没干完应继续等重连"
    d = journal.read()
    d["pid"] = GHOST_PID
    journal._write(d, force=True)
    assert resume.sync_progress() == "stop", "pid 换人应停止等待"
    journal.finish()
    _ok("wait / stop 两种情况都对")
    return True


@case("is_resume_prompt：指纹命中且不误伤")
def t_is_resume():
    assert resume.is_resume_prompt("[系统·自动续接 第 1/3 次] 原任务...") is True
    assert resume.is_resume_prompt("") is False
    assert resume.is_resume_prompt(None) is False
    _ok("指纹命中续接提示词，普通文本不误伤")
    return True


def main():
    print("XLLY 续接机制测试（journal 落盘 + resume 判定）")
    print("=" * 56)
    passed = failed = 0
    for name, fn in _results:
        print(f"\n[{name}]")
        try:
            r = fn()
            passed += 1 if r else 0
            failed += 0 if r else 1
            if not r:
                _fail("用例返回假值")
        except Exception as e:
            failed += 1
            _fail(f"用例抛出异常：{type(e).__name__}: {e}")
            if VERBOSE:
                traceback.print_exc()
    total = passed + failed
    print("\n" + "=" * 56)
    print(f"结果：{passed}/{total} 通过" +
          (f"，{failed} 失败" if failed else "，全部通过"))
    print("=" * 56)
    # 清理临时 ROOT（自建自清）
    try:
        import shutil
        shutil.rmtree(_TMP, ignore_errors=True)
    except Exception:
        pass
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
