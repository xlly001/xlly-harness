# -*- coding: utf-8 -*-
"""会话分叉/血统纵向回归（2026-11-03）。

覆盖：
· `storage.sessions.fork_session()`：历史完整复制、标题「·分叉」、血统记录、
  重名拒绝、源不存在可读错误、switch 后当前会话切换；
· `/v1/sessions/fork` 路由（新字段 source/name 与旧字段 from/to 兼容、重名 400、
  源不存在 404）与 `/v1/sessions/<name>/lineage`；
· CLI `xlly sessions --fork SRC NEW [--json] [--switch]`；
· 斜杠 `/fork <新名>`（CLI/TUI 共用 slash 层）。
全部用临时数据根 + 假 client，不启后端。
"""
import io
import json
import os
import sys
import tempfile
from contextlib import redirect_stdout

os.environ["XLLY_DATA"] = tempfile.mkdtemp(prefix="xlly-fork-")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _testpath import ROOT  # noqa: E402,F401

from xlly_harness.cli import run_cmd as RC  # noqa: E402
from xlly_harness.cli import slash_commands as SC  # noqa: E402
from xlly_harness.server import routes_sessions as RS  # noqa: E402
from xlly_harness.storage import sessions as S  # noqa: E402

FAILS = []


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + (("  " + str(detail)) if detail and not cond else ""))
    if not cond:
        FAILS.append(name)


def _seed():
    S.save([{"role": "system", "content": "sys"},
            {"role": "user", "content": "改造登录"},
            {"role": "assistant", "content": "好的"}],
           workspace="default", session="main")
    S.set_session_title("default", "main", "改造登录")


class _FakeClient:
    def __init__(self):
        self.calls = []

    def fork_session(self, src, dst, switch=False, at_index=None):
        self.calls.append((src, dst, switch, at_index))
        if dst == "bad":
            return {"error": "会话已存在：bad"}
        return {"ok": True, "from": src, "to": dst, "session": dst,
                "workspace": "default", "at": at_index,
                "lineage": {"cut": 2 if at_index else 0}}

    def status(self):
        return {"session": "main", "workspace": "default"}


# ── 1. storage ──────────────────────────────────────
def t1_storage():
    print("[1] fork_session：历史复制/标题/血统/重名/源不存在/switch")
    _seed()
    ok, why = S.fork_session("default", "main", "main-f1")
    check("分叉成功", ok, why)
    a = S.load(workspace="default", session="main")
    b = S.load(workspace="default", session="main-f1")
    check("历史完整复制", a == b and len(b or []) == 3, (a, b))
    title = S.get_session_title("default", "main-f1")
    check("标题带·分叉", title.endswith("·分叉"), title)
    lin = S.lineage("default", "main-f1")
    check("父关系", lin["parent"] == "main", lin)
    check("源会话没有父亲", S.lineage("default", "main")["parent"] == "", lin)
    kids = S.lineage("default", "main")["children"]
    check("父会话 children 含 f1", "main-f1" in kids, kids)

    ok2, why2 = S.fork_session("default", "main", "main-f1")
    check("重名拒绝", not ok2 and "已存在" in why2, (ok2, why2))
    ok3, why3 = S.fork_session("default", "no-such", "x")
    check("源不存在可读错误", not ok3 and "源会话不存在" in why3, (ok3, why3))

    ok4, _ = S.fork_session("default", "main", "main-f2", switch=True)
    check("switch 成功", ok4)
    check("switch 后当前会话是 f2",
          S.get_current_session("default") == "main-f2",
          S.get_current_session("default"))
    check("同名校验", not S.fork_session("default", "main", "main")[0])

    # ── 从历史中间分叉（at_index）──
    ok5, _ = S.fork_session("default", "main", "cut2", at_index=2)
    check("at_index=2 成功", ok5)
    cut = S.load(workspace="default", session="cut2") or []
    check("只保留前 2 条", len(cut) == 2, cut)
    check("lineage 记 cut", S.lineage("default", "cut2").get("cut") == 1,
          S.lineage("default", "cut2"))
    bad0, why0 = S.fork_session("default", "main", "cut0", at_index=0)
    check("at_index=0 拒绝", not bad0 and "越界" in why0, (bad0, why0))
    badn, whyn = S.fork_session("default", "main", "cutn", at_index=99)
    check("at_index 超长拒绝", not badn and "越界" in whyn, (badn, whyn))
    bads, whys = S.fork_session("default", "main", "cutx", at_index="x")
    check("at_index 非整数拒绝", not bads and "整数" in whys, (bads, whys))


# ── 2. 路由 ─────────────────────────────────────────
def t2_routes():
    print("[2] /v1/sessions/fork：source/name、旧 from/to、重名 400、缺失 404、lineage")
    _seed()
    r = RS.fork({"source": "main", "name": "r1"})
    check("新字段成功", isinstance(r, dict) and r.get("ok"), r)
    r2 = RS.fork({"from": "main", "to": "r2"})
    check("旧字段兼容", isinstance(r2, dict) and r2.get("ok"), r2)
    dup = RS.fork({"source": "main", "name": "r1"})
    check("重名 400", isinstance(dup, tuple) and dup[1] == 400
          and dup[0].get("error"), dup)
    miss = RS.fork({"source": "nope", "name": "r3"})
    check("源不存在 404", isinstance(miss, tuple) and miss[1] == 404, miss)
    empty = RS.fork({"source": "main", "name": ""})
    check("缺 name 400", isinstance(empty, tuple) and empty[1] == 400, empty)

    lg = RS.lineage("r1")
    check("lineage 返回 dict", isinstance(lg, dict) and "children" in lg, lg)
    check("lineage 父关系", lg.get("parent") == "main", lg)
    unk = RS.lineage("no-such-session")
    check("未知会话 404 可读", isinstance(unk, tuple) and unk[1] == 404, unk)

    # ── 路由带 at（历史中间分叉）──
    S.save([{"role": "user", "content": "a"},
            {"role": "assistant", "content": "b"},
            {"role": "user", "content": "c"}],
           workspace="default", session="multi")
    r3 = RS.fork({"source": "multi", "name": "m-cut", "at": 2})
    check("路由 at=2 成功", isinstance(r3, dict) and r3.get("ok"), r3)
    check("路由返回 lineage.cut", (r3.get("lineage") or {}).get("cut") == 1, r3)
    check("截断后 2 条",
          len(S.load(workspace="default", session="m-cut") or []) == 2)
    rbad = RS.fork({"source": "multi", "name": "m-bad", "at": 99})
    check("路由 at 越界 400", isinstance(rbad, tuple) and rbad[1] == 400, rbad)


# ── 3. CLI ──────────────────────────────────────────
def t3_cli():
    print("[3] CLI --fork：文本 / JSON / --switch / 后端报错")
    old = RC.CLIENT_FACTORY
    fc = _FakeClient()
    RC.CLIENT_FACTORY = lambda spawn=False, log=None: (fc, True)
    try:
        out, err = io.StringIO(), io.StringIO()
        rc = RC.cmd_sessions(["--fork", "main", "main-f1"], out=out, err=err)
        check("退出码 0", rc == 0, (rc, err.getvalue()))
        check("文本提示已分叉", "[已分叉]" in out.getvalue(), out.getvalue())
        check("传给 client 的参数",
              fc.calls[-1] == ("main", "main-f1", False, None), fc.calls)

        out2, err2 = io.StringIO(), io.StringIO()
        rc2 = RC.cmd_sessions(["--fork", "main", "m2", "--json", "--switch"],
                              out=out2, err=err2)
        check("JSON 退出码 0", rc2 == 0, err2.getvalue())
        data = json.loads(out2.getvalue())
        check("JSON 字段", data.get("ok") and data.get("session") == "m2", data)
        check("--switch 透传", fc.calls[-1] == ("main", "m2", True, None),
              fc.calls)

        out4, err4 = io.StringIO(), io.StringIO()
        rc4 = RC.cmd_sessions(["--fork", "main", "m4", "--fork-at", "2"],
                              out=out4, err=err4)
        check("--fork-at 退出码 0", rc4 == 0, err4.getvalue())
        check("--fork-at 透传", fc.calls[-1] == ("main", "m4", False, 2),
              fc.calls)
        check("文本提示截断信息", "从第 2 条处分叉" in out4.getvalue(),
              out4.getvalue())

        out3, err3 = io.StringIO(), io.StringIO()
        rc3 = RC.cmd_sessions(["--fork", "main", "bad"], out=out3, err=err3)
        check("后端报错非 0 且可读", rc3 != 0 and "已存在" in err3.getvalue(),
              (rc3, err3.getvalue()))
    finally:
        RC.CLIENT_FACTORY = old


# ── 4. 斜杠 ─────────────────────────────────────────
def t4_slash():
    print("[4] 斜杠 /fork：正常 / 缺参用法")
    fc = _FakeClient()
    buf = io.StringIO()
    with redirect_stdout(buf):
        r = SC._slash_basic_cmds("/fork", "main-f9", fc, {"session": "main"})
    text = buf.getvalue()
    check("返回 None（已处理）", r is None, r)
    check("输出 ok", "[ok]" in text and "main-f9" in text, text)
    check("以当前会话为源", fc.calls[-1] == ("main", "main-f9", False, None),
          fc.calls)
    buf3 = io.StringIO()
    with redirect_stdout(buf3):
        SC._slash_basic_cmds("/fork", "main-f10", fc,
                             {"session": "main"}, "2")
    check("斜杠带前N条透传",
          fc.calls[-1] == ("main", "main-f10", False, 2), fc.calls)
    check("斜杠显示截断信息", "从第 2 条处分叉" in buf3.getvalue(),
          buf3.getvalue())
    buf4 = io.StringIO()
    with redirect_stdout(buf4):
        SC._slash_basic_cmds("/fork", "x", fc, {"session": "main"}, "abc")
    check("斜杠非整数报错", "必须是整数" in buf4.getvalue(), buf4.getvalue())
    buf2 = io.StringIO()
    with redirect_stdout(buf2):
        SC._slash_basic_cmds("/fork", "", fc, {"session": "main"})
    check("缺参给用法", "用法" in buf2.getvalue(), buf2.getvalue())


def main():
    print("[*] 会话分叉/血统（离线）")
    t1_storage()
    t2_routes()
    t3_cli()
    t4_slash()
    print("\n" + "=" * 46)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "、".join(FAILS)))
        return 1
    print("会话分叉/血统测试全部通过（离线）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
