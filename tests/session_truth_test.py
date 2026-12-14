"""C 方案·统一会话真相 —— 回归测试。

背景：串会话的根因是「当前会话」有多个真相源，谁也不服谁——
前端读文件 _current，回合读内存 STATE。回合一跑起来 STATE 就切到
回合自己的会话，文件却还停在「上次在用」，两边一错位，
刷新页面就把界面切回老会话。

本测试钉死三条保证：
  1. set_current_session 落盘时同步 STATE（仅限同一工作区）
  2. 会话列表接口的 current 跟 STATE 走，不跟可能落后的文件走
  3. 有活跃回合时切到别的会话被拒（409）；切回它自己允许

跑在临时 XLLY_DATA 下，绝不碰真实 ~/.xlly_harness。
"""
import os
import sys
import tempfile

_TMP = tempfile.mkdtemp(prefix="xlly-sesstruth-")
os.environ["XLLY_DATA"] = _TMP

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from xlly_harness.state import STATE                      # noqa: E402
from xlly_harness.storage import sessions                 # noqa: E402
from xlly_harness.server import routes_workspaces as RW   # noqa: E402
from xlly_harness.server import routes_chat as RC         # noqa: E402
from xlly_harness.server import turns as TURNS            # noqa: E402

WS = "default"
FAIL = []


def check(name, cond, detail=""):
    if cond:
        print(f"  [ok] {name}")
    else:
        print(f"  [!!] {name}  {detail}")
        FAIL.append(name)


def _unwrap(res):
    """路由函数可能返回 dict，也可能返回 (dict, status)。"""
    if isinstance(res, tuple):
        return res[0], res[1]
    return res, 200


def test_set_current_syncs_state():
    print("[1] set_current_session 同步 STATE")
    STATE["workspace"] = WS
    sessions.create_session(WS, "s-a")
    sessions.set_current_session(WS, "s-b")
    check("同工作区：STATE 跟着走", STATE.get("session") == "s-b",
          repr(STATE.get("session")))

    # 别的 workspace 不该动当前 STATE（STATE 只描述当前工作区）
    sessions.set_current_session("otherws", "s-c")
    check("跨工作区：STATE 不动", STATE.get("session") == "s-b",
          repr(STATE.get("session")))

    # 文件确实落盘了
    with open(sessions._current_path(WS)) as f:
        on_disk = f.read().strip()
    check("文件已落盘", on_disk == "s-b", repr(on_disk))

    # [2026-10-31 用户「上下文是一个会话内的计算」] 切会话必须清掉上一会话
    # 发布的 ctx_*（STATE 是进程级的；否则 footer 进度条会带着旧会话的占用）
    STATE["ctx_chars"] = 200000
    STATE["ctx_ratio"] = 23.7
    STATE["ctx_budget"] = 1000000
    STATE["ctx_session"] = "s-b"
    STATE["ctx_workspace"] = WS
    sessions.set_current_session(WS, "s-a")
    check("切会话清掉旧 ctx 发布值",
          not any(k in STATE for k in ("ctx_chars", "ctx_ratio",
                                       "ctx_budget", "ctx_session",
                                       "ctx_workspace")),
          {k: STATE.get(k) for k in ("ctx_chars", "ctx_ratio",
                                     "ctx_session")})
    # 还原到 s-b，别影响后面的用例
    sessions.set_current_session(WS, "s-b")


def test_current_follows_state_not_file():
    print("[2] current 以 STATE 为准，不认落后的文件")
    STATE["workspace"] = WS
    STATE["session"] = "s-a"
    # 手工把文件写成别的值，模拟「回合跑起来了、文件还没更新」的落后态
    with open(sessions._current_path(WS), "w", encoding="utf-8") as f:
        f.write("s-b")

    d = RW.list_sessions_api({})
    check("接口 current = STATE", d.get("current") == "s-a", repr(d.get("current")))

    # 问别的 workspace 时仍读那个 workspace 的文件（STATE 管不到它）
    d2 = RW.list_sessions_api({"workspace": "otherws"})
    check("非当前工作区仍读文件", d2.get("current") == "s-c", repr(d2.get("current")))


def test_switch_blocked_while_turn_running():
    print("[3] 有活跃回合时不许切走")
    STATE["workspace"] = WS
    sessions.create_session(WS, "s-a")
    sessions.create_session(WS, "s-b")
    sessions.set_current_session(WS, "s-a")

    t = TURNS.create("s-a", workspace=WS)
    try:
        res, code = _unwrap(RW.switch_session_api({"name": "s-b"}))
        check("切到别的会话被拒 409", code == 409, f"code={code} res={res}")
        check("拒绝时 STATE 没被改", STATE.get("session") == "s-a",
              repr(STATE.get("session")))

        # 切回「正在跑的那个会话」必须放行——刷新页面接回活跃回合就走这条
        res2, code2 = _unwrap(RW.switch_session_api({"name": "s-a"}))
        check("切回活跃回合自身放行", code2 == 200 and res2.get("ok"),
              f"code={code2} res={res2}")
    finally:
        try:
            TURNS._turns.clear()
        except Exception:
            pass

    # 回合清掉后，切换恢复正常
    res3, code3 = _unwrap(RW.switch_session_api({"name": "s-b"}))
    check("回合结束后可正常切换", code3 == 200 and res3.get("ok"),
          f"code={code3} res={res3}")


def test_chat_normalizes_session():
    print("[4] 回合启动时会话名必须落在真实存在的会话上")
    STATE["workspace"] = WS
    sessions.create_session(WS, "s-a")
    STATE["session"] = "s-a"

    # 后端不该信前端传来的假会话名（前端 STATE 漂移的典型症状）
    t = RC.start({"text": "x", "session": "__不存在的会话__"})
    tid = t.get("turn_id")
    check("回合已建立", bool(tid), repr(t))
    check("会话被归一（不是那个假名）", t.get("session") != "__不存在的会话__",
          repr(t.get("session")))
    check("归一结果在本工作区会话表里",
          t.get("session") in sessions.list_sessions(WS), repr(t.get("session")))
    if tid:
        try:
            TURNS.interrupt(tid)
        except Exception:
            pass


def test_shutdown_stops_turns():
    print("[5] 关停时要合作式停掉在跑的回合（interrupt_all 不许是死代码）")
    from xlly_harness.server import app as APP

    TURNS._turns.clear()
    t1 = TURNS.create("s-a", workspace=WS)
    t2 = TURNS.create("s-a", workspace=WS)
    TURNS.finish(t2.id)                      # 已结束的那个不算"在跑"
    check("先有 1 个活跃回合", len(TURNS.list_active()) == 1, TURNS.list_active())
    import time as _t
    _t0 = _t.time()
    asked, left = APP._stop_turns_on_shutdown(grace=0.4)
    _dt = _t.time() - _t0
    check("请求停止了 1 个", asked == 1, asked)
    check("停止标记真的置上了", TURNS.get(t1.id).stop.is_set() is True)
    check("有界：不吃掉 Ctrl-C 的耐心（<2s）", _dt < 2.0, _dt)
    check("如实报出没来得及收尾的个数（这里没有 runner，应为 1）", left == 1, left)
    TURNS._turns.clear()
    asked0, left0 = APP._stop_turns_on_shutdown(grace=0.2)
    check("没有活跃回合时不报数、不卡", (asked0, left0) == (0, 0), (asked0, left0))


def test_one_time_migrations():
    print("[6] 启动时的一次性迁移：旧会话要被看见、历史用量不许少算")
    from xlly_harness.server import app as APP
    from xlly_harness.storage import sessions as S
    from xlly_harness.storage import token_stats as TS
    import io as _io
    import json as _json
    import os as _os

    # ── 旧布局会话：sessions/<名>.json（新版读 sessions/<工作区>/）──
    root = S._root()
    _os.makedirs(root, exist_ok=True)
    old = _os.path.join(root, "legacy-session.json")
    with _io.open(old, "w", encoding="utf-8") as f:
        _json.dump([{"role": "user", "content": "老会话"}], f)
    check("旧布局文件已就位", _os.path.isfile(old))
    check("此刻列表里看不到它（就是那个「看起来全没了」的现象）",
          "legacy-session" not in S.list_sessions("default"),
          S.list_sessions("default")[:5])

    # ── 历史用量：全局累计 > 分日合计 → 应记为结转 ──
    try:
        _os.makedirs(_os.path.dirname(TS._FILE), exist_ok=True)
        with _io.open(TS._FILE, "w", encoding="utf-8") as f:
            _json.dump({"total": {"prompt": 0, "completion": 0, "total": 1234,
                                  "calls": 3},
                        "by_day": {"2026-01-01": {"total": 34}}}, f)
    except Exception as _e:
        print("   （写 stats 失败：%s）" % _e)

    res = APP._one_time_migrations()
    check("迁移函数跑完且无错", not res.get("errors"), res)
    check("确实搬了旧会话", res.get("sessions_moved", 0) >= 1, res)
    check("搬完之后列表里能看见它了",
          "legacy-session" in S.list_sessions("default"),
          S.list_sessions("default")[:6])
    check("旧位置的文件已不在（是 move 不是 copy）", not _os.path.isfile(old))
    check("补记了历史结转（1234-34=1200）", res.get("stats_carry") == 1200, res)
    # 幂等：再跑一次不该重复记账
    res2 = APP._one_time_migrations()
    check("幂等：第二次不再搬、不再补", (res2.get("sessions_moved"), res2.get("stats_carry")) == (0, 0),
          res2)


def test_shutdown_stops_workers():
    print("[7] 关停也要合作式收拾后台 worker（stop_worker 不许是死代码）")
    from xlly_harness.server import app as APP
    from xlly_harness.growth import queue as GQ

    GQ._stop = False
    GQ.start_worker()                      # 真起一个（daemon，收尾时置标记让它退）
    check("worker 活着", bool(GQ._worker and GQ._worker.is_alive()))
    names = APP._stop_background_workers()
    check("返回被请求停止的名字", "growth-queue" in names, names)
    check("停止标记真的置上了（合作式）", GQ._stop is True, GQ._stop)
    check("幂等：再收一次不炸", APP._stop_background_workers() == names)


def test_internal_files_are_not_sessions():
    print("[8] 内部簿记文件不许被当成会话（实跑踩过：提问后 agent 毫无反应）")
    from xlly_harness.storage import sessions as S
    import io as _io
    import json as _json
    import os as _os

    ws = "phantom-check"
    d = S._ensure_ws(ws)
    # 造一个真实会话 + 一个内部文件（`_last_state.json` / `_session_index.json` 这种）
    for name, body in (("real-one", [{"role": "user", "content": "hi"}]),
                       ("_last_state", {"workspace": ws, "session": "real-one"}),
                       ("_session_index", {"a": 1})):
        with _io.open(_os.path.join(d, name + ".json"), "w", encoding="utf-8") as f:
            _json.dump(body, f)

    names = S.list_sessions(ws)
    check("真实会话在列表里", "real-one" in names, names)
    check("_last_state 不在列表里（它只是状态文件）",
          "_last_state" not in names, names)
    check("_session_index 不在列表里", "_session_index" not in names, names)
    metas = [m["name"] for m in S.list_sessions_meta(ws)]
    check("meta 列表同样排除内部文件",
          "_last_state" not in metas and "_session_index" not in metas, metas)
    # 反例：名字里含下划线但是**不在开头**的，仍是正常会话
    with _io.open(_os.path.join(d, "chat_1005.json"), "w", encoding="utf-8") as f:
        _json.dump([], f)
    check("下划线在中间的仍是会话", "chat_1005" in S.list_sessions(ws),
          S.list_sessions(ws))


if __name__ == "__main__":
    for fn in (test_set_current_syncs_state,
               test_current_follows_state_not_file,
               test_switch_blocked_while_turn_running,
               test_chat_normalizes_session,
               test_shutdown_stops_turns,
               test_one_time_migrations,
               test_shutdown_stops_workers,
               test_internal_files_are_not_sessions):
        fn()
    print()
    if FAIL:
        print(f"失败 {len(FAIL)} 项：{FAIL}")
        sys.exit(1)
    print("全部通过：统一会话真相（C 方案）")
